"""Tahap E (bagian 1): downtime mesin, biaya pemeliharaan, basis pengetahuan, serta shift dan ketersediaan teknisi.
Semua kategori dan alur di sini RANCANGAN AWAL. Struktur shift dan kategori downtime perlu dikonfirmasi AHM.
Mata uang biaya dianggap rupiah (IDR). Semua waktu disimpan dan ditampilkan dalam UTC."""
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .audit import catat
from .db import get_db
from .security import butuh_izin, user_saat_ini

router = APIRouter()
KATEGORI_DOWNTIME = "^(kerusakan|perawatan_terjadwal|menunggu_suku_cadang|kalibrasi|lain)$"
KATEGORI_BIAYA = "^(tenaga_kerja|suku_cadang|lain)$"
KATEGORI_KB = "^(gejala|prosedur|troubleshooting|referensi)$"


def now():
    return datetime.now(timezone.utc).isoformat()


def _dt(s, nama="waktu"):
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        raise HTTPException(422, f"Format {nama} tidak dikenali, pakai mis. 2026-11-20T01:00:00Z")
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _norm(d):
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ================================================================ downtime
class DowntimeBaru(BaseModel):
    machine_id: int
    started_at: str = Field(description="Waktu mulai (UTC), mis. 2026-11-20T01:00:00Z")
    ended_at: Optional[str] = Field(None, description="Waktu selesai. Kosong = downtime masih berjalan")
    category: str = Field(pattern=KATEGORI_DOWNTIME, description="kerusakan, perawatan_terjadwal, menunggu_suku_cadang, kalibrasi, atau lain")
    reason: str = Field(min_length=3, max_length=500)
    impact: Optional[str] = Field(None, max_length=500)
    maintenance_id: Optional[int] = None


class DowntimeUbah(BaseModel):
    category: Optional[str] = Field(None, pattern=KATEGORI_DOWNTIME)
    reason: Optional[str] = Field(None, min_length=3, max_length=500)
    impact: Optional[str] = Field(None, max_length=500)
    maintenance_id: Optional[int] = None


class DowntimeTutup(BaseModel):
    ended_at: Optional[str] = Field(None, description="Kosong = sekarang")


def _baris_downtime(r, sekarang=None):
    d = dict(r)
    akhir = _dt(r["ended_at"]) if r["ended_at"] else (sekarang or datetime.now(timezone.utc))
    d["status"] = "selesai" if r["ended_at"] else "berjalan"
    d["durasi_jam"] = round((akhir - _dt(r["started_at"])).total_seconds() / 3600, 2)
    return d


def _cek_pemeliharaan(db, machine_id, maintenance_id):
    if maintenance_id is not None:
        p = db.execute("SELECT machine_id FROM maintenance_records WHERE maintenance_id=?", (maintenance_id,)).fetchone()
        if not p:
            raise HTTPException(404, "Pemeliharaan tidak ditemukan")
        if p["machine_id"] != machine_id:
            raise HTTPException(422, "Pemeliharaan itu milik mesin lain")


@router.post("/api/downtime", status_code=201, tags=["Downtime"])
def catat_downtime(b: DowntimeBaru, db=Depends(get_db), u=Depends(butuh_izin("maintenance.tambah"))):
    """Mencatat downtime. Tanpa ended_at berarti masih berjalan (satu mesin hanya boleh punya satu downtime berjalan)."""
    if not db.execute("SELECT 1 FROM machines WHERE machine_id=?", (b.machine_id,)).fetchone():
        raise HTTPException(404, "Mesin tidak ditemukan")
    mulai = _dt(b.started_at, "started_at")
    akhir = _dt(b.ended_at, "ended_at") if b.ended_at else None
    if akhir and akhir <= mulai:
        raise HTTPException(422, "ended_at harus setelah started_at")
    if mulai > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise HTTPException(422, "started_at tidak boleh di masa depan")
    _cek_pemeliharaan(db, b.machine_id, b.maintenance_id)
    if not akhir and db.execute("SELECT 1 FROM downtime_events WHERE machine_id=? AND ended_at IS NULL", (b.machine_id,)).fetchone():
        raise HTTPException(409, "Mesin ini masih punya downtime yang berjalan. Tutup dulu sebelum mencatat yang baru")
    t = now()
    cur = db.execute("INSERT INTO downtime_events(machine_id, started_at, ended_at, category, reason, impact, maintenance_id, recorded_by, closed_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (b.machine_id, _norm(mulai), _norm(akhir) if akhir else None, b.category, b.reason, b.impact, b.maintenance_id, u["user_id"], u["user_id"] if akhir else None, t, t))
    db.commit()
    catat(db, u, "catat_downtime", "maintenance", "downtime", cur.lastrowid, {"machine_id": b.machine_id, "kategori": b.category})
    return {"downtime_id": cur.lastrowid, "status": "selesai" if akhir else "berjalan"}


@router.get("/api/downtime", tags=["Downtime"])
def daftar_downtime(machine_id: Optional[int] = None, status: Optional[str] = Query(None, pattern="^(berjalan|selesai)$"), kategori: Optional[str] = Query(None, pattern=KATEGORI_DOWNTIME),
                    dari: Optional[str] = None, sampai: Optional[str] = None, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                    db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    w, a = ["1=1"], []
    for kondisi, nilai in (("d.machine_id=?", machine_id), ("d.category=?", kategori), ("d.started_at>=?", _norm(_dt(dari)) if dari else None), ("d.started_at<=?", _norm(_dt(sampai)) if sampai else None)):
        if nilai:
            w.append(kondisi); a.append(nilai)
    if status:
        w.append("d.ended_at IS NULL" if status == "berjalan" else "d.ended_at IS NOT NULL")
    dasar = "FROM downtime_events d JOIN machines m ON m.machine_id=d.machine_id WHERE " + " AND ".join(w)
    total = db.execute("SELECT COUNT(*) " + dasar, a).fetchone()[0]
    s = datetime.now(timezone.utc)
    items = [_baris_downtime(r, s) for r in db.execute("SELECT d.*, m.machine_code " + dasar + " ORDER BY d.started_at DESC LIMIT ? OFFSET ?", (*a, limit, offset))]
    return {"total": total, "limit": limit, "offset": offset, "items": items}


@router.get("/api/downtime/summary", tags=["Downtime"])
def ringkasan_downtime(machine_id: Optional[int] = None, dari: Optional[str] = None, sampai: Optional[str] = None, db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    """Jumlah dan total jam downtime per mesin dan per kategori. Downtime yang masih berjalan dihitung sampai sekarang."""
    q, a = "SELECT d.*, m.machine_code FROM downtime_events d JOIN machines m ON m.machine_id=d.machine_id WHERE 1=1", []
    if machine_id:
        q += " AND d.machine_id=?"; a.append(machine_id)
    if dari:
        q += " AND d.started_at>=?"; a.append(_norm(_dt(dari)))
    if sampai:
        q += " AND d.started_at<=?"; a.append(_norm(_dt(sampai)))
    s = datetime.now(timezone.utc)
    rows = [_baris_downtime(r, s) for r in db.execute(q, a)]
    per_mesin, per_kategori = {}, {}
    for r in rows:
        m = per_mesin.setdefault(r["machine_code"], {"jumlah": 0, "total_jam": 0.0, "berjalan": 0})
        m["jumlah"] += 1; m["total_jam"] = round(m["total_jam"] + r["durasi_jam"], 2); m["berjalan"] += r["status"] == "berjalan"
        k = per_kategori.setdefault(r["category"], {"jumlah": 0, "total_jam": 0.0})
        k["jumlah"] += 1; k["total_jam"] = round(k["total_jam"] + r["durasi_jam"], 2)
    return {"jumlah_kejadian": len(rows), "total_jam": round(sum(r["durasi_jam"] for r in rows), 2), "per_mesin": per_mesin, "per_kategori": per_kategori}


@router.post("/api/downtime/{downtime_id}/close", tags=["Downtime"])
def tutup_downtime(downtime_id: int, b: DowntimeTutup = DowntimeTutup(), db=Depends(get_db), u=Depends(butuh_izin("maintenance.tambah"))):
    r = db.execute("SELECT * FROM downtime_events WHERE downtime_id=?", (downtime_id,)).fetchone()
    if not r:
        raise HTTPException(404, "Downtime tidak ditemukan")
    if r["ended_at"]:
        raise HTTPException(409, "Downtime sudah ditutup")
    akhir = _dt(b.ended_at, "ended_at") if b.ended_at else datetime.now(timezone.utc)
    if akhir <= _dt(r["started_at"]):
        raise HTTPException(422, "ended_at harus setelah started_at")
    db.execute("UPDATE downtime_events SET ended_at=?, closed_by=?, updated_at=? WHERE downtime_id=?", (_norm(akhir), u["user_id"], now(), downtime_id))
    db.commit()
    catat(db, u, "tutup_downtime", "maintenance", "downtime", downtime_id)
    return {"status": "selesai", "durasi_jam": round((akhir - _dt(r["started_at"])).total_seconds() / 3600, 2)}


@router.patch("/api/downtime/{downtime_id}", tags=["Downtime"])
def ubah_downtime(downtime_id: int, b: DowntimeUbah, db=Depends(get_db), u=Depends(butuh_izin("maintenance.ubah"))):
    r = db.execute("SELECT * FROM downtime_events WHERE downtime_id=?", (downtime_id,)).fetchone()
    if not r:
        raise HTTPException(404, "Downtime tidak ditemukan")
    data = {k: v for k, v in b.model_dump().items() if v is not None}
    if not data:
        raise HTTPException(422, "Tidak ada field yang diubah")
    _cek_pemeliharaan(db, r["machine_id"], data.get("maintenance_id"))
    berubah = {k: {"dari": r[k], "menjadi": v} for k, v in data.items() if r[k] != v}
    db.execute(f"UPDATE downtime_events SET {', '.join(k + '=?' for k in data)}, updated_at=? WHERE downtime_id=?", (*data.values(), now(), downtime_id))
    db.commit()
    catat(db, u, "ubah_downtime", "maintenance", "downtime", downtime_id, berubah)
    return {"ok": True, "berubah": sorted(berubah)}


# ================================================================ biaya
class BiayaBaru(BaseModel):
    category: str = Field(pattern=KATEGORI_BIAYA, description="tenaga_kerja, suku_cadang, atau lain")
    amount: float = Field(gt=0, le=1e12, description="Jumlah dalam rupiah")
    description: Optional[str] = Field(None, max_length=300)


@router.post("/api/maintenance/{maintenance_id}/costs", status_code=201, tags=["Biaya"])
def catat_biaya(maintenance_id: int, b: BiayaBaru, db=Depends(get_db), u=Depends(butuh_izin("maintenance.ubah"))):
    """Mencatat biaya pada satu pekerjaan. Pekerjaan batal tidak bisa diberi biaya. Butuh izin maintenance.ubah."""
    p = db.execute("SELECT maintenance_status FROM maintenance_records WHERE maintenance_id=?", (maintenance_id,)).fetchone()
    if not p:
        raise HTTPException(404, "Pemeliharaan tidak ditemukan")
    if p["maintenance_status"] == "batal":
        raise HTTPException(409, "Pekerjaan yang dibatalkan tidak bisa diberi biaya")
    cur = db.execute("INSERT INTO maintenance_costs(maintenance_id, category, amount, description, recorded_by, recorded_at) VALUES (?,?,?,?,?,?)", (maintenance_id, b.category, b.amount, b.description, u["user_id"], now()))
    db.commit()
    catat(db, u, "catat_biaya", "maintenance", "cost", cur.lastrowid, {"maintenance_id": maintenance_id, "kategori": b.category, "jumlah": b.amount})
    return {"cost_id": cur.lastrowid}


@router.get("/api/maintenance/{maintenance_id}/costs", tags=["Biaya"])
def lihat_biaya(maintenance_id: int, db=Depends(get_db), u=Depends(butuh_izin("report.lihat"))):
    """Rincian dan total biaya satu pekerjaan (rupiah). Butuh izin report.lihat."""
    if not db.execute("SELECT 1 FROM maintenance_records WHERE maintenance_id=?", (maintenance_id,)).fetchone():
        raise HTTPException(404, "Pemeliharaan tidak ditemukan")
    items = [dict(r) for r in db.execute("SELECT c.cost_id, c.category, c.amount, c.description, c.recorded_at, u.username dicatat_oleh FROM maintenance_costs c LEFT JOIN users u ON u.user_id=c.recorded_by WHERE c.maintenance_id=? ORDER BY c.cost_id", (maintenance_id,))]
    per = {}
    for x in items:
        per[x["category"]] = per.get(x["category"], 0) + x["amount"]
    return {"mata_uang": "IDR", "total": sum(x["amount"] for x in items), "per_kategori": per, "items": items}


# ================================================================ basis pengetahuan
class ArtikelBaru(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    category: str = Field(pattern=KATEGORI_KB, description="gejala, prosedur, troubleshooting, atau referensi")
    machine_type: Optional[str] = Field(None, max_length=50, description="Mis. CMM atau Contour; kosong = umum")
    symptoms: Optional[str] = Field(None, max_length=2000)
    cause: Optional[str] = Field(None, max_length=2000)
    solution: Optional[str] = Field(None, max_length=4000)
    reference_text: Optional[str] = Field(None, max_length=1000)


class ArtikelUbah(BaseModel):
    title: Optional[str] = Field(None, min_length=3, max_length=200)
    category: Optional[str] = Field(None, pattern=KATEGORI_KB)
    machine_type: Optional[str] = Field(None, max_length=50)
    symptoms: Optional[str] = Field(None, max_length=2000)
    cause: Optional[str] = Field(None, max_length=2000)
    solution: Optional[str] = Field(None, max_length=4000)
    reference_text: Optional[str] = Field(None, max_length=1000)


def _boleh_lihat(a, u):
    return a["status"] == "terbit" or a["created_by"] == u["user_id"] or "maintenance.setujui" in u["izin"]


@router.get("/api/knowledge", tags=["Basis pengetahuan"])
def cari_artikel(q: Optional[str] = Query(None, description="Kata kunci di judul, gejala, penyebab, atau solusi"), machine_type: Optional[str] = None,
                 kategori: Optional[str] = Query(None, pattern=KATEGORI_KB), status: Optional[str] = Query(None, pattern="^(draft|terbit|diarsipkan)$"),
                 db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    """Daftar artikel. Semua pengguna melihat yang terbit; penulis juga melihat drafnya sendiri; yang berwenang menyetujui melihat semuanya."""
    w, a = ["1=1"], []
    if "maintenance.setujui" not in u["izin"]:
        w.append("(k.status='terbit' OR k.created_by=?)"); a.append(u["user_id"])
    if q:
        w.append("(k.title LIKE ? OR k.symptoms LIKE ? OR k.cause LIKE ? OR k.solution LIKE ?)"); a += [f"%{q}%"] * 4
    for kondisi, nilai in (("(k.machine_type=? OR k.machine_type IS NULL)", machine_type), ("k.category=?", kategori), ("k.status=?", status)):
        if nilai:
            w.append(kondisi); a.append(nilai)
    return [dict(r) for r in db.execute("SELECT k.article_id, k.title, k.category, k.machine_type, k.status, k.updated_at, u.full_name penulis FROM kb_articles k LEFT JOIN users u ON u.user_id=k.created_by WHERE "
                                        + " AND ".join(w) + " ORDER BY k.updated_at DESC", a)]


@router.get("/api/knowledge/{article_id}", tags=["Basis pengetahuan"])
def baca_artikel(article_id: int, db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    a = db.execute("SELECT k.*, u.full_name penulis, v.full_name peninjau FROM kb_articles k LEFT JOIN users u ON u.user_id=k.created_by LEFT JOIN users v ON v.user_id=k.reviewed_by WHERE k.article_id=?", (article_id,)).fetchone()
    if not a or not _boleh_lihat(a, u):
        raise HTTPException(404, "Artikel tidak ditemukan")
    return dict(a)


@router.post("/api/knowledge", status_code=201, tags=["Basis pengetahuan"])
def tulis_artikel(b: ArtikelBaru, db=Depends(get_db), u=Depends(butuh_izin("maintenance.tambah"))):
    """Membuat artikel berstatus draf. Baru tampil ke semua pengguna setelah diterbitkan oleh pihak yang berwenang menyetujui."""
    t = now()
    cur = db.execute("INSERT INTO kb_articles(title, category, machine_type, symptoms, cause, solution, reference_text, status, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (b.title, b.category, b.machine_type, b.symptoms, b.cause, b.solution, b.reference_text, "draft", u["user_id"], t, t))
    db.commit()
    catat(db, u, "tulis_artikel", "maintenance", "kb_article", cur.lastrowid, {"judul": b.title})
    return {"article_id": cur.lastrowid, "status": "draft"}


@router.patch("/api/knowledge/{article_id}", tags=["Basis pengetahuan"])
def ubah_artikel(article_id: int, b: ArtikelUbah, db=Depends(get_db), u=Depends(user_saat_ini)):
    """Penulis mengubah drafnya sendiri; pemegang izin maintenance.ubah boleh mengubah artikel mana pun. Mengubah artikel terbit mengembalikannya ke draf untuk ditinjau ulang."""
    a = db.execute("SELECT * FROM kb_articles WHERE article_id=?", (article_id,)).fetchone()
    if not a or not _boleh_lihat(a, u):
        raise HTTPException(404, "Artikel tidak ditemukan")
    if "maintenance.ubah" not in u["izin"] and not (a["created_by"] == u["user_id"] and a["status"] == "draft"):
        raise HTTPException(403, "Hanya penulis (selama masih draf) atau pemegang izin maintenance.ubah yang boleh mengubah artikel")
    data = {k: v for k, v in b.model_dump().items() if v is not None}
    if not data:
        raise HTTPException(422, "Tidak ada field yang diubah")
    if a["status"] == "terbit":
        data["status"] = "draft"
    db.execute(f"UPDATE kb_articles SET {', '.join(k + '=?' for k in data)}, updated_at=? WHERE article_id=?", (*data.values(), now(), article_id))
    db.commit()
    catat(db, u, "ubah_artikel", "maintenance", "kb_article", article_id, {"field": sorted(data)})
    return {"ok": True, "status": data.get("status", a["status"])}


@router.post("/api/knowledge/{article_id}/publish", tags=["Basis pengetahuan"])
def terbitkan_artikel(article_id: int, db=Depends(get_db), u=Depends(butuh_izin("maintenance.setujui"))):
    a = db.execute("SELECT status, solution FROM kb_articles WHERE article_id=?", (article_id,)).fetchone()
    if not a:
        raise HTTPException(404, "Artikel tidak ditemukan")
    if a["status"] == "terbit":
        raise HTTPException(409, "Artikel sudah terbit")
    if not (a["solution"] and a["solution"].strip()):
        raise HTTPException(422, "Artikel tanpa solusi atau isi tindakan belum boleh diterbitkan")
    db.execute("UPDATE kb_articles SET status='terbit', reviewed_by=?, published_at=?, updated_at=? WHERE article_id=?", (u["user_id"], now(), now(), article_id))
    db.commit()
    catat(db, u, "terbitkan_artikel", "maintenance", "kb_article", article_id)
    return {"status": "terbit"}


@router.post("/api/knowledge/{article_id}/archive", tags=["Basis pengetahuan"])
def arsipkan_artikel(article_id: int, db=Depends(get_db), u=Depends(butuh_izin("maintenance.setujui"))):
    cur = db.execute("UPDATE kb_articles SET status='diarsipkan', reviewed_by=?, updated_at=? WHERE article_id=? AND status<>'diarsipkan'", (u["user_id"], now(), article_id))
    if cur.rowcount == 0:
        raise HTTPException(409, "Artikel tidak ada atau sudah diarsipkan")
    db.commit()
    catat(db, u, "arsipkan_artikel", "maintenance", "kb_article", article_id)
    return {"status": "diarsipkan"}


# ================================================================ shift dan ketersediaan teknisi
class ShiftBaru(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    start_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="HH:MM")
    end_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="HH:MM")


class PenempatanShift(BaseModel):
    user_id: int
    work_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Tanggal kerja, mis. 2026-11-21")
    shift_id: int
    notes: Optional[str] = Field(None, max_length=200)


def _tanggal(s, nama):
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        raise HTTPException(422, f"{nama} harus berformat YYYY-MM-DD")


@router.get("/api/shifts", tags=["Shift"])
def daftar_shift(db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    return [dict(r) for r in db.execute("SELECT shift_id, name, start_time, end_time FROM shift_definitions WHERE active=1 ORDER BY start_time")]


@router.post("/api/shifts", status_code=201, tags=["Shift"])
def buat_shift(b: ShiftBaru, db=Depends(get_db), u=Depends(butuh_izin("maintenance.tugaskan"))):
    """Mendefinisikan shift (jam mulai dan selesai). Struktur shift resmi perlu dikonfirmasi AHM, jadi tidak ada shift bawaan."""
    if db.execute("SELECT 1 FROM shift_definitions WHERE name=?", (b.name,)).fetchone():
        raise HTTPException(409, "Nama shift sudah ada")
    cur = db.execute("INSERT INTO shift_definitions(name, start_time, end_time) VALUES (?,?,?)", (b.name, b.start_time, b.end_time))
    db.commit()
    catat(db, u, "buat_shift", "maintenance", "shift", cur.lastrowid, {"nama": b.name})
    return {"shift_id": cur.lastrowid}


@router.post("/api/shifts/assignments", status_code=201, tags=["Shift"])
def tempatkan_shift(b: PenempatanShift, db=Depends(get_db), u=Depends(butuh_izin("maintenance.tugaskan"))):
    """Menempatkan teknisi aktif pada satu shift di satu tanggal. Menempatkan lagi di tanggal yang sama mengganti shift sebelumnya."""
    _tanggal(b.work_date, "work_date")
    if not db.execute("SELECT 1 FROM shift_definitions WHERE shift_id=? AND active=1", (b.shift_id,)).fetchone():
        raise HTTPException(404, "Shift tidak ditemukan")
    t = db.execute("SELECT u.account_status, r.role_name FROM users u JOIN roles r USING(role_id) WHERE u.user_id=?", (b.user_id,)).fetchone()
    if not t or t["role_name"] != "teknisi" or t["account_status"] != "aktif":
        raise HTTPException(422, "user_id harus teknisi yang aktif")
    db.execute("INSERT INTO shift_assignments(user_id, work_date, shift_id, notes, assigned_by, created_at) VALUES (?,?,?,?,?,?) ON CONFLICT(user_id, work_date) DO UPDATE SET shift_id=excluded.shift_id, notes=excluded.notes, assigned_by=excluded.assigned_by",
               (b.user_id, b.work_date, b.shift_id, b.notes, u["user_id"], now()))
    db.commit()
    catat(db, u, "tempatkan_shift", "maintenance", "shift_assignment", f"{b.user_id}:{b.work_date}", {"shift_id": b.shift_id})
    return {"ok": True}


@router.delete("/api/shifts/assignments/{assignment_id}", tags=["Shift"])
def hapus_penempatan(assignment_id: int, db=Depends(get_db), u=Depends(butuh_izin("maintenance.tugaskan"))):
    cur = db.execute("DELETE FROM shift_assignments WHERE assignment_id=?", (assignment_id,))
    if cur.rowcount == 0:
        raise HTTPException(404, "Penempatan tidak ditemukan")
    db.commit()
    catat(db, u, "hapus_penempatan_shift", "maintenance", "shift_assignment", assignment_id)
    return {"ok": True}


@router.get("/api/shifts/schedule", tags=["Shift"])
def jadwal_shift(dari: Optional[str] = Query(None, description="YYYY-MM-DD, kosong = hari ini"), sampai: Optional[str] = Query(None, description="YYYY-MM-DD, kosong = 7 hari dari mulai"),
                 db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    a = _tanggal(dari, "dari") if dari else datetime.now(timezone.utc).date()
    z = _tanggal(sampai, "sampai") if sampai else a + timedelta(days=7)
    if z < a or (z - a).days > 62:
        raise HTTPException(422, "Rentang tanggal tidak valid (akhir sebelum mulai, atau lebih dari 62 hari)")
    hari = {}
    for r in db.execute("SELECT sa.assignment_id, sa.work_date, sa.notes, u.user_id, u.full_name, sd.name shift, sd.start_time, sd.end_time FROM shift_assignments sa JOIN users u ON u.user_id=sa.user_id "
                        "JOIN shift_definitions sd ON sd.shift_id=sa.shift_id WHERE sa.work_date BETWEEN ? AND ? ORDER BY sa.work_date, sd.start_time, u.full_name", (a.isoformat(), z.isoformat())):
        hari.setdefault(r["work_date"], []).append(dict(r))
    return {"dari": a.isoformat(), "sampai": z.isoformat(), "hari": [{"tanggal": k, "personel": v} for k, v in sorted(hari.items())]}


@router.get("/api/technicians/availability", tags=["Shift"])
def ketersediaan_teknisi(tanggal: Optional[str] = Query(None, description="YYYY-MM-DD, kosong = hari ini"), db=Depends(get_db), u=Depends(butuh_izin("maintenance.tugaskan"))):
    """Teknisi aktif pada satu tanggal: shift yang ditempati (bila ada) dan jumlah pekerjaan terjadwal pada tanggal itu. Membantu perencana memilih teknisi."""
    tgl = (_tanggal(tanggal, "tanggal") if tanggal else datetime.now(timezone.utc).date()).isoformat()
    out = []
    for t in db.execute("SELECT u.user_id, u.username, u.full_name FROM users u JOIN roles r USING(role_id) WHERE r.role_name='teknisi' AND u.account_status='aktif' ORDER BY u.full_name"):
        s = db.execute("SELECT sd.name, sd.start_time, sd.end_time FROM shift_assignments sa JOIN shift_definitions sd ON sd.shift_id=sa.shift_id WHERE sa.user_id=? AND sa.work_date=?", (t["user_id"], tgl)).fetchone()
        n = db.execute("SELECT COUNT(*) FROM maintenance_records WHERE assigned_to=? AND maintenance_status IN ('dijadwalkan','dikerjakan') AND substr(scheduled_at,1,10)=?", (t["user_id"], tgl)).fetchone()[0]
        out.append({**dict(t), "shift": dict(s) if s else None, "bertugas": s is not None, "pekerjaan_terjadwal": n})
    return {"tanggal": tgl, "teknisi": out, "catatan": "bertugas=false berarti belum ditempatkan pada shift di tanggal itu, bukan berarti libur."}
