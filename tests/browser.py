"""Tes Chromium dengan server lokal dan SQLite sementara."""

import csv
from contextlib import ExitStack
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from playwright.sync_api import expect, sync_playwright
from tests.support import start_server


class BrowserFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        engine = sync_playwright().start()
        cls.addClassCleanup(engine.stop)
        cls.browser = engine.chromium.launch(
            executable_path=os.environ.get("CATATALIR_CHROMIUM") or None, args=["--no-sandbox"],
        )
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(TemporaryDirectory()))
        self.server = stack.enter_context(start_server(root / "jurnal.sqlite3"))
        context = self.browser.new_context(viewport={"width": 1366, "height": 768}, accept_downloads=True)
        self.addCleanup(context.close)
        self.page = context.new_page()
        self.page.set_default_timeout(4500)
        self.errors = []
        self.outside_requests = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.on("request", lambda r: self.outside_requests.append(r.url)
                     if r.url.startswith(("https:", "http:")) and not r.url.startswith(self.server.url + "/") else None)
        self.page.goto(self.server.url)
        expect(self.page.get_by_role("button", name="Lihat contoh")).to_be_enabled()

    def tearDown(self):
        self.assertEqual(self.errors, [])
        self.assertEqual(self.outside_requests, [])

    def button(self, name):
        return self.page.get_by_role("button", name=name, exact=True)

    def shot(self, name):
        output = os.environ.get("CATATALIR_SHOTS")
        if output:
            self.page.screenshot(path=Path(output) / name, quality=76, full_page=True)

    def test_demo_timeline_and_csv(self):
        self.shot("awal.jpg")
        self.button("Lihat contoh").focus()
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#demo-notice")).to_be_visible()
        expect(self.page.locator("#total")).to_have_text("2 j 55 m")
        expect(self.page.locator("#record-count")).to_have_text("4")
        expect(self.page.locator("#repeated")).to_have_text("40 m")
        expect(self.button("Simpan catatan")).to_be_disabled()
        expect(self.page.locator("#timeline .bar")).to_have_count(3)
        first = self.page.locator("#timeline .bar").first
        self.assertGreater(first.bounding_box()["width"], 5)
        expect(self.page.locator("#report-for")).to_contain_text("Kos Contoh A")
        self.shot("hasil.jpg")
        with self.page.expect_download() as opened:
            self.button("Unduh CSV").click()
        self.assertEqual(opened.value.suggested_filename, "catatalir-contoh.csv")
        data = list(csv.DictReader(io.StringIO(opened.value.path().read_bytes().decode("utf-8-sig"))))
        self.assertEqual([int(day["menit_tercatat"]) for day in data], [0, 90, 85])
        self.assertEqual({day["jenis_data"] for day in data}, {"contoh_sintetis"})
        self.page.get_by_label("Pilih titik amatan", exact=True).select_option("Kos Contoh B")
        expect(self.button("Unduh CSV")).to_be_disabled()
        self.button("Tampilkan").click()
        expect(self.page.locator("#total")).to_have_text("35 m")
        self.button("Kembali ke jurnal").click()
        expect(self.page.locator("#empty")).to_be_visible()
        expect(self.page.locator("#demo-notice")).to_be_hidden()

    def add(self, start, end):
        self.page.get_by_label("Titik amatan", exact=True).fill("Kos Uji")
        self.page.get_by_label("Mulai teramati").fill(start)
        self.page.get_by_label("Akhir teramati").fill(end)
        self.button("Simpan catatan").click()
        expect(self.page.locator("#form-status")).to_contain_text("Catatan disimpan")
        expect(self.button("Simpan catatan")).to_be_enabled()

    def journal_period(self):
        self.page.get_by_label("Awal rekap").fill("2026-12-08")
        self.page.get_by_label("Akhir rekap").fill("2026-12-09")
        self.button("Tampilkan").click()

    def test_save_failed_edit_and_reload(self):
        self.add("2026-12-08T22:30", "2026-12-09T00:30")
        self.add("2026-12-09T00:10", "2026-12-09T01:10")
        self.journal_period()
        expect(self.page.locator("#total")).to_have_text("2 j 40 m")
        self.page.get_by_role("button", name="Ubah catatan", exact=False).first.click()
        end = self.page.get_by_label("Akhir teramati")
        end.fill("2026-12-09T00:00")
        self.button("Simpan perubahan").click()
        expect(self.page.locator("#form-status")).to_contain_text("Waktu akhir harus sesudah waktu mulai")
        expect(end).to_be_focused()
        expect(self.page.locator("#total")).to_have_text("2 j 40 m")
        self.shot("gagal.jpg")
        self.page.reload()
        expect(self.button("Tampilkan")).to_be_enabled()
        self.journal_period()
        expect(self.page.locator("#total")).to_have_text("2 j 40 m")
        expect(self.page.locator("#records li")).to_have_count(2)

    def test_mobile_and_bad_date_filter(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.button("Lihat contoh").click()
        expect(self.page.locator("#total")).to_have_text("2 j 55 m")
        self.shot("ponsel.jpg")
        for width in (390, 320):
            self.page.set_viewport_size({"width": width, "height": 844})
            self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), width)
        self.page.get_by_label("Awal rekap").fill("2026-12-10")
        self.button("Tampilkan").click()
        expect(self.page.locator("#report-status")).to_contain_text("Pilih rentang 1–31 hari")
        expect(self.button("Unduh CSV")).to_be_disabled()
        self.page.get_by_label("Awal rekap").fill("2026-12-09")
        self.button("Tampilkan").click()
        expect(self.page.locator("#total")).to_have_text("1 j 25 m")


if __name__ == "__main__":
    unittest.main(verbosity=2)
