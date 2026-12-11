"""Pengajuan akun (Request an Account) dan verifikasi oleh Administrator.
Alur: calon pengguna mengajukan akun (status pending) -> Administrator menyetujui (akun dibuat, role boleh diubah) atau menolak (disertai alasan)
-> pengguna Sign in dengan email atau username. Role yang dipilih saat mengajukan hanyalah PERMINTAAN, hak akses ditetapkan Administrator."""
import re
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .audit import catat
from .db import get_db
from .security import butuh_izin, hash_password, verify_password

publik = APIRouter(tags=["Akun"])
admin = APIRouter(prefix="/api/admin", tags=["Administrasi"])

EMAIL = r"^[^\s@]+@[^\s@]+\.[^\s@]+$"


def now():
    return datetime.now(timezone.utc).isoformat()


class PengajuanBaru(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(min_length=2, max_length=100)
    email: str = Field(pattern=EMAIL, max_length=150)
    department: str = Field(min_length=1, max_length=100)
    job_title: str = Field(min_length=1, max_length=100)
    requested_role: str = Field(min_length=2, max_length=30, description="Kode role: admin, supervisor, planner, teknisi, atau viewer. Hanya permintaan, bukan hak akses.")
    password: str = Field(min_length=8, max_length=128)


class Persetujuan(BaseModel):
    role: Optional[str] = Field(None, description="Role yang diberikan. Kosong = sesuai role yang diajukan.")


class Penolakan(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=3, max_length=300, description="Alasan penolakan, ditampilkan ke pemohon saat mencoba Sign in.")


def _role(db, kode):
    return db.execute("SELECT role_id, role_name, display_name FROM roles WHERE role_name=?", (kode,)).fetchone()


def status_pengajuan(db, ident, password):
    """Pesan untuk Sign in dari akun yang belum disetujui atau ditolak. Hanya diberikan bila kata sandinya benar, supaya status pengajuan orang lain tidak bisa ditebak."""
    r = db.execute("SELECT status, reject_reason, password_hash FROM account_requests WHERE lower(email)=lower(?) ORDER BY request_id DESC LIMIT 1", (ident,)).fetchone()
    if not r or r["status"] == "approved" or not verify_password(password, r["password_hash"]):
        return None
    if r["status"] == "pending":
        return "Akun menunggu persetujuan Administrator."
    return f"Pengajuan akun ditolak. Alasan: {r['reject_reason']}. Ajukan ulang lewat Request an Account."


@publik.post("/api/auth/register-request", status_code=201, summary="Ajukan pembuatan akun", description="Publik (tanpa login). Pengajuan berstatus pending sampai Administrator menyetujui atau menolak. Kata sandi disimpan sebagai hash.")
def ajukan_akun(b: PengajuanBaru, db=Depends(get_db)):
    email = b.email.lower()
    if not _role(db, b.requested_role):
        raise HTTPException(422, "Role yang diajukan tidak dikenal")
    if db.execute("SELECT 1 FROM users WHERE lower(email)=?", (email,)).fetchone():
        raise HTTPException(409, "Email sudah terdaftar. Silakan Sign in.")
    if db.execute("SELECT 1 FROM account_requests WHERE lower(email)=? AND status='pending'", (email,)).fetchone():
        raise HTTPException(409, "Pengajuan dengan email ini masih menunggu persetujuan Administrator.")
    cur = db.execute("INSERT INTO account_requests(full_name, email, department, job_title, requested_role, password_hash, status, created_at) VALUES (?,?,?,?,?,?,?,?)",
                     (b.full_name, email, b.department, b.job_title, b.requested_role, hash_password(b.password), "pending", now()))
    db.commit()
    catat(db, None, "ajukan_akun", "auth", "account_request", cur.lastrowid, {"email": email, "role_diajukan": b.requested_role}, username=email)
    return {"request_id": cur.lastrowid, "status": "pending"}


def _baris(r):
    d = dict(r)
    d.pop("password_hash", None)
    return d


_SELECT = ("SELECT a.request_id, a.full_name, a.email, a.department, a.job_title, a.requested_role, rq.display_name requested_role_tampil, a.status, a.approved_role, ra.display_name approved_role_tampil, "
           "a.reject_reason, a.created_at, a.reviewed_at, rv.username reviewed_by_username, u.username created_username "
           "FROM account_requests a LEFT JOIN roles rq ON rq.role_name=a.requested_role LEFT JOIN roles ra ON ra.role_name=a.approved_role "
           "LEFT JOIN users rv ON rv.user_id=a.reviewed_by LEFT JOIN users u ON u.user_id=a.user_id ")


@admin.get("/account-requests", summary="Daftar pengajuan akun", description="Pending tampil paling atas. Hash kata sandi tidak pernah dikembalikan. Field pending = jumlah pengajuan yang menunggu.")
def daftar_pengajuan(status: Optional[str] = Query(None, pattern="^(pending|approved|rejected)$"), limit: int = Query(100, ge=1, le=500),
                     db=Depends(get_db), u=Depends(butuh_izin("admin.lihat"))):
    where, par = ("WHERE a.status=? ", [status]) if status else ("", [])
    rows = db.execute(_SELECT + where + "ORDER BY (a.status='pending') DESC, a.request_id DESC LIMIT ?", (*par, limit)).fetchall()
    pending = db.execute("SELECT COUNT(*) FROM account_requests WHERE status='pending'").fetchone()[0]
    return {"pending": pending, "items": [_baris(r) for r in rows]}


def _username_unik(db, email):
    dasar = re.sub(r"[^A-Za-z0-9_.-]", "", email.split("@")[0]).lower()[:30] or "user"
    if len(dasar) < 3:
        dasar = (dasar + "user")[:30]
    nama, n = dasar, 1
    while db.execute("SELECT 1 FROM users WHERE lower(username)=?", (nama,)).fetchone():
        n += 1
        nama = f"{dasar}{n}"
    return nama


def _pengajuan_pending(db, request_id):
    r = db.execute("SELECT * FROM account_requests WHERE request_id=?", (request_id,)).fetchone()
    if not r:
        raise HTTPException(404, "Pengajuan tidak ditemukan")
    if r["status"] != "pending":
        raise HTTPException(409, f"Pengajuan sudah diproses (status: {r['status']})")
    return r


@admin.post("/account-requests/{request_id}/approve", summary="Setujui pengajuan akun", description="Membuat akun aktif dari data pengajuan. Role boleh diubah dari yang diajukan. Username dibuat dari bagian depan email (dibuat unik).")
def setujui(request_id: int, b: Persetujuan = Persetujuan(), db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    r = _pengajuan_pending(db, request_id)
    kode = b.role or r["requested_role"]
    role = _role(db, kode)
    if not role:
        raise HTTPException(422, "Role tidak dikenal")
    if db.execute("SELECT 1 FROM users WHERE lower(email)=lower(?)", (r["email"],)).fetchone():
        raise HTTPException(409, "Email sudah dipakai akun lain")
    username, t = _username_unik(db, r["email"]), now()
    cur = db.execute("INSERT INTO users(role_id, username, password_hash, full_name, email, department, job_title, account_status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (role["role_id"], username, r["password_hash"], r["full_name"], r["email"], r["department"], r["job_title"], "aktif", t, t))
    db.execute("UPDATE account_requests SET status='approved', approved_role=?, reviewed_by=?, reviewed_at=?, user_id=? WHERE request_id=?", (kode, u["user_id"], t, cur.lastrowid, request_id))
    db.commit()
    catat(db, u, "setujui_akun", "admin", "account_request", request_id, {"email": r["email"], "role_diajukan": r["requested_role"], "role_disetujui": kode, "user_id": cur.lastrowid})
    return {"user_id": cur.lastrowid, "username": username, "role": kode, "role_tampil": role["display_name"] or kode, "role_diubah": kode != r["requested_role"]}


@admin.post("/account-requests/{request_id}/reject", summary="Tolak pengajuan akun", description="Alasan wajib diisi dan ditampilkan ke pemohon saat mencoba Sign in. Pemohon boleh mengajukan ulang.")
def tolak(request_id: int, b: Penolakan, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    r = _pengajuan_pending(db, request_id)
    db.execute("UPDATE account_requests SET status='rejected', reject_reason=?, reviewed_by=?, reviewed_at=? WHERE request_id=?", (b.reason, u["user_id"], now(), request_id))
    db.commit()
    catat(db, u, "tolak_akun", "admin", "account_request", request_id, {"email": r["email"], "role_diajukan": r["requested_role"], "alasan": b.reason})
    return {"ok": True}
