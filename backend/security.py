"""Autentikasi (JWT) dan otorisasi per peran. Kata sandi disimpan sebagai hash PBKDF2-SHA256 dengan garam acak."""
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

from .db import get_db

KUNCI_BAWAAN = "kunci-pengembangan-ganti-di-produksi-0123456789"
# BACKEND_ENV=production: kunci rahasia WAJIB diisi lewat BACKEND_SECRET (minimal 32 karakter); kalau tidak, server menolak menyala. Mode lain (bawaan) tidak berubah.
PRODUKSI = os.environ.get("BACKEND_ENV", "").strip().lower() == "production"
SECRET = os.environ.get("BACKEND_SECRET", KUNCI_BAWAAN)
if PRODUKSI and (SECRET == KUNCI_BAWAAN or len(SECRET) < 32):
    raise RuntimeError("BACKEND_ENV=production: isi BACKEND_SECRET dengan kunci rahasia sendiri (minimal 32 karakter). Kunci bawaan pengembangan tidak boleh dipakai.")
ALGO = "HS256"
MENIT = 480
oauth2 = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def hash_password(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()
    return f"pbkdf2${salt}${h}"


def verify_password(pw, stored):
    try:
        _, salt, h = stored.split("$")
    except ValueError:
        return False
    return hmac.compare_digest(hash_password(pw, salt), stored)


def buat_token(user_id, role):
    exp = datetime.now(timezone.utc) + timedelta(minutes=MENIT)
    return jwt.encode({"sub": str(user_id), "role": role, "exp": exp}, SECRET, algorithm=ALGO)


def user_saat_ini(token: str = Depends(oauth2), db=Depends(get_db)):
    try:
        data = jwt.decode(token, SECRET, algorithms=[ALGO])
    except jwt.PyJWTError:
        raise HTTPException(401, "Token tidak valid atau kedaluwarsa")
    u = db.execute("SELECT u.user_id, u.username, u.full_name, u.account_status, u.role_id, r.role_name role, r.display_name role_tampil FROM users u JOIN roles r USING(role_id) WHERE u.user_id=?", (int(data["sub"]),)).fetchone()
    if not u or u["account_status"] != "aktif":
        raise HTTPException(401, "Akun tidak aktif")
    u = dict(u)
    u["izin"] = {r[0] for r in db.execute("SELECT permission FROM permissions WHERE role_id=?", (u["role_id"],))}   # dibaca tiap permintaan: perubahan hak akses langsung berlaku
    return u


def butuh_izin(*perlu):
    """Semua izin yang disebut harus dimiliki peran pengguna (format 'modul.aksi', mis. 'machine.tambah')."""
    def dep(u=Depends(user_saat_ini)):
        for i in perlu:
            if i not in u["izin"]:
                raise HTTPException(403, f"Peran {u['role_tampil'] or u['role']} tidak punya izin '{i}'")
        return u
    return dep
