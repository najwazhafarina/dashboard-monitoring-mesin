"""Mengisi data awal: peran, pengguna contoh, mesin (dari dataset.db bila ada). Aman dijalankan ulang.
Pemakaian (dari folder magang_ahm): python -m backend.seed"""
import json
import os
import sqlite3
from datetime import datetime, timezone

from .db import DATASET_DB, init_db
from .izin import DEFAULT, PERAN
from .security import PRODUKSI, hash_password

USERS = [("admin", "admin123", "Administrator", "admin"), ("supervisor", "supervisor123", "Supervisor Contoh", "supervisor"), ("planner", "planner123", "Planner Contoh", "planner"),
         ("teknisi", "teknisi123", "Teknisi Contoh", "teknisi"), ("viewer", "viewer123", "Viewer Contoh", "viewer")]


def main():
    now = datetime.now(timezone.utc).isoformat()
    con = init_db()
    for kode, tampil, tugas in PERAN:
        con.execute("INSERT OR IGNORE INTO roles(role_name, description) VALUES (?,?)", (kode, tugas))
        con.execute("UPDATE roles SET display_name=? WHERE role_name=?", (tampil, kode))
        rid = con.execute("SELECT role_id FROM roles WHERE role_name=?", (kode,)).fetchone()[0]
        if not con.execute("SELECT 1 FROM permissions WHERE role_id=?", (rid,)).fetchone():     # matriks bawaan hanya diisi sekali; perubahan admin tidak ditimpa
            con.executemany("INSERT OR IGNORE INTO permissions(role_id, permission) VALUES (?,?)", [(rid, i) for i in DEFAULT[kode]])
    if not PRODUKSI:
        for u, pw, nm, r in USERS:
            rid = con.execute("SELECT role_id FROM roles WHERE role_name=?", (r,)).fetchone()[0]
            con.execute("INSERT OR IGNORE INTO users(role_id, username, password_hash, full_name, created_at, updated_at) VALUES (?,?,?,?,?,?)", (rid, u, hash_password(pw), nm, now, now))
        for u, _, _, _ in USERS:
            con.execute("UPDATE users SET email=? WHERE username=? AND email IS NULL", (f"{u}@sigap.local", u))   # email contoh agar login dengan email bisa dicoba; hanya bila masih kosong
    else:
        # production: tanpa akun contoh. Administrator pertama dibuat hanya bila SEED_ADMIN_PASSWORD diisi (minimal 12 karakter).
        pw = os.environ.get("SEED_ADMIN_PASSWORD", "")
        if pw:
            if len(pw) < 12:
                raise SystemExit("SEED_ADMIN_PASSWORD minimal 12 karakter.")
            rid = con.execute("SELECT role_id FROM roles WHERE role_name='admin'").fetchone()[0]
            con.execute("INSERT OR IGNORE INTO users(role_id, username, password_hash, full_name, email, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                        (rid, os.environ.get("SEED_ADMIN_USERNAME", "admin"), hash_password(pw), "Administrator", os.environ.get("SEED_ADMIN_EMAIL") or None, now, now))
    try:
        d = sqlite3.connect(DATASET_DB)
        for code, tipe, nama, meta in d.execute("SELECT machine_id, machine_type, unit_name, metadata FROM machines"):
            con.execute("INSERT OR IGNORE INTO machines(machine_code, machine_name, machine_type, location, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (code, nama, tipe, "Quality Technology Digital (AHM)", now, now))
    except sqlite3.Error as e:
        print("dataset.db tidak terbaca, mesin tidak diisi:", e)
    con.commit()
    print("Seed selesai.")
    if PRODUKSI:
        print("Mode production: akun contoh tidak dibuat." + (" Administrator pertama dibuat dari SEED_ADMIN_PASSWORD." if os.environ.get("SEED_ADMIN_PASSWORD") else " Belum ada akun: isi SEED_ADMIN_PASSWORD lalu jalankan seed lagi untuk membuat administrator pertama."))
    else:
        print("Akun contoh (GANTI sebelum dipakai sungguhan): " + ", ".join(f"{u}/{p}" for u, p, _, _ in USERS))
        print("Login bisa dengan username atau email contoh, mis. admin@sigap.local")


if __name__ == "__main__":
    main()
