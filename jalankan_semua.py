"""
Menjalankan seluruh alur dataset dari awal sampai fitur, berurutan, dan berhenti di langkah pertama yang gagal.

Pemakaian (dari folder magang_ahm):
  python jalankan_semua.py                         # pakai catatan_perbaikan_template.xlsx dan dataset.db
  python jalankan_semua.py --excel catatan_saya.xlsx
  python jalankan_semua.py --bersih                # database lama disimpan dulu sebagai dataset.db.cadangan-<waktu>, lalu mulai dari nol
  python jalankan_semua.py --seed-offset 5         # data dummy lain (seed digeser)
  python jalankan_semua.py --sampai 2026-12-15 --db dataset_live.db   # mode lanjut: data disambung setelah window_end (data lama sama persis)
Excel harus ditutup dulu di Excel.

Langkah: 1 muat Excel, 2 bangun_fondasi, 3 parse_xml, 4 bangun_generator_config, 5 cek_database,
         6 generator_historis, 7 cek_generator, 8 bangun_fitur, 9 cek_fitur, 10 bangun_label, 11 cek_label, 12 bangun_dataset, 13 validasi_dataset.
Kalau Excel atau XML berubah, jalankan ini lagi supaya sinyal dan fitur ikut diperbarui (tidak ada yang basi).
"""
import argparse
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime

DIR = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--excel", default="catatan_perbaikan_template.xlsx")
    ap.add_argument("--db", default="dataset.db")
    ap.add_argument("--bersih", action="store_true")
    ap.add_argument("--seed-offset", type=int, default=0)
    ap.add_argument("--sampai", default=None, help="mode lanjut: sinyal disambung sampai tanggal ini (YYYY-MM-DD)")
    a = ap.parse_args()
    db = a.db if os.path.isabs(a.db) else os.path.join(DIR, a.db)
    excel = a.excel if os.path.isabs(a.excel) else os.path.join(DIR, a.excel)
    need = ["muat_catatan_perbaikan.py", "bangun_fondasi.py", "parse_xml.py", "bangun_generator_config.py", "cek_database.py",
            "generator_historis.py", "cek_generator.py", "bangun_fitur.py", "cek_fitur.py", "bangun_label.py", "cek_label.py", "bangun_dataset.py", "validasi_dataset.py", "CMM1.xml", "Contour.xml"]
    miss = [f for f in need if not os.path.exists(os.path.join(DIR, f))] + ([] if os.path.exists(excel) else [excel])
    if miss:
        sys.exit(f"File belum ada di folder: {miss}")
    if a.bersih and os.path.exists(db):
        cad = db + ".cadangan-" + datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.move(db, cad)
        print(f"Database lama disimpan di: {cad}")
    py = sys.executable
    steps = [
        ("1  muat Excel", [py, "muat_catatan_perbaikan.py", excel, "--db", db]),
        ("2  bangun_fondasi", [py, "bangun_fondasi.py", "--db", db]),
        ("3  parse_xml", [py, "parse_xml.py", "--db", db]),
        ("4  bangun_generator_config", [py, "bangun_generator_config.py", "--db", db]),
        ("5  cek_database", [py, "cek_database.py", "--db", db]),
        ("6  generator_historis", [py, "generator_historis.py", "--db", db, "--seed-offset", str(a.seed_offset)] + (["--sampai", a.sampai] if a.sampai else [])),
        ("7  cek_generator", [py, "cek_generator.py", "--db", db]),
        ("8  bangun_fitur", [py, "bangun_fitur.py", "--db", db]),
        ("9  cek_fitur", [py, "cek_fitur.py", "--db", db]),
        ("10 bangun_label", [py, "bangun_label.py", "--db", db]),
        ("11 cek_label", [py, "cek_label.py", "--db", db]),
        ("12 bangun_dataset", [py, "bangun_dataset.py", "--db", db]),
        ("13 validasi_dataset", [py, "validasi_dataset.py", "--db", db]),
    ]
    t_all = time.time()
    for nama, cmd in steps:
        print(f"\n=== Langkah {nama} " + "=" * max(3, 50 - len(nama)))
        t = time.time()
        r = subprocess.run(cmd, cwd=DIR)
        if r.returncode != 0:
            print(f"\nBERHENTI di langkah {nama} (kode {r.returncode}). Perbaiki dulu, lalu jalankan lagi.")
            sys.exit(r.returncode)
        print(f"--- selesai {time.time() - t:.1f} detik")
    print(f"\nSEMUA LANGKAH SELESAI ({time.time() - t_all:.0f} detik). Database: {db}")


if __name__ == "__main__":
    main()
