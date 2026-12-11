"""Administrasi sistem: kelola pengguna, peran dan izin per modul/aksi, serta lihat log audit.
Melihat butuh izin admin.lihat; mengubah butuh admin.kelola. Semua perubahan dicatat di audit_logs (kata sandi tidak pernah dicatat)."""
import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .audit import catat
from .db import get_db
from .izin import ARTI, IZIN_VALID
from .security import butuh_izin, hash_password

router = APIRouter(prefix="/api/admin")


def now():
    return datetime.now(timezone.utc).isoformat()


class PenggunaBaru(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{3,50}$", description="3 sampai 50 karakter: huruf, angka, titik, garis bawah, atau strip")
    password: str = Field(min_length=8, max_length=128, description="Minimal 8 karakter")
    full_name: str = Field(min_length=2, max_length=100)
    role: str = Field(description="Kode peran: admin, supervisor, planner, teknisi, atau viewer (lihat GET /api/admin/roles)")


class PenggunaUbah(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=100)
    role: Optional[str] = None
    account_status: Optional[str] = Field(None, pattern="^(aktif|nonaktif)$")


class KataSandiBaru(BaseModel):
    new_password: str = Field(min_length=8, max_length=128, description="Minimal 8 karakter")


class IzinPeran(BaseModel):
    permissions: list[str] = Field(description="Daftar lengkap izin peran ini, format modul.aksi (daftar yang valid ada di GET /api/admin/roles)")


def _peran_id(db, kode):
    r = db.execute("SELECT role_id FROM roles WHERE role_name=?", (kode,)).fetchone()
    if not r:
        raise HTTPException(422, f"Peran '{kode}' tidak ada")
    return r[0]


def _jumlah_admin_aktif(db):
    return db.execute("SELECT COUNT(*) FROM users u JOIN roles r USING(role_id) WHERE r.role_name='admin' AND u.account_status='aktif'").fetchone()[0]


def _user_baris(db, user_id):
    u = db.execute("SELECT u.user_id, u.username, u.full_name, u.email, u.department, u.job_title, u.account_status, u.created_at, u.updated_at, r.role_name role, r.display_name role_tampil "
                   "FROM users u JOIN roles r USING(role_id) WHERE u.user_id=?", (user_id,)).fetchone()
    if not u:
        raise HTTPException(404, "Pengguna tidak ditemukan")
    return dict(u)


# ---------------------------------------------------------------- pengguna
@router.get("/users", tags=["Administrasi"])
def daftar_pengguna(db=Depends(get_db), u=Depends(butuh_izin("admin.lihat"))):
    return [dict(r) for r in db.execute("SELECT u.user_id, u.username, u.full_name, u.email, u.department, u.job_title, u.account_status, u.created_at, r.role_name role, r.display_name role_tampil "
                                        "FROM users u JOIN roles r USING(role_id) ORDER BY u.user_id")]


@router.post("/users", status_code=201, tags=["Administrasi"])
def tambah_pengguna(b: PenggunaBaru, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    rid = _peran_id(db, b.role)
    if db.execute("SELECT 1 FROM users WHERE username=?", (b.username,)).fetchone():
        raise HTTPException(409, "Username sudah dipakai")
    t = now()
    cur = db.execute("INSERT INTO users(role_id, username, password_hash, full_name, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                     (rid, b.username, hash_password(b.password), b.full_name, t, t))
    db.commit()
    catat(db, u, "tambah_pengguna", "admin", "user", cur.lastrowid, {"username": b.username, "role": b.role})
    return _user_baris(db, cur.lastrowid)


@router.patch("/users/{user_id}", tags=["Administrasi"])
def ubah_pengguna(user_id: int, b: PenggunaUbah, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    lama = _user_baris(db, user_id)
    data = {k: v for k, v in b.model_dump().items() if v is not None}
    if not data:
        raise HTTPException(422, "Tidak ada field yang diubah")
    if data.get("account_status") == "nonaktif" and user_id == u["user_id"]:
        raise HTTPException(409, "Akun yang sedang dipakai tidak bisa dinonaktifkan sendiri")
    kolom = {}
    if "full_name" in data:
        kolom["full_name"] = data["full_name"]
    if "account_status" in data:
        kolom["account_status"] = data["account_status"]
    if "role" in data:
        kolom["role_id"] = _peran_id(db, data["role"])
    # penjagaan: harus selalu ada minimal satu admin aktif
    jadi_admin = (data.get("role", lama["role"]) == "admin") and (data.get("account_status", lama["account_status"]) == "aktif")
    sekarang_admin_aktif = lama["role"] == "admin" and lama["account_status"] == "aktif"
    if sekarang_admin_aktif and not jadi_admin and _jumlah_admin_aktif(db) <= 1:
        raise HTTPException(409, "Tidak bisa: ini satu-satunya administrator aktif. Jadikan pengguna lain administrator dulu")
    db.execute(f"UPDATE users SET {', '.join(k + '=?' for k in kolom)}, updated_at=? WHERE user_id=?", (*kolom.values(), now(), user_id))
    db.commit()
    baru = _user_baris(db, user_id)
    catat(db, u, "ubah_pengguna", "admin", "user", user_id, {k: {"dari": lama[k], "menjadi": baru[k]} for k in ("full_name", "role", "account_status") if lama[k] != baru[k]})
    return baru


@router.post("/users/{user_id}/reset-password", tags=["Administrasi"])
def atur_ulang_kata_sandi(user_id: int, b: KataSandiBaru, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    _user_baris(db, user_id)
    db.execute("UPDATE users SET password_hash=?, updated_at=? WHERE user_id=?", (hash_password(b.new_password), now(), user_id))
    db.commit()
    catat(db, u, "atur_ulang_kata_sandi", "admin", "user", user_id)
    return {"ok": True}


# ---------------------------------------------------------------- peran dan izin
@router.get("/roles", tags=["Administrasi"])
def daftar_peran(db=Depends(get_db), u=Depends(butuh_izin("admin.lihat"))):
    peran = []
    for r in db.execute("SELECT r.role_id, r.role_name, r.display_name, r.description, (SELECT COUNT(*) FROM users x WHERE x.role_id=r.role_id) jumlah_pengguna FROM roles r ORDER BY r.role_id"):
        izin = sorted(p[0] for p in db.execute("SELECT permission FROM permissions WHERE role_id=?", (r["role_id"],)))
        peran.append({"role": r["role_name"], "role_tampil": r["display_name"] or r["role_name"], "deskripsi": r["description"], "jumlah_pengguna": r["jumlah_pengguna"], "izin": izin})
    return {"peran": peran, "izin_valid": IZIN_VALID, "arti_aksi": ARTI}


@router.put("/roles/{role}/permissions", tags=["Administrasi"])
def ubah_izin_peran(role: str, b: IzinPeran, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    rid = _peran_id(db, role)
    baru = sorted(set(b.permissions))
    asing = [i for i in baru if i not in IZIN_VALID]
    if asing:
        raise HTTPException(422, f"Izin tidak dikenal: {', '.join(asing)}")
    if role == "admin" and not {"admin.kelola", "admin.lihat"} <= set(baru):
        raise HTTPException(422, "Peran admin harus tetap punya admin.lihat dan admin.kelola, kalau tidak sistem tidak bisa dikelola lagi")
    lama = sorted(p[0] for p in db.execute("SELECT permission FROM permissions WHERE role_id=?", (rid,)))
    db.execute("DELETE FROM permissions WHERE role_id=?", (rid,))
    db.executemany("INSERT INTO permissions(role_id, permission) VALUES (?,?)", [(rid, i) for i in baru])
    db.commit()
    catat(db, u, "ubah_izin_peran", "admin", "role", role, {"ditambah": sorted(set(baru) - set(lama)), "dicabut": sorted(set(lama) - set(baru))})
    return {"role": role, "izin": baru}


# ---------------------------------------------------------------- log audit
@router.get("/audit-log", tags=["Administrasi"])
def log_audit(username: Optional[str] = Query(None, description="Saring menurut nama pengguna (persis)"),
              aksi: Optional[str] = Query(None, description="Saring menurut aksi, mis. login, login_gagal, ubah_izin_peran"),
              modul: Optional[str] = Query(None, description="Saring menurut modul, mis. auth, machine, admin"),
              dari: Optional[str] = Query(None, description="Waktu mulai (UTC), mis. 2026-11-18T00:00:00"),
              sampai: Optional[str] = Query(None, description="Waktu akhir (UTC)"),
              limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
              db=Depends(get_db), u=Depends(butuh_izin("admin.lihat"))):
    where, arg = [], []
    for kolom, nilai, op in (("username", username, "="), ("action", aksi, "="), ("module", modul, "="), ("created_at", dari, ">="), ("created_at", sampai, "<=")):
        if nilai:
            where.append(f"{kolom} {op} ?"); arg.append(nilai)
    w = (" WHERE " + " AND ".join(where)) if where else ""
    total = db.execute(f"SELECT COUNT(*) FROM audit_logs{w}", arg).fetchone()[0]
    items = []
    for r in db.execute(f"SELECT * FROM audit_logs{w} ORDER BY log_id DESC LIMIT ? OFFSET ?", (*arg, limit, offset)):
        d = dict(r)
        d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        items.append(d)
    return {"total": total, "limit": limit, "offset": offset, "items": items}
