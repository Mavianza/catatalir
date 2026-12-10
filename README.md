# CatatAlir

Jurnal lokal untuk penghuni atau pengelola kos yang ingin merekap kapan gangguan aliran air mereka amati. Catat titik, jam mulai, dan jam akhir pengamatan. Aplikasi menggabungkan waktu yang bertumpuk pada titik yang sama dan menampilkan durasi hariannya.

## Cara menjalankan

Siapkan **Python 3.10 atau lebih baru** dengan modul bawaan SQLite dan browser modern. Penggunaan sehari-hari cukup di satu komputer tanpa instalasi paket dan tanpa koneksi internet.

1. Ekstrak ZIP. Di Windows, buka `mulai.cmd`. Di Linux atau macOS, jalankan `python3 app.py` dari folder proyek.
2. Jika browser belum terbuka, buka alamat yang tercetak di konsol, biasanya `http://127.0.0.1:8765`.
3. Klik **Lihat contoh** untuk mencoba rekap sintetis. Klik **Kembali ke jurnal** untuk membuat catatan sendiri.
4. Masukkan titik amatan dengan nama yang konsisten, pilih jam mulai dan akhir dalam WITA, lalu klik **Simpan catatan**.
5. Pilih titik dan rentang tanggal, klik **Tampilkan**, lalu unduh **CSV** jika diperlukan.

![Tampilan CatatAlir dengan linimasa dan empat catatan sintetis pada titik Kos Contoh A](docs/hasil.webp)

## Masalah yang mendasari

Pada 14 Januari 2026, PAM Giri Menang melaporkan pemulihan distribusi yang berjalan bertahap di wilayah pelayanan Rembiga dan Gegutu, Kota Mataram. Liputan detikBali pada hari yang sama mendokumentasikan pengalaman warga Rembiga yang mengalami pasokan tidak menentu. Kedua sumber mendokumentasikan kejadian di wilayah dan waktu itu. [PAM Giri Menang, 14 Januari 2026](https://ptamgirimenang.com/index.php/berita/a0d4aa08-5ae2-4d95-9101-1a8da15a3c36) · [Nathea Citra, detikBali, 14 Januari 2026](https://www.detik.com/bali/nusra/d-8307006/warga-rembiga-mataram-kesulitan-air-dua-pekan-lebih)

Asumsi desainnya adalah beberapa penghuni bisa mencatat jam gangguan yang sebagian sama pada satu titik. Menjumlahkan panjang semua catatan dalam situasi itu akan melebihkan durasi yang teramati. Karena itu CatatAlir menyimpan catatan asal, memperlihatkan rentang gabungannya, dan mengekspor durasi per tanggal. Contoh, nama titik, dan seluruh tes menggunakan data sintetis. Penerapan di kos Mataram masih berupa hipotesis yang belum diuji di lapangan.

## Alur dan contoh hasil

- Tambah, ubah, atau hapus catatan di **jurnal SQLite**. Titik dengan perbedaan kapitalisasi dan spasi diperlakukan sebagai titik yang sama.
- Pilih satu titik dan rentang **1–31 tanggal WITA**, dengan kedua tanggal termasuk dalam rekap. Linimasa memberi gambaran jam gangguan dan durasi tiap hari.
- Buka **Rentang hasil penggabungan** untuk melihat rentang gabungan dan jumlah catatan asal. Catatan yang melewati tengah malam dibagi ke hari yang sesuai.
- Unduh **CSV** berisi titik, tanggal WITA, jumlah menit tercatat, dan penanda jenis data. Mode contoh menggunakan SQLite sementara dalam memori.

| Titik sintetis | Catatan WITA | Durasi gabungan |
| --- | --- | --- |
| Kos Contoh A | 8 Des 22.30–9 Des 00.30; 8 Des 23.10–23.30; 9 Des 00.10–01.10; 9 Des 11.10–11.25 | 90 menit pada 8 Des dan 85 menit pada 9 Des |
| Kos Contoh B | 9 Des 06.00–06.35 | 35 menit pada 9 Des |

Untuk Kos Contoh A, empat catatan berjumlah 215 menit sebelum digabung. Hasilnya **175 menit tercatat** dan 40 menit tumpang tindih dikeluarkan. Hari dengan nol menit di CSV berarti jurnal tidak memuat catatan untuk hari tersebut.

## Jaminan dan batas penggunaan

**Setiap menit tercatat dihitung paling banyak satu kali pada titik dan tanggal yang sama.** SQLite memotong interval menjadi `[mulai, akhir)` pada batas periode. Query *gaps and islands* memakai maksimum kumulatif waktu akhir, sehingga interval yang tersarang tetap terhubung ke interval lebih panjang. Rentang yang tepat bersambung digabung, kemudian hasilnya dipotong di tengah malam WITA. Ringkasan dan CSV membaca data melalui mekanisme penghitungan yang sama.

Catat hanya jam yang telah teramati. Bila gangguan masih berlangsung, simpan sampai jam terakhir yang benar-benar diamati dan perbarui setelah ada pengamatan lanjutan. Waktu di luar catatan berstatus tidak diketahui. Jurnal mencatat durasi pengamatan manual hingga 31 hari per catatan, dengan kapasitas 2.000 catatan per basis data.

Setiap perubahan atau penghapusan menggunakan versi catatan. Jika dua tab mencoba memperbarui versi yang sama, satu perubahan diterima dan tab lain mendapat pesan agar memuat ulang rekap. Jurnal disimpan di `~/.catatalir/jurnal.sqlite3`. Tutup aplikasi dengan **Ctrl+C** di konsol. Untuk basis data lain, pakai `--database LOKASI`. Gunakan `--port 0` untuk memilih port kosong dan `--no-open` untuk mencetak alamat tanpa membuka browser otomatis.

## Struktur

| Berkas | Bagian yang ditangani |
| --- | --- |
| `app.py` | Server HTTP loopback, API, dan unduhan |
| `ledger.py` | Validasi, transaksi SQLite, penggabungan interval, rekap harian, dan CSV |
| `web/` | Form, linimasa, tinjauan, dan pengelolaan catatan |
| `tests/` | Tes HTTP/SQLite dan integrasi Chromium |

## Pengujian

Jalankan dari folder proyek. Playwright hanya diperlukan untuk tes browser.

```sh
python -B -m unittest tests.test_ledger -v
node --check web/app.js
python -m pip install -r requirements-test.txt
python -m playwright install chromium
python -B -m tests.browser
```

Pada 11 Desember 2026, **7 tes HTTP/SQLite dan 3 tes Chromium di Linux lulus**. Uji SQL membandingkan hasil dengan pencatatan menit secara independen pada 36 titik sintetis. Skenario juga mencakup catatan bertumpuk dan lintas tengah malam, pemotongan rentang, data yang bertahan saat server dibuka kembali, penolakan waktu tidak valid, konflik dua perubahan bersamaan, CSV, serta tampilan ponsel hingga lebar 320 piksel.
