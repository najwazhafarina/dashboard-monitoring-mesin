"""Jalur 5 (manajemen pemeliharaan, work order, inspeksi) dan jalur 6 (suku cadang dan persediaan).
Alur status pemeliharaan: diajukan -> dijadwalkan -> dikerjakan -> selesai (atau batal selama belum selesai).
Alur tinjauan (review_status) berjalan di dalam status 'diajukan': menunggu -> disetujui (atau revisi -> menunggu lagi, atau ditolak = batal).
Penugasan hanya untuk permintaan yang sudah disetujui. Supervisor yang menugaskan permintaan berstatus 'menunggu' dianggap menyetujuinya sekaligus.
Alur dan istilah ini RANCANGAN AWAL, perlu dikonfirmasi AHM."""
import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .audit import catat
from .db import get_db
from .layanan_alert import kirim_notifikasi
from .security import butuh_izin, user_saat_ini

router = APIRouter()
PRIORITAS = "^(rendah|sedang|tinggi|mendesak)$"


def now():
    return datetime.now(timezone.utc).isoformat()


class AjuanPemeliharaan(BaseModel):
    machine_id: int
    alert_id: Optional[int] = Field(None, description="Peringatan yang memicu pemeliharaan ini (boleh kosong)")
    maintenance_type: str = Field(pattern="^(korektif|preventif|inspeksi)$", description="korektif, preventif, atau inspeksi")
    description: str = Field(min_length=3)
    scheduled_at: Optional[str] = Field(None, description="Rencana waktu (UTC), boleh kosong")
    priority: str = Field("sedang", pattern=PRIORITAS, description="rendah, sedang, tinggi, atau mendesak")
    due_at: Optional[str] = Field(None, description="Tenggat pekerjaan (UTC), boleh kosong")
    instructions: Optional[str] = Field(None, description="Instruksi kerja untuk teknisi, boleh kosong")


class UbahPemeliharaan(BaseModel):
    description: Optional[str] = Field(None, min_length=3)
    priority: Optional[str] = Field(None, pattern=PRIORITAS)
    due_at: Optional[str] = None
    instructions: Optional[str] = None
    scheduled_at: Optional[str] = None


class Tinjauan(BaseModel):
    keputusan: str = Field(pattern="^(setujui|revisi|tolak)$", description="setujui, revisi (minta diperbaiki), atau tolak")
    catatan: Optional[str] = Field(None, max_length=500, description="Wajib untuk revisi dan tolak")


class Penugasan(BaseModel):
    assigned_to: int = Field(description="user_id teknisi (lihat GET /api/technicians)")
    scheduled_at: str = Field(description="Jadwal pengerjaan (UTC), mis. 2026-11-20T01:00:00Z")


class Penahanan(BaseModel):
    alasan: str = Field(min_length=3, max_length=500, description="Mengapa pekerjaan ditahan, mis. menunggu suku cadang")
    part_request_id: Optional[int] = Field(None, description="Permintaan suku cadang yang ditunggu (boleh kosong). Bila diisi, pekerjaan dilanjutkan otomatis saat permintaan itu dipenuhi")


class Aktivitas(BaseModel):
    aktivitas: str = Field(min_length=3, max_length=500)


class Inspeksi(BaseModel):
    inspection_result: str = Field(pattern="^(normal|perlu_tindak_lanjut|rusak)$")
    inspection_notes: str = Field(min_length=3)


class SukuCadangBaru(BaseModel):
    part_code: str = Field(min_length=2)
    part_name: str
    unit: str = "pcs"
    stock_quantity: int = Field(0, ge=0)
    minimum_stock: int = Field(0, ge=0)
    specification: Optional[str] = None
    storage_location: Optional[str] = None
    compatibility: Optional[list[str]] = Field(None, description="Jenis mesin yang cocok, mis. [\"CMM\", \"Contour\"]")


class Transaksi(BaseModel):
    transaction_type: str = Field(pattern="^(masuk|keluar)$", description="masuk = stok bertambah, keluar = dipakai")
    quantity: int = Field(gt=0)
    maintenance_id: Optional[int] = Field(None, description="Pemeliharaan yang memakai suku cadang (untuk transaksi keluar)")
    notes: Optional[str] = None


def _pm(db, pid):
    r = db.execute("SELECT * FROM maintenance_records WHERE maintenance_id=?", (pid,)).fetchone()
    if not r:
        raise HTTPException(404, "Pemeliharaan tidak ditemukan")
    return r


def peristiwa(db, pid, user, jenis, detail=None):
    db.execute("INSERT INTO maintenance_events(maintenance_id, user_id, username, event_type, detail, created_at) VALUES (?,?,?,?,?,?)",
               (pid, user["user_id"] if user else None, user["username"] if user else "sistem", jenis, json.dumps(detail, ensure_ascii=False) if detail is not None else None, now()))


def _pengguna_dengan_izin(db, izin):
    return [r[0] for r in db.execute("SELECT DISTINCT u.user_id FROM users u JOIN permissions p ON p.role_id=u.role_id WHERE p.permission=? AND u.account_status='aktif'", (izin,))]


def _setujui(db, pid, user, catatan=None):
    """Menandai permintaan disetujui dan menerbitkan nomor work order."""
    t = now()
    wo = f"WO-{t[:4]}{t[5:7]}-{pid:04d}"
    db.execute("UPDATE maintenance_records SET review_status='disetujui', reviewed_by=?, reviewed_at=?, review_notes=?, wo_number=COALESCE(wo_number, ?) WHERE maintenance_id=?",
               (user["user_id"], t, catatan, wo, pid))
    peristiwa(db, pid, user, "disetujui", {"catatan": catatan, "wo_number": wo})
    return wo


def terlihat(u):
    """Pengguna yang hanya boleh mengerjakan (bukan menugaskan) melihat tugasnya sendiri dan yang belum ditugaskan."""
    return "maintenance.kerjakan" in u["izin"] and "maintenance.tugaskan" not in u["izin"]


def _teks_pengguna(db, uid):
    r = db.execute("SELECT full_name FROM users WHERE user_id=?", (uid,)).fetchone() if uid else None
    return r[0] if r else None


# ---------------------------------------------------------------- pengguna (untuk penugasan)
@router.get("/api/technicians", tags=["Pemeliharaan"])
def daftar_teknisi(db=Depends(get_db), u=Depends(butuh_izin("maintenance.tugaskan"))):
    return [dict(r) for r in db.execute("SELECT u.user_id, u.username, u.full_name FROM users u JOIN roles r USING(role_id) WHERE r.role_name='teknisi' AND u.account_status='aktif' ORDER BY u.full_name")]


# ---------------------------------------------------------------- jalur 5: pemeliharaan
@router.post("/api/maintenance", status_code=201, tags=["Pemeliharaan"])
def ajukan(b: AjuanPemeliharaan, db=Depends(get_db), u=Depends(butuh_izin("maintenance.tambah"))):
    """Membuat permintaan pemeliharaan. Dari supervisor atau admin langsung disetujui; dari peran lain menunggu tinjauan supervisor."""
    m = db.execute("SELECT machine_code FROM machines WHERE machine_id=?", (b.machine_id,)).fetchone()
    if not m:
        raise HTTPException(404, "Mesin tidak ditemukan")
    if b.alert_id is not None:
        a = db.execute("SELECT machine_id FROM alerts WHERE alert_id=?", (b.alert_id,)).fetchone()
        if not a:
            raise HTTPException(404, "Peringatan tidak ditemukan")
        if a["machine_id"] != b.machine_id:
            raise HTTPException(422, "Peringatan itu milik mesin lain")
    cur = db.execute("INSERT INTO maintenance_records(machine_id, alert_id, requested_by, maintenance_type, description, maintenance_status, requested_at, scheduled_at, priority, due_at, instructions, source) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (b.machine_id, b.alert_id, u["user_id"], b.maintenance_type, b.description, "diajukan", now(), b.scheduled_at, b.priority, b.due_at, b.instructions, "alert" if b.alert_id else "manual"))
    pid = cur.lastrowid
    peristiwa(db, pid, u, "diajukan", {"jenis": b.maintenance_type, "prioritas": b.priority, "alert_id": b.alert_id})
    wo = None
    if "maintenance.setujui" in u["izin"]:
        wo = _setujui(db, pid, u, "Disetujui otomatis: diajukan oleh peran yang berwenang menyetujui")
    else:
        kirim_notifikasi(db, _pengguna_dengan_izin(db, "maintenance.setujui"), None, f"Permintaan pemeliharaan baru menunggu tinjauan: {m['machine_code']} ({b.maintenance_type}, prioritas {b.priority})")
    db.commit()
    catat(db, u, "ajukan_pemeliharaan", "maintenance", "maintenance", pid, {"machine_id": b.machine_id, "jenis": b.maintenance_type, "alert_id": b.alert_id, "prioritas": b.priority})
    return {"maintenance_id": pid, "maintenance_status": "diajukan", "review_status": "disetujui" if wo else "menunggu", "wo_number": wo}


@router.get("/api/maintenance", tags=["Pemeliharaan"])
def daftar_pemeliharaan(status: Optional[str] = Query(None, pattern="^(diajukan|dijadwalkan|dikerjakan|selesai|batal)$"), machine_id: Optional[int] = None,
                        priority: Optional[str] = Query(None, pattern=PRIORITAS), review_status: Optional[str] = Query(None, pattern="^(menunggu|disetujui|revisi|ditolak)$"),
                        ditahan: Optional[bool] = Query(None, description="true = hanya yang sedang ditahan, false = hanya yang tidak ditahan"),
                        db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    q, a = "SELECT p.*, m.machine_code FROM maintenance_records p JOIN machines m USING(machine_id) WHERE 1=1", []
    for kondisi, nilai in (("p.maintenance_status=?", status), ("p.machine_id=?", machine_id), ("p.priority=?", priority), ("p.review_status=?", review_status)):
        if nilai:
            q += " AND " + kondisi; a.append(nilai)
    if ditahan is not None:
        q += " AND p.hold_since IS NOT NULL" if ditahan else " AND p.hold_since IS NULL"
    if terlihat(u):   # teknisi hanya melihat tugasnya sendiri dan yang belum ditugaskan
        q += " AND (assigned_to=? OR assigned_to IS NULL)"; a.append(u["user_id"])
    return [{**dict(r), "ditahan": r["hold_since"] is not None} for r in db.execute(q + " ORDER BY maintenance_id DESC", a)]


@router.get("/api/maintenance/{maintenance_id}", tags=["Pemeliharaan"])
def detail_pemeliharaan(maintenance_id: int, db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    """Work order lengkap: permintaan, tinjauan, penugasan, inspeksi, suku cadang, permintaan suku cadang, dan riwayat."""
    p = _pm(db, maintenance_id)
    mc = db.execute("SELECT machine_code FROM machines WHERE machine_id=?", (p["machine_id"],)).fetchone()[0]
    ins = [dict(r) for r in db.execute("SELECT * FROM inspection_records WHERE maintenance_id=? ORDER BY inspection_id", (maintenance_id,))]
    pakai = [dict(r) for r in db.execute("""SELECT t.transaction_id, s.part_code, s.part_name, t.quantity, s.unit, t.transaction_at, t.notes FROM inventory_transactions t
                                            JOIN spare_parts s USING(part_id) WHERE t.maintenance_id=? AND t.transaction_type='keluar' ORDER BY t.transaction_id""", (maintenance_id,))]
    minta = [dict(r) for r in db.execute("""SELECT r.request_id, s.part_code, s.part_name, r.quantity, r.request_status, r.requested_at FROM part_requests r JOIN spare_parts s USING(part_id)
                                            WHERE r.maintenance_id=? ORDER BY r.request_id""", (maintenance_id,))]
    riwayat = []
    for e in db.execute("SELECT event_id, event_type, username, detail, created_at FROM maintenance_events WHERE maintenance_id=? ORDER BY event_id", (maintenance_id,)):
        x = dict(e); x["detail"] = json.loads(x["detail"]) if x["detail"] else None; riwayat.append(x)
    return {**dict(p), "ditahan": p["hold_since"] is not None, "machine_code": mc, "diajukan_oleh": _teks_pengguna(db, p["requested_by"]), "ditugaskan_ke": _teks_pengguna(db, p["assigned_to"]),
            "ditinjau_oleh": _teks_pengguna(db, p["reviewed_by"]), "inspeksi": ins, "suku_cadang_terpakai": pakai, "permintaan_suku_cadang": minta, "lampiran": _lampiran(db, maintenance_id), "riwayat": riwayat}


@router.patch("/api/maintenance/{maintenance_id}", tags=["Pemeliharaan"])
def ubah_pemeliharaan(maintenance_id: int, b: UbahPemeliharaan, db=Depends(get_db), u=Depends(user_saat_ini)):
    """Mengubah deskripsi, prioritas, tenggat, instruksi, atau jadwal selama pekerjaan belum dikerjakan.
    Boleh oleh pemegang izin maintenance.ubah, atau oleh pengaju sendiri saat permintaan diminta revisi. Mengubah permintaan berstatus revisi mengajukannya ulang untuk ditinjau."""
    p = _pm(db, maintenance_id)
    pengaju_revisi = p["requested_by"] == u["user_id"] and p["review_status"] == "revisi" and "maintenance.lihat" in u["izin"]
    if "maintenance.ubah" not in u["izin"] and not pengaju_revisi:
        raise HTTPException(403, f"Peran {u['role_tampil'] or u['role']} tidak punya izin 'maintenance.ubah'")
    if p["maintenance_status"] not in ("diajukan", "dijadwalkan"):
        raise HTTPException(409, f"Pekerjaan berstatus '{p['maintenance_status']}' tidak bisa diubah")
    data = {k: v for k, v in b.model_dump().items() if v is not None}
    if not data:
        raise HTTPException(422, "Tidak ada field yang diubah")
    berubah = {k: {"dari": p[k], "menjadi": v} for k, v in data.items() if p[k] != v}
    kolom = dict(data)
    ulang = p["review_status"] == "revisi"
    if ulang:
        kolom["review_status"] = "menunggu"
    db.execute(f"UPDATE maintenance_records SET {', '.join(k + '=?' for k in kolom)} WHERE maintenance_id=?", (*kolom.values(), maintenance_id))
    peristiwa(db, maintenance_id, u, "diubah", berubah)
    if ulang:
        peristiwa(db, maintenance_id, u, "diajukan_ulang")
        kode = db.execute("SELECT machine_code FROM machines WHERE machine_id=?", (p["machine_id"],)).fetchone()[0]
        kirim_notifikasi(db, _pengguna_dengan_izin(db, "maintenance.setujui"), None, f"Permintaan pemeliharaan {kode} diajukan ulang setelah revisi")
    db.commit()
    catat(db, u, "ubah_pemeliharaan", "maintenance", "maintenance", maintenance_id, berubah)
    return {"ok": True, "berubah": sorted(berubah), "review_status": kolom.get("review_status", p["review_status"])}


@router.post("/api/maintenance/{maintenance_id}/review", tags=["Pemeliharaan"])
def tinjau(maintenance_id: int, b: Tinjauan, db=Depends(get_db), u=Depends(butuh_izin("maintenance.setujui"))):
    """Supervisor menyetujui (terbit nomor work order), meminta revisi, atau menolak (pekerjaan menjadi batal). Revisi dan tolak wajib berisi catatan."""
    p = _pm(db, maintenance_id)
    if p["maintenance_status"] != "diajukan" or p["review_status"] != "menunggu":
        raise HTTPException(409, f"Hanya permintaan 'diajukan' yang menunggu tinjauan yang bisa ditinjau (sekarang status '{p['maintenance_status']}', tinjauan '{p['review_status']}')")
    if b.keputusan in ("revisi", "tolak") and not (b.catatan and len(b.catatan.strip()) >= 3):
        raise HTTPException(422, "Catatan wajib diisi (minimal 3 karakter) untuk revisi atau penolakan")
    wo = None
    if b.keputusan == "setujui":
        wo = _setujui(db, maintenance_id, u, b.catatan)
    elif b.keputusan == "revisi":
        db.execute("UPDATE maintenance_records SET review_status='revisi', reviewed_by=?, reviewed_at=?, review_notes=? WHERE maintenance_id=?", (u["user_id"], now(), b.catatan, maintenance_id))
        peristiwa(db, maintenance_id, u, "diminta_revisi", {"catatan": b.catatan})
    else:
        db.execute("UPDATE maintenance_records SET review_status='ditolak', maintenance_status='batal', reviewed_by=?, reviewed_at=?, review_notes=? WHERE maintenance_id=?", (u["user_id"], now(), b.catatan, maintenance_id))
        peristiwa(db, maintenance_id, u, "ditolak", {"catatan": b.catatan})
    if p["requested_by"] and p["requested_by"] != u["user_id"]:
        kode = db.execute("SELECT machine_code FROM machines WHERE machine_id=?", (p["machine_id"],)).fetchone()[0]
        kata = {"setujui": "disetujui", "revisi": "diminta direvisi", "tolak": "ditolak"}[b.keputusan]
        kirim_notifikasi(db, [p["requested_by"]], None, f"Permintaan pemeliharaan {kode} {kata}" + (f": {b.catatan}" if b.catatan else ""))
    db.commit()
    catat(db, u, "tinjau_pemeliharaan", "maintenance", "maintenance", maintenance_id, {"keputusan": b.keputusan, "catatan": b.catatan})
    return {"review_status": {"setujui": "disetujui", "revisi": "revisi", "tolak": "ditolak"}[b.keputusan], "maintenance_status": "batal" if b.keputusan == "tolak" else "diajukan", "wo_number": wo}


@router.post("/api/maintenance/{maintenance_id}/assign", tags=["Pemeliharaan"])
def tugaskan(maintenance_id: int, b: Penugasan, db=Depends(get_db), u=Depends(butuh_izin("maintenance.tugaskan"))):
    p = _pm(db, maintenance_id)
    if p["maintenance_status"] not in ("diajukan", "dijadwalkan"):
        raise HTTPException(409, f"Tidak bisa ditugaskan pada status '{p['maintenance_status']}'")
    t = db.execute("SELECT u.account_status, r.role_name FROM users u JOIN roles r USING(role_id) WHERE user_id=?", (b.assigned_to,)).fetchone()
    if not t or t["role_name"] != "teknisi" or t["account_status"] != "aktif":
        raise HTTPException(422, "assigned_to harus user_id teknisi yang aktif")
    if p["review_status"] == "revisi":
        raise HTTPException(409, "Permintaan sedang diminta revisi. Perbaiki dan ajukan ulang dulu")
    if p["review_status"] == "menunggu":
        if "maintenance.setujui" not in u["izin"]:
            raise HTTPException(409, "Permintaan belum disetujui supervisor, jadi belum bisa ditugaskan")
        _setujui(db, maintenance_id, u, "Disetujui bersamaan dengan penugasan")
    db.execute("UPDATE maintenance_records SET assigned_to=?, scheduled_at=?, maintenance_status='dijadwalkan' WHERE maintenance_id=?", (b.assigned_to, b.scheduled_at, maintenance_id))
    peristiwa(db, maintenance_id, u, "ditugaskan", {"kepada": _teks_pengguna(db, b.assigned_to), "scheduled_at": b.scheduled_at})
    kode = db.execute("SELECT machine_code FROM machines WHERE machine_id=?", (p["machine_id"],)).fetchone()[0]
    kirim_notifikasi(db, [b.assigned_to], None, f"Anda ditugaskan pada pemeliharaan {kode} ({p['maintenance_type']}), jadwal {b.scheduled_at}")
    db.commit()
    catat(db, u, "tugaskan_pemeliharaan", "maintenance", "maintenance", maintenance_id, {"assigned_to": b.assigned_to, "scheduled_at": b.scheduled_at})
    return {"maintenance_status": "dijadwalkan"}


def _pengerjaan_boleh(p, u):
    if "maintenance.tugaskan" not in u["izin"] and p["assigned_to"] != u["user_id"]:
        raise HTTPException(403, "Hanya teknisi yang ditugaskan (atau admin/supervisor) yang boleh mengubah pekerjaan ini")


@router.post("/api/maintenance/{maintenance_id}/start", tags=["Pemeliharaan"])
def mulai(maintenance_id: int, db=Depends(get_db), u=Depends(butuh_izin("maintenance.kerjakan"))):
    p = _pm(db, maintenance_id); _pengerjaan_boleh(p, u)
    if p["maintenance_status"] != "dijadwalkan":
        raise HTTPException(409, f"Hanya pekerjaan berstatus 'dijadwalkan' yang bisa dimulai (sekarang '{p['maintenance_status']}')")
    _tolak_bila_ditahan(p, "dimulai")
    db.execute("UPDATE maintenance_records SET maintenance_status='dikerjakan', started_at=? WHERE maintenance_id=?", (now(), maintenance_id))
    peristiwa(db, maintenance_id, u, "dimulai")
    db.commit()
    catat(db, u, "mulai_pemeliharaan", "maintenance", "maintenance", maintenance_id)
    return {"maintenance_status": "dikerjakan"}


def _lampiran(db, maintenance_id):
    from .layanan_lampiran import daftar_lampiran
    return daftar_lampiran(db, maintenance_id)


def _tolak_bila_ditahan(p, kata):
    if p["hold_since"]:
        raise HTTPException(409, f"Pekerjaan sedang ditahan ({p['hold_reason']}). Lanjutkan dulu lewat /resume sebelum {kata}")


def _boleh_ubah_penahanan(p, u):
    """Perencana/supervisor/admin (izin tugaskan), atau teknisi yang ditugaskan pada pekerjaan itu."""
    if "maintenance.tugaskan" not in u["izin"] and not ("maintenance.kerjakan" in u["izin"] and p["assigned_to"] == u["user_id"]):
        raise HTTPException(403, "Hanya perencana/supervisor/admin atau teknisi yang ditugaskan yang boleh menahan atau melanjutkan pekerjaan ini")


def _pihak_terkait(db, p, kecuali):
    return list({p["requested_by"], p["assigned_to"], *_pengguna_dengan_izin(db, "maintenance.setujui")} - {None, kecuali})


@router.post("/api/maintenance/{maintenance_id}/hold", tags=["Pemeliharaan"])
def tahan(maintenance_id: int, b: Penahanan, db=Depends(get_db), u=Depends(user_saat_ini)):
    """Menahan pekerjaan yang menunggu sesuatu (umumnya suku cadang). Status pekerjaan tidak berubah; yang ditandai adalah penahanannya, jadi
    pekerjaan tidak bisa dimulai/diselesaikan sampai dilanjutkan. Bila `part_request_id` diisi, pekerjaan dilanjutkan otomatis saat permintaan itu dipenuhi."""
    if "maintenance.lihat" not in u["izin"]:
        raise HTTPException(403, "Tidak punya izin 'maintenance.lihat'")
    p = _pm(db, maintenance_id); _boleh_ubah_penahanan(p, u)
    if p["maintenance_status"] not in ("diajukan", "dijadwalkan", "dikerjakan") or p["review_status"] in ("ditolak", "revisi"):
        raise HTTPException(409, f"Pekerjaan berstatus '{p['maintenance_status']}' (tinjauan '{p['review_status']}') tidak bisa ditahan")
    if p["hold_since"]:
        raise HTTPException(409, f"Pekerjaan sudah ditahan sejak {p['hold_since']}: {p['hold_reason']}")
    if b.part_request_id is not None:
        r = db.execute("SELECT maintenance_id, request_status FROM part_requests WHERE request_id=?", (b.part_request_id,)).fetchone()
        if not r:
            raise HTTPException(404, "Permintaan suku cadang tidak ditemukan")
        if r["maintenance_id"] != maintenance_id:
            raise HTTPException(422, "Permintaan suku cadang itu milik pekerjaan lain")
        if r["request_status"] in ("dipenuhi", "ditolak"):
            raise HTTPException(422, f"Permintaan suku cadang itu sudah '{r['request_status']}', tidak perlu ditunggu")
    db.execute("UPDATE maintenance_records SET hold_reason=?, hold_since=?, hold_by=?, hold_part_request_id=? WHERE maintenance_id=?", (b.alasan, now(), u["user_id"], b.part_request_id, maintenance_id))
    peristiwa(db, maintenance_id, u, "ditahan", {"alasan": b.alasan, "part_request_id": b.part_request_id})
    kode = db.execute("SELECT machine_code FROM machines WHERE machine_id=?", (p["machine_id"],)).fetchone()[0]
    pihak = _pihak_terkait(db, p, u["user_id"])
    if pihak:
        kirim_notifikasi(db, pihak, None, f"Pemeliharaan {kode} ditahan: {b.alasan}")
    db.commit()
    catat(db, u, "tahan_pemeliharaan", "maintenance", "maintenance", maintenance_id, {"alasan": b.alasan, "part_request_id": b.part_request_id})
    return {"ditahan": True, "maintenance_status": p["maintenance_status"]}


def lanjutkan_pekerjaan(db, p, user, alasan="dilanjutkan"):
    """Menghapus penanda tahan, mencatat riwayat, dan memberi tahu pihak terkait. Dipakai /resume dan pemenuhan permintaan suku cadang."""
    db.execute("UPDATE maintenance_records SET hold_reason=NULL, hold_since=NULL, hold_by=NULL, hold_part_request_id=NULL WHERE maintenance_id=?", (p["maintenance_id"],))
    peristiwa(db, p["maintenance_id"], user, "dilanjutkan", {"keterangan": alasan, "ditahan_sejak": p["hold_since"]})
    kode = db.execute("SELECT machine_code FROM machines WHERE machine_id=?", (p["machine_id"],)).fetchone()[0]
    pihak = _pihak_terkait(db, p, user["user_id"] if user else None)
    if pihak:
        kirim_notifikasi(db, pihak, None, f"Pemeliharaan {kode} dilanjutkan ({alasan})")


@router.post("/api/maintenance/{maintenance_id}/resume", tags=["Pemeliharaan"])
def lanjutkan(maintenance_id: int, db=Depends(get_db), u=Depends(user_saat_ini)):
    """Melanjutkan pekerjaan yang ditahan."""
    if "maintenance.lihat" not in u["izin"]:
        raise HTTPException(403, "Tidak punya izin 'maintenance.lihat'")
    p = _pm(db, maintenance_id); _boleh_ubah_penahanan(p, u)
    if not p["hold_since"]:
        raise HTTPException(409, "Pekerjaan ini tidak sedang ditahan")
    lanjutkan_pekerjaan(db, p, u, "dilanjutkan oleh " + u["username"])
    db.commit()
    catat(db, u, "lanjutkan_pemeliharaan", "maintenance", "maintenance", maintenance_id)
    return {"ditahan": False, "maintenance_status": p["maintenance_status"]}


@router.post("/api/maintenance/{maintenance_id}/activities", status_code=201, tags=["Pemeliharaan"])
def catat_aktivitas(maintenance_id: int, b: Aktivitas, db=Depends(get_db), u=Depends(butuh_izin("maintenance.kerjakan"))):
    """Teknisi mencatat aktivitas yang dilakukan selama pekerjaan berlangsung (masuk ke riwayat work order)."""
    p = _pm(db, maintenance_id); _pengerjaan_boleh(p, u)
    if p["maintenance_status"] != "dikerjakan":
        raise HTTPException(409, "Aktivitas hanya bisa dicatat saat pekerjaan berstatus 'dikerjakan'")
    peristiwa(db, maintenance_id, u, "aktivitas", {"aktivitas": b.aktivitas})
    db.commit()
    return {"ok": True}


@router.post("/api/maintenance/{maintenance_id}/complete", tags=["Pemeliharaan"])
def selesai(maintenance_id: int, db=Depends(get_db), u=Depends(butuh_izin("maintenance.kerjakan"))):
    p = _pm(db, maintenance_id); _pengerjaan_boleh(p, u)
    if p["maintenance_status"] != "dikerjakan":
        raise HTTPException(409, f"Hanya pekerjaan berstatus 'dikerjakan' yang bisa diselesaikan (sekarang '{p['maintenance_status']}')")
    _tolak_bila_ditahan(p, "diselesaikan")
    if not db.execute("SELECT 1 FROM inspection_records WHERE maintenance_id=?", (maintenance_id,)).fetchone():
        raise HTTPException(409, "Catat minimal satu inspeksi sebelum menyelesaikan pekerjaan")
    db.execute("UPDATE maintenance_records SET maintenance_status='selesai', completed_at=? WHERE maintenance_id=?", (now(), maintenance_id))
    peristiwa(db, maintenance_id, u, "selesai")
    kode = db.execute("SELECT machine_code FROM machines WHERE machine_id=?", (p["machine_id"],)).fetchone()[0]
    penerima = {p["requested_by"], p["reviewed_by"], *_pengguna_dengan_izin(db, "maintenance.setujui")} - {None, u["user_id"]}
    if penerima:
        kirim_notifikasi(db, list(penerima), None, f"Pemeliharaan {kode} ({p['maintenance_type']}) selesai dikerjakan oleh {u['username']}" + (f" - {p['wo_number']}" if p["wo_number"] else ""))
    db.commit()
    catat(db, u, "selesai_pemeliharaan", "maintenance", "maintenance", maintenance_id)
    return {"maintenance_status": "selesai", "catatan": "Peringatan terkait (kalau ada) tidak ditutup otomatis; tutup lewat /api/alerts/{id}/resolve."}


@router.post("/api/maintenance/{maintenance_id}/cancel", tags=["Pemeliharaan"])
def batalkan(maintenance_id: int, db=Depends(get_db), u=Depends(butuh_izin("maintenance.setujui"))):
    p = _pm(db, maintenance_id)
    if p["maintenance_status"] in ("selesai", "batal"):
        raise HTTPException(409, f"Pekerjaan berstatus '{p['maintenance_status']}' tidak bisa dibatalkan")
    db.execute("UPDATE maintenance_records SET maintenance_status='batal' WHERE maintenance_id=?", (maintenance_id,))
    peristiwa(db, maintenance_id, u, "dibatalkan")
    db.commit()
    catat(db, u, "batal_pemeliharaan", "maintenance", "maintenance", maintenance_id)
    return {"maintenance_status": "batal"}


@router.post("/api/maintenance/{maintenance_id}/inspections", status_code=201, tags=["Pemeliharaan"])
def catat_inspeksi(maintenance_id: int, b: Inspeksi, db=Depends(get_db), u=Depends(butuh_izin("maintenance.kerjakan"))):
    p = _pm(db, maintenance_id); _pengerjaan_boleh(p, u)
    if p["maintenance_status"] != "dikerjakan":
        raise HTTPException(409, "Inspeksi hanya bisa dicatat saat pekerjaan berstatus 'dikerjakan'")
    cur = db.execute("INSERT INTO inspection_records(maintenance_id, technician_id, inspected_at, inspection_result, inspection_notes) VALUES (?,?,?,?,?)",
                     (maintenance_id, u["user_id"], now(), b.inspection_result, b.inspection_notes))
    peristiwa(db, maintenance_id, u, "inspeksi", {"hasil": b.inspection_result})
    db.commit()
    catat(db, u, "catat_inspeksi", "maintenance", "inspection", cur.lastrowid, {"maintenance_id": maintenance_id, "hasil": b.inspection_result})
    return {"inspection_id": cur.lastrowid}


# ---------------------------------------------------------------- jalur 6: suku cadang
def baris_part(r):
    d = dict(r)
    try:
        d["compatibility"] = json.loads(d["compatibility"]) if d.get("compatibility") else None
    except ValueError:
        d["compatibility"] = None
    return d


@router.get("/api/spare-parts", tags=["Suku cadang"])
def daftar_suku_cadang(stok_rendah: bool = Query(False, description="true = hanya yang stoknya sudah di batas minimum atau kurang"),
                       jenis_mesin: Optional[str] = Query(None, description="Saring yang cocok untuk jenis mesin ini, mis. CMM"), db=Depends(get_db), u=Depends(butuh_izin("parts.lihat"))):
    q = "SELECT *, (stock_quantity <= minimum_stock) AS stok_rendah FROM spare_parts"
    if stok_rendah:
        q += " WHERE stock_quantity <= minimum_stock"
    out = [baris_part(r) for r in db.execute(q + " ORDER BY part_code")]
    if jenis_mesin:
        out = [x for x in out if x["compatibility"] and jenis_mesin in x["compatibility"]]
    return out


@router.post("/api/spare-parts", status_code=201, tags=["Suku cadang"])
def tambah_suku_cadang(b: SukuCadangBaru, db=Depends(get_db), u=Depends(butuh_izin("parts.tambah"))):
    if db.execute("SELECT 1 FROM spare_parts WHERE part_code=?", (b.part_code,)).fetchone():
        raise HTTPException(409, "Kode suku cadang sudah ada")
    cur = db.execute("INSERT INTO spare_parts(part_code, part_name, stock_quantity, minimum_stock, unit, updated_at, specification, storage_location, compatibility) VALUES (?,?,?,?,?,?,?,?,?)",
                     (b.part_code, b.part_name, b.stock_quantity, b.minimum_stock, b.unit, now(), b.specification, b.storage_location, json.dumps(b.compatibility) if b.compatibility else None))
    if b.stock_quantity > 0:
        db.execute("INSERT INTO inventory_transactions(part_id, user_id, transaction_type, quantity, transaction_at, notes) VALUES (?,?,?,?,?,?)",
                   (cur.lastrowid, u["user_id"], "masuk", b.stock_quantity, now(), "Stok awal"))
    db.commit()
    catat(db, u, "tambah_suku_cadang", "parts", "spare_part", cur.lastrowid, {"kode": b.part_code})
    return {"part_id": cur.lastrowid}


def beri_tahu_stok_rendah(db, part_id, stok_lama):
    """Notifikasi ke pengguna pengelola stok saat stok baru turun mencapai atau di bawah batas minimum (hanya saat melintasi batas)."""
    p = db.execute("SELECT part_code, part_name, stock_quantity, minimum_stock FROM spare_parts WHERE part_id=?", (part_id,)).fetchone()
    if stok_lama > p["minimum_stock"] and p["stock_quantity"] <= p["minimum_stock"]:
        kirim_notifikasi(db, _pengguna_dengan_izin(db, "parts.ubah"), None, f"Stok rendah: {p['part_code']} {p['part_name']} tersisa {p['stock_quantity']} (minimum {p['minimum_stock']})")


@router.post("/api/spare-parts/{part_id}/transactions", status_code=201, tags=["Suku cadang"])
def catat_transaksi(part_id: int, b: Transaksi, db=Depends(get_db), u=Depends(butuh_izin("parts.lihat"))):
    lama = db.execute("SELECT stock_quantity FROM spare_parts WHERE part_id=?", (part_id,)).fetchone()
    if not lama:
        raise HTTPException(404, "Suku cadang tidak ditemukan")
    perlu = "parts.ubah" if b.transaction_type == "masuk" else "parts.kerjakan"
    if perlu not in u["izin"]:
        raise HTTPException(403, f"Peran {u['role_tampil'] or u['role']} tidak punya izin '{perlu}'")
    if b.maintenance_id is not None:
        p = db.execute("SELECT maintenance_status, assigned_to FROM maintenance_records WHERE maintenance_id=?", (b.maintenance_id,)).fetchone()
        if not p:
            raise HTTPException(404, "Pemeliharaan tidak ditemukan")
        if b.transaction_type == "keluar" and p["maintenance_status"] != "dikerjakan":
            raise HTTPException(409, "Suku cadang hanya bisa dipakai pada pekerjaan berstatus 'dikerjakan'")
    elif b.transaction_type == "keluar":
        raise HTTPException(422, "Transaksi keluar wajib mencantumkan maintenance_id")
    if b.transaction_type == "keluar":
        cur = db.execute("UPDATE spare_parts SET stock_quantity=stock_quantity-?, updated_at=? WHERE part_id=? AND stock_quantity>=?", (b.quantity, now(), part_id, b.quantity))
        if cur.rowcount == 0:
            raise HTTPException(409, "Stok tidak cukup")
    else:
        db.execute("UPDATE spare_parts SET stock_quantity=stock_quantity+?, updated_at=? WHERE part_id=?", (b.quantity, now(), part_id))
    t = db.execute("INSERT INTO inventory_transactions(part_id, maintenance_id, user_id, transaction_type, quantity, transaction_at, notes) VALUES (?,?,?,?,?,?,?)",
                   (part_id, b.maintenance_id, u["user_id"], b.transaction_type, b.quantity, now(), b.notes)).lastrowid
    if b.transaction_type == "keluar":
        beri_tahu_stok_rendah(db, part_id, lama["stock_quantity"])
    sisa = db.execute("SELECT stock_quantity, minimum_stock FROM spare_parts WHERE part_id=?", (part_id,)).fetchone()
    db.commit()
    catat(db, u, "transaksi_stok", "parts", "spare_part", part_id, {"jenis": b.transaction_type, "jumlah": b.quantity, "maintenance_id": b.maintenance_id})
    return {"transaction_id": t, "stok_sekarang": sisa["stock_quantity"], "stok_rendah": sisa["stock_quantity"] <= sisa["minimum_stock"]}


@router.get("/api/spare-parts/{part_id}/transactions", tags=["Suku cadang"])
def riwayat_transaksi(part_id: int, db=Depends(get_db), u=Depends(butuh_izin("parts.lihat"))):
    return [dict(r) for r in db.execute("SELECT * FROM inventory_transactions WHERE part_id=? ORDER BY transaction_id DESC", (part_id,))]