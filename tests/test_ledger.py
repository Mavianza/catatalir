import csv
from contextlib import ExitStack, closing
from concurrent.futures import ThreadPoolExecutor
import http.client
import io
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from urllib.parse import urlencode

from ledger import DAY, Store, as_minute
from datetime import datetime
from tests.support import start_server


QUERY = {"location": "Kos Utara", "from": "2026-12-08", "to": "2026-12-09"}
FIRST = "2026-12-08T22:30"
LAST = "2026-12-09T00:30"


def request(server, method, endpoint, data=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=7)
    headers = dict(headers or {})
    if data is not None:
        headers["Content-Type"] = "application/json"
    try:
        payload = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
        connection.request(method, endpoint, body=payload, headers=headers)
        response = connection.getresponse()
        content = response.read()
        if response.getheader("Content-Type", "").startswith("application/json"):
            content = json.loads(content)
        return response.status, content, dict(response.getheaders())
    finally:
        connection.close()


class Integration(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.database = Path(stack.enter_context(TemporaryDirectory())) / "catatalir.sqlite3"
        self.server = stack.enter_context(start_server(self.database))

    def api(self, method, path, data=None):
        return request(self.server, method, path, data)[:2]

    def add(self, start=FIRST, end=LAST, location="Kos Utara"):
        return self.api("POST", "/api/records", {"location": location, "start": start, "end": end})

    def rekap(self, **kwargs):
        code, report = self.api("GET", "/api/dashboard?" + urlencode({**QUERY, **kwargs}))
        self.assertEqual(code, 200)
        return report

    def test_nested_overlap_and_cross_midnight_survive_restart(self):
        self.assertEqual(self.add()[0], 201)
        self.assertEqual(self.add("2026-12-08T23:10", "2026-12-08T23:30", "kos   utara")[0], 201)
        self.assertEqual(self.add("2026-12-09T00:10", "2026-12-09T01:10")[0], 201)
        self.assertEqual(self.add("2026-12-09T01:10", "2026-12-09T01:20")[0], 201)
        self.assertEqual(self.add(location="Kos Selatan")[0], 201)
        actual = self.rekap()
        self.assertEqual(actual["locations"], ["Kos Selatan", "Kos Utara"])
        self.assertEqual(actual["total"], 170)
        self.assertEqual(actual["repeated"], 40)
        self.assertEqual([d["minutes"] for d in actual["days"]], [90, 80])
        self.assertEqual(actual["intervals"], [{"start": FIRST, "end": "2026-12-09T01:20", "records": 4}])
        self.assertEqual(len(actual["records"]), 4)
        with start_server(self.database) as new:
            code, after, _ = request(new, "GET", "/api/dashboard?" + urlencode(QUERY))
            self.assertEqual(code, 200)
            self.assertEqual(after["days"], actual["days"])
            self.assertEqual(after["records"], actual["records"])

    def test_clipping_and_csv_use_same_report(self):
        self.add(location="Kos Cadangan")
        self.assertEqual(self.add(location="Kos, Pintu A")[0], 201)
        self.assertEqual(self.add("2026-12-09T00:30", "2026-12-09T00:40", "Kos, Pintu A")[0], 201)
        report = self.rekap(location="Kos, Pintu A", **{"from": "2026-12-09"})
        self.assertEqual(report["total"], 40)
        self.assertEqual(report["days"][0]["slices"], [{"offset": 0, "minutes": 40}])
        query = urlencode({"location": "Kos, Pintu A", "from": "2026-12-09", "to": "2026-12-09"})
        code, raw, hdr = request(self.server, "GET", "/api/export?" + query)
        self.assertEqual(code, 200)
        self.assertEqual(hdr["Content-Disposition"], 'attachment; filename="catatalir-rekap.csv"')
        self.assertEqual(list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))), [{
            "titik_amatan": "Kos, Pintu A", "tanggal_wita": "2026-12-09",
            "menit_tercatat": "40", "jenis_data": "catatan_lokal",
        }])
        for row in report["records"]:
            self.assertEqual(self.api("DELETE", "/api/records/" + str(row["id"]), {"version": row["version"]})[0], 200)
        status, conflict = self.api("GET", "/api/export?" + query)
        self.assertEqual(status, 409)
        self.assertIn("Titik yang dipilih sudah tidak tersedia", conflict["error"])

    def test_identical_rows_count_twice_as_notes_once_as_time(self):
        self.add()
        self.add()
        report = self.rekap()
        self.assertEqual((report["total"], report["repeated"], len(report["records"])), (120, 120, 2))

    def test_invalid_period_and_record_do_not_change_data(self):
        self.add()
        for end in (FIRST, "2026-12-07T22:30", "2026-02-30T12:10", "2080-12-09T01:00"):
            with self.subTest(end=end):
                status, out = self.add(end=end)
                self.assertEqual((status, out["field"]), (422, "end"))
        self.assertEqual(self.add(location="=1+1")[0], 422)
        self.assertEqual(self.api("GET", "/api/dashboard?from=2026-12-11&to=2026-12-09")[0], 422)
        self.assertEqual(len(self.rekap()["records"]), 1)

    def test_concurrent_revision_prevents_lost_update(self):
        status, result = self.add()
        self.assertEqual(status, 201)
        key = "/api/records/" + str(result["id"])
        barrier = Barrier(2)

        def save(note):
            barrier.wait(timeout=2)
            return self.api("PUT", key, {
                "location": "Kos Utara", "start": FIRST, "end": LAST,
                "note": note, "version": 1,
            })[0]

        with ThreadPoolExecutor(max_workers=2) as threads:
            codes = list(threads.map(save, ["Perubahan A", "Perubahan B"]))
        self.assertEqual(sorted(codes), [200, 409])
        note = self.rekap()["records"][0]
        self.assertEqual(note["version"], 2)
        self.assertIn(note["note"], ("Perubahan A", "Perubahan B"))
        self.assertEqual(self.api("DELETE", key, {"version": 1})[0], 409)
        self.assertEqual(self.api("DELETE", key, {"version": 2})[0], 200)
        self.assertEqual(self.rekap()["records"], [])

    def test_demo_isolated_and_routes_are_local(self):
        code, report = self.api("GET", "/api/dashboard?demo=1")
        self.assertEqual((code, report["total"], report["repeated"]), (200, 175, 40))
        self.assertEqual(self.rekap()["locations"], [])
        code, _, header = request(self.server, "GET", "/")
        self.assertEqual(code, 200)
        self.assertIn("frame-ancestors", header["Content-Security-Policy"])
        self.assertEqual(request(self.server, "GET", "/", headers={"Host": "halaman-lain.example"})[0], 400)
        self.assertEqual(request(self.server, "POST", "/api/records", {}, {"Origin": "https://halaman-lain.example"})[0], 403)

    def test_sql_union_matches_minute_coverage_across_36_locations(self):
        store = Store(self.database)
        origin = as_minute(datetime(2026, 12, 8))
        generator = random.Random(4231)
        all_records = []
        sample = []
        for index in range(36):
            location = f"Uji {index:02}"
            times = []
            for _ in range(generator.randint(2, 20)):
                start = generator.randint(-60, DAY * 2 + 20)
                end = start + generator.randint(1, 330)
                times.append((start, end))
                all_records.append((location, location.lower(), origin + start, origin + end, ""))
            occupied = set()
            for start, end in times:
                occupied.update(range(max(0, start), min(DAY * 2, end)))
            sample.append((location, occupied))
        with closing(store.connect()) as db, db:
            db.executemany("INSERT INTO logs(location,location_key,start_min,end_min,note) VALUES(?,?,?,?,?)", all_records)
        for location, occupied in sample:
            report = self.rekap(location=location)
            self.assertEqual(report["total"], len(occupied), location)
            self.assertEqual([day["minutes"] for day in report["days"]],
                             [sum(m < DAY for m in occupied), sum(m >= DAY for m in occupied)], location)


if __name__ == "__main__":
    unittest.main(verbosity=2)
