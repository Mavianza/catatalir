"""CatatAlir, server web lokal untuk jurnal gangguan aliran air."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
import sys
from threading import Thread
from urllib.parse import parse_qsl, urlsplit
import webbrowser

from ledger import Problem, Store, location_key, location_name, summary_csv

WEB = Path(__file__).resolve().with_name("web")
STATIC = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
}
RECORD = re.compile(r"/api/records/([1-9][0-9]{0,15})")
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)


class Server(ThreadingHTTPServer):
    def __init__(self, port, store):
        self.store = store
        self.assets = {
            url: (mime + "; charset=utf-8", (WEB / file).read_bytes())
            for url, (file, mime) in STATIC.items()
        }
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    server: Server

    def setup(self):
        self.request.settimeout(8)
        super().setup()

    def log_message(self, format, *args):
        return

    def send_data(self, status, mime, content, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status, obj):
        self.send_data(status, "application/json; charset=utf-8", json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def read_json(self):
        if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
            raise Problem("Kirim data JSON dengan panjang yang diketahui.", status=415)
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,6}", length) or not 1 <= int(length) <= 4096:
            raise Problem("Ukuran data melebihi batas atau kosong.", status=413)
        raw = self.rfile.read(int(length))
        try:
            obj = json.loads(raw.decode("utf-8"))
            if len(raw) == int(length) and isinstance(obj, dict):
                return obj
        except (UnicodeError, ValueError, RecursionError):
            pass
        raise Problem("Data JSON tidak dapat dibaca.", status=400)

    def handle_api(self):
        try:
            if self.headers.get_all("Host") != [f"127.0.0.1:{self.server.server_port}"]:
                raise Problem("Buka aplikasi melalui " + self.server.url, status=400)
            if self.command != "GET" and self.headers.get("Origin") not in (None, self.server.url):
                raise Problem("Permintaan berasal dari halaman lain.", status=403)
            try:
                route = urlsplit(self.path)
                pairs = parse_qsl(route.query, keep_blank_values=True, max_num_fields=8)
                query = dict(pairs)
                if len(pairs) != len(query):
                    raise ValueError()
            except ValueError as exc:
                raise Problem("Alamat permintaan tidak valid.", status=400) from exc
            if self.command == "GET":
                return self.read_route(route.path, query)
            return self.write_route(route.path)
        except Problem as error:
            self.send_json(error.status, {"error": str(error), "field": error.field})
        except sqlite3.Error:
            self.send_json(503, {"error": "Jurnal belum dapat diakses. Coba lagi beberapa saat."})

    def read_route(self, path, query):
        if path in self.server.assets:
            mime, data = self.server.assets[path]
            return self.send_data(200, mime, data)
        if path in ("/api/dashboard", "/api/export"):
            report = self.server.store.dashboard(query, demo=query.get("demo") == "1")
            if path == "/api/export":
                requested = query.get("location")
                if requested and location_key(location_name(requested)) != location_key(report["location"]):
                    raise Problem("Titik yang dipilih sudah tidak tersedia. Tampilkan rekap lagi sebelum mengunduh.", status=409)
                if not report["location"]:
                    raise Problem("Tambahkan catatan sebelum mengunduh rekap.", status=409)
                filename = "catatalir-contoh.csv" if report["demo"] else "catatalir-rekap.csv"
                return self.send_data(200, "text/csv; charset=utf-8", summary_csv(report), filename)
            return self.send_json(200, report)
        raise Problem("Halaman tidak ditemukan.", status=404)

    def write_route(self, path):
        store = self.server.store
        if self.command == "POST" and path == "/api/records":
            entry = store.create(self.read_json())
            return self.send_json(201, {"id": entry})
        match = RECORD.fullmatch(path)
        if not match:
            raise Problem("Halaman tidak ditemukan.", status=404)
        entry = int(match[1])
        if self.command == "PUT":
            store.update(entry, self.read_json())
        elif self.command == "DELETE":
            store.delete(entry, self.read_json())
        else:
            raise Problem("Metode tidak tersedia.", status=405)
        return self.send_json(200, {"id": entry})

    do_GET = handle_api
    do_POST = handle_api
    do_PUT = handle_api
    do_DELETE = handle_api


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--database", type=Path, default=Path.home() / ".catatalir" / "jurnal.sqlite3")
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Pilih port antara 0 dan 65535.")
    try:
        store = Store(args.database.expanduser().resolve())
        server = Server(args.port, store)
    except (OSError, sqlite3.Error) as error:
        print(f"CatatAlir tidak dapat dimulai. {error}", file=sys.stderr)
        return 1
    with server:
        print(f"CatatAlir aktif di {server.url}", flush=True)
        if not args.no_open:
            Thread(target=webbrowser.open, args=(server.url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
