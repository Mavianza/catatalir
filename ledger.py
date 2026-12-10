"""Validasi waktu WITA dan rekap irisan interval dari SQLite."""

from contextlib import closing
import csv
from datetime import date, datetime, time, timedelta, timezone
import io
from pathlib import Path
import re
import sqlite3
import unicodedata

WITA = timezone(timedelta(hours=8))
MINUTE = timedelta(minutes=1)
EPOCH = datetime(1970, 1, 1)
DAY = 1440
LIMIT = 2000
SCHEMA = """
CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    location TEXT NOT NULL,
    location_key TEXT NOT NULL,
    start_min INTEGER NOT NULL,
    end_min INTEGER NOT NULL CHECK(end_min > start_min),
    note TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS by_location_start ON logs(location_key, start_min);
"""
MERGE = """
WITH clipped AS (
    SELECT id, MAX(start_min, :lower) AS start_min, MIN(end_min, :upper) AS end_min
    FROM logs
    WHERE location_key = :location AND start_min < :upper AND end_min > :lower
), previous AS (
    SELECT *, MAX(end_min) OVER (
        ORDER BY start_min, end_min, id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
    ) AS covered_through
    FROM clipped
), islands AS (
    SELECT *, SUM(CASE WHEN covered_through IS NULL OR start_min > covered_through THEN 1 ELSE 0 END)
        OVER (ORDER BY start_min, end_min, id ROWS UNBOUNDED PRECEDING) AS island
    FROM previous
)
SELECT MIN(start_min) AS start_min, MAX(end_min) AS end_min, COUNT(*) AS records
FROM islands GROUP BY island ORDER BY start_min
"""
DEMO = [
    ("Kos Contoh A", "2026-12-08T22:30", "2026-12-09T00:30", "Pengamatan malam"),
    ("Kos Contoh A", "2026-12-08T23:10", "2026-12-08T23:30", "Catatan kedua dalam interval yang sama"),
    ("Kos Contoh A", "2026-12-09T00:10", "2026-12-09T01:10", "Pengamatan hingga dini hari"),
    ("Kos Contoh A", "2026-12-09T11:10", "2026-12-09T11:25", "Gangguan terpisah"),
    ("Kos Contoh B", "2026-12-09T06:00", "2026-12-09T06:35", "Titik amatan berbeda"),
]


class Problem(ValueError):
    def __init__(self, message, field=None, status=422):
        super().__init__(message)
        self.field = field
        self.status = status


def now_wita():
    return datetime.now(WITA).replace(tzinfo=None, second=0, microsecond=0)


def as_minute(stamp):
    return (stamp - EPOCH) // MINUTE


def stamp(minute):
    return (EPOCH + minute * MINUTE).isoformat(timespec="minutes")


def parse_timestamp(value, field):
    label = "Waktu mulai" if field == "start" else "Waktu akhir"
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", value):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    raise Problem(f"{label} harus berupa tanggal dan jam WITA yang valid.", field)


def location_name(value):
    if isinstance(value, str) and len(value) <= 100:
        name = " ".join(unicodedata.normalize("NFC", value).split())
        if name and len(name) <= 64 and name[0].isalnum() and name.isprintable():
            return name
    raise Problem("Isi nama titik hingga 64 karakter dan awali dengan huruf atau angka.", "location")


def location_key(name):
    return unicodedata.normalize("NFC", name.casefold())


def validate_record(body):
    name = location_name(body.get("location"))
    first = parse_timestamp(body.get("start"), "start")
    last = parse_timestamp(body.get("end"), "end")
    if last <= first:
        raise Problem("Waktu akhir harus sesudah waktu mulai.", "end")
    if last > now_wita():
        raise Problem("Gunakan waktu akhir yang sudah teramati.", "end")
    if last - first > timedelta(days=31):
        raise Problem("Satu catatan boleh meliputi paling lama 31 hari.", "end")
    note = body.get("note", "")
    if not isinstance(note, str) or len(note) > 240 or (note and not note.isprintable()):
        raise Problem("Catatan memakai satu baris dan maksimal 240 karakter.", "note")
    return name, location_key(name), as_minute(first), as_minute(last), note.strip()


def parse_period(start, end):
    try:
        if not all(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) for value in (start, end)):
            raise ValueError()
        first = date.fromisoformat(start)
        last = date.fromisoformat(end)
        days = (last - first).days + 1
        if not 1 <= days <= 31 or last.year >= 9999:
            raise ValueError()
        return first, days
    except ValueError as exc:
        raise Problem("Pilih rentang 1–31 hari dengan tanggal awal sebelum atau sama dengan tanggal akhir.", "range") from exc


def version_number(body):
    value = body.get("version")
    if type(value) is not int or not 1 <= value <= 2**53 - 1:
        raise Problem("Versi catatan tidak valid. Muat ulang rekap.", status=409)
    return value


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.executescript(SCHEMA)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        return db

    def create(self, body):
        values = validate_record(body)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM logs").fetchone()[0] >= LIMIT:
                raise Problem(f"Jurnal penuh ({LIMIT} catatan). Hapus catatan yang sudah selesai diarsipkan.", status=409)
            return db.execute(
                "INSERT INTO logs(location, location_key, start_min, end_min, note) VALUES (?, ?, ?, ?, ?)", values,
            ).lastrowid

    def update(self, entry, body):
        values = validate_record(body)
        expected = version_number(body)
        with closing(self.connect()) as db, db:
            cursor = db.execute(
                """UPDATE logs SET location=?, location_key=?, start_min=?, end_min=?, note=?, version=version+1
                   WHERE id=? AND version=?""",
                (*values, entry, expected),
            )
            self.check_version(cursor.rowcount)

    def delete(self, entry, body):
        expected = version_number(body)
        with closing(self.connect()) as db, db:
            cursor = db.execute("DELETE FROM logs WHERE id=? AND version=?", (entry, expected))
            self.check_version(cursor.rowcount)

    @staticmethod
    def check_version(count):
        if not count:
            raise Problem("Catatan sudah diubah atau dihapus. Tampilkan rekap sebelum mencoba lagi.", status=409)

    def dashboard(self, query, demo=False):
        if demo:
            with closing(sqlite3.connect(":memory:")) as db:
                db.row_factory = sqlite3.Row
                db.executescript(SCHEMA)
                db.executemany("INSERT INTO logs(location, location_key, start_min, end_min, note) VALUES (?, ?, ?, ?, ?)", (
                    (name, location_key(name), as_minute(datetime.fromisoformat(start)),
                     as_minute(datetime.fromisoformat(end)), note) for name, start, end, note in DEMO
                ))
                return dashboard(db, query, demo=True)
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            return dashboard(db, query, demo=False)


def build_days(first, count, lower, intervals):
    rows = []
    for offset in range(count):
        day_start = lower + offset * DAY
        slices = []
        for entry in intervals:
            start = max(entry["start_min"], day_start)
            end = min(entry["end_min"], day_start + DAY)
            if start < end:
                slices.append({"offset": start - day_start, "minutes": end - start})
        rows.append({
            "date": (first + timedelta(days=offset)).isoformat(),
            "minutes": sum(item["minutes"] for item in slices),
            "slices": slices,
        })
    return rows


def dashboard(db, query, demo):
    now = now_wita()
    default_end = "2026-12-09" if demo else now.date().isoformat()
    default_start = "2026-12-07" if demo else (now.date() - timedelta(days=6)).isoformat()
    start_date = query.get("from", default_start)
    end_date = query.get("to", default_end)
    first, count = parse_period(start_date, end_date)
    lower = as_minute(datetime.combine(first, time()))
    upper = lower + count * DAY
    areas = db.execute(
        "SELECT location, location_key FROM logs WHERE id IN (SELECT MIN(id) FROM logs GROUP BY location_key) ORDER BY location_key"
    ).fetchall()
    desired = location_key(location_name(query["location"])) if query.get("location") else None
    chosen = next((area for area in areas if area["location_key"] == desired), areas[0] if areas else None)
    params = {"lower": lower, "upper": upper, "location": chosen["location_key"] if chosen else ""}
    intervals = db.execute(MERGE, params).fetchall()
    original = db.execute(
        """SELECT id, location, start_min, end_min, note, version FROM logs
           WHERE location_key = :location AND start_min < :upper AND end_min > :lower
           ORDER BY start_min DESC, id DESC""",
        params,
    ).fetchall()
    union_minutes = sum(row["end_min"] - row["start_min"] for row in intervals)
    raw_minutes = sum(min(row["end_min"], upper) - max(row["start_min"], lower) for row in original)
    return {
        "from": start_date, "to": end_date, "now": now.isoformat(timespec="minutes"), "demo": demo,
        "locations": [row["location"] for row in areas],
        "location": chosen["location"] if chosen else "",
        "total": union_minutes, "repeated": raw_minutes - union_minutes,
        "days": build_days(first, count, lower, intervals),
        "intervals": [
            {"start": stamp(row["start_min"]), "end": stamp(row["end_min"]), "records": row["records"]}
            for row in intervals
        ],
        "records": [
            {"id": row["id"], "location": row["location"], "start": stamp(row["start_min"]),
             "end": stamp(row["end_min"]), "note": row["note"], "version": row["version"]}
            for row in original
        ],
    }


def summary_csv(report):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(("titik_amatan", "tanggal_wita", "menit_tercatat", "jenis_data"))
    for day in report["days"]:
        writer.writerow((report["location"], day["date"], day["minutes"], "contoh_sintetis" if report["demo"] else "catatan_lokal"))
    return buffer.getvalue().encode("utf-8-sig")
