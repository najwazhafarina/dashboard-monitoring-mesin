"""Tahap D: suku cadang lanjutan. Detail dan ubah suku cadang, permintaan suku cadang untuk pekerjaan, riwayat pemakaian, dan ringkasan persediaan.
Alur permintaan: diminta -> disetujui (atau ditolak) -> dipenuhi (stok keluar untuk pekerjaan itu). Alur ini RANCANGAN AWAL, perlu dikonfirmasi AHM."""
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .audit import catat
from .db import get_db
from .layanan_alert import kirim_notifikasi
from .layanan_pemeliharaan import _pengguna_dengan_izin, baris_part, beri_tahu_stok_rendah, peristiwa
from .security import butuh_izin, user_saat_ini

router = APIRouter()


def now():
    return datetime.now(timezone.utc).isoformat()


class UbahSukuCadang(BaseModel):
    part_name: Optional[str] = Field(None, min_length=2)
    unit: Optional[str] = None
    minimum_stock: Optional[int] = Field(None, ge=0)
    specification: Optional[str] = None
    storage_location: Optional[str] = None
    compatibility: Optional[list[str]] = None


class PermintaanBaru(BaseModel):
    part_id: int
    quantity: int = Field(gt=0)
    notes: Optional[str] = Field(None, max_length=300)


class Keputusan(BaseModel):
    keputusan: str = Field(pattern="^(setujui|tolak)$")
    catatan: Optional[str] = Field(None, max_length=300, description="Wajib untuk penolakan")


def _part(db, part_id):
    r = db.execute("SELECT *, (stock_quantity <= minimum_stock) AS stok_rendah FROM spare_parts WHERE part_id=?", (part_id,)).fetchone()
    if not r:
        raise HTTPException(404, "Suku cadang tidak ditemukan")
    return r


# ---------------------------------------------------------------- detail dan ubah
@router.get("/api/spare-parts/{part_id}", tags=["Suku cadang"])
def detail_suku_cadang(part_id: int, db=Depends(get_db), u=Depends(butuh_izin("parts.lihat"))):
    """Detail suku cadang: spesifikasi, lokasi simpan, kompatibilitas mesin, stok, permintaan terbuka, dan 10 transaksi terakhir."""
    d = baris_part(_part(db, part_id))
    d["permintaan_terbuka"] = db.execute("SELECT COALESCE(SUM(quantity),0) FROM part_requests WHERE part_id=? AND request_status IN ('diminta','disetujui')", (part_id,)).fetchone()[0]
    d["transaksi_terakhir"] = [dict(r) for r in db.execute("SELECT transaction_id, transaction_type, quantity, transaction_at, maintenance_id, notes FROM inventory_transactions WHERE part_id=? ORDER BY transaction_id DESC LIMIT 10", (part_id,))]
    return d


@router.patch("/api/spare-parts/{part_id}", tags=["Suku cadang"])
def ubah_suku_cadang(part_id: int, b: UbahSukuCadang, db=Depends(get_db), u=Depends(butuh_izin("parts.ubah"))):
    """Mengubah data master suku cadang. Stok tidak diubah di sini (pakai transaksi masuk atau keluar supaya tercatat)."""
    lama = _part(db, part_id)
    data = {k: v for k, v in b.model_dump().items() if v is not None}
    if not data:
        raise HTTPException(422, "Tidak ada field yang diubah")
    simpan = {k: (json.dumps(v) if k == "compatibility" else v) for k, v in data.items()}
    berubah = {k: {"dari": lama[k], "menjadi": v} for k, v in simpan.items() if lama[k] != v}
    db.execute(f"UPDATE spare_parts SET {', '.join(k + '=?' for k in simpan)}, updated_at=? WHERE part_id=?", (*simpan.values(), now(), part_id))
    db.commit()
    catat(db, u, "ubah_suku_cadang", "parts", "spare_part", part_id, berubah)
    return {"ok": True, "berubah": sorted(berubah)}


# ---------------------------------------------------------------- permintaan suku cadang
@router.post("/api/maintenance/{maintenance_id}/part-requests", status_code=201, tags=["Suku cadang"])
def minta_suku_cadang(maintenance_id: int, b: PermintaanBaru, db=Depends(get_db), u=Depends(user_saat_ini)):
    """Meminta suku cadang untuk satu pekerjaan. Boleh oleh teknisi yang ditugaskan atau pemegang izin maintenance.tugaskan. Pekerjaan harus belum selesai atau batal."""
    p = db.execute("SELECT maintenance_status, assigned_to, machine_id FROM maintenance_records WHERE maintenance_id=?", (maintenance_id,)).fetchone()
    if not p:
        raise HTTPException(404, "Pemeliharaan tidak ditemukan")
    boleh = "maintenance.tugaskan" in u["izin"] or ("maintenance.kerjakan" in u["izin"] and p["assigned_to"] == u["user_id"])
    if not boleh:
        raise HTTPException(403, "Hanya teknisi yang ditugaskan atau perencana/supervisor yang boleh meminta suku cadang untuk pekerjaan ini")
    if p["maintenance_status"] not in ("diajukan", "dijadwalkan", "dikerjakan"):
        raise HTTPException(409, f"Pekerjaan berstatus '{p['maintenance_status']}' tidak bisa meminta suku cadang")
    part = _part(db, b.part_id)
    rid = db.execute("INSERT INTO part_requests(maintenance_id, part_id, quantity, requested_by, requested_at, notes) VALUES (?,?,?,?,?,?)", (maintenance_id, b.part_id, b.quantity, u["user_id"], now(), b.notes)).lastrowid
    peristiwa(db, maintenance_id, u, "minta_suku_cadang", {"part_code": part["part_code"], "jumlah": b.quantity})
    kirim_notifikasi(db, _pengguna_dengan_izin(db, "parts.ubah"), None, f"Permintaan suku cadang baru: {part['part_code']} x{b.quantity} untuk pekerjaan #{maintenance_id}")
    db.commit()
    catat(db, u, "minta_suku_cadang", "parts", "part_request", rid, {"maintenance_id": maintenance_id, "part_id": b.part_id, "jumlah": b.quantity})
    return {"request_id": rid, "request_status": "diminta", "stok_saat_ini": part["stock_quantity"]}


@router.get("/api/part-requests", tags=["Suku cadang"])
def daftar_permintaan(status: Optional[str] = Query(None, pattern="^(diminta|disetujui|ditolak|dipenuhi)$"), maintenance_id: Optional[int] = None,
                      db=Depends(get_db), u=Depends(butuh_izin("parts.lihat"))):
    q, a = ("SELECT r.request_id, r.maintenance_id, mr.wo_number, m.machine_code, s.part_code, s.part_name, r.quantity, s.stock_quantity, r.request_status, r.requested_at, "
            "r.decided_at, r.decision_notes, r.fulfilled_at, r.notes, u.username diminta_oleh FROM part_requests r JOIN spare_parts s ON s.part_id=r.part_id "
            "JOIN maintenance_records mr ON mr.maintenance_id=r.maintenance_id JOIN machines m ON m.machine_id=mr.machine_id LEFT JOIN users u ON u.user_id=r.requested_by WHERE 1=1"), []
    if status:
        q += " AND r.request_status=?"; a.append(status)
    if maintenance_id:
        q += " AND r.maintenance_id=?"; a.append(maintenance_id)
    return [dict(r) for r in db.execute(q + " ORDER BY r.request_id DESC", a)]


def _permintaan(db, rid):
    r = db.execute("SELECT * FROM part_requests WHERE request_id=?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "Permintaan suku cadang tidak ditemukan")
    return r


@router.post("/api/part-requests/{request_id}/decision", tags=["Suku cadang"])
def putuskan_permintaan(request_id: int, b: Keputusan, db=Depends(get_db), u=Depends(butuh_izin("parts.ubah"))):
    """Menyetujui atau menolak permintaan suku cadang (hanya yang berstatus diminta). Penolakan wajib berisi catatan."""
    r = _permintaan(db, request_id)
    if r["request_status"] != "diminta":
        raise HTTPException(409, f"Permintaan berstatus '{r['request_status']}' sudah diputuskan")
    if b.keputusan == "tolak" and not (b.catatan and len(b.catatan.strip()) >= 3):
        raise HTTPException(422, "Catatan wajib diisi (minimal 3 karakter) untuk penolakan")
    status = "disetujui" if b.keputusan == "setujui" else "ditolak"
    db.execute("UPDATE part_requests SET request_status=?, decided_by=?, decided_at=?, decision_notes=? WHERE request_id=?", (status, u["user_id"], now(), b.catatan, request_id))
    peristiwa(db, r["maintenance_id"], u, "keputusan_suku_cadang", {"request_id": request_id, "keputusan": status, "catatan": b.catatan})
    if r["requested_by"] and r["requested_by"] != u["user_id"]:
        kirim_notifikasi(db, [r["requested_by"]], None, f"Permintaan suku cadang #{request_id} {status}" + (f": {b.catatan}" if b.catatan else ""))
    db.commit()
    catat(db, u, "putuskan_permintaan_suku_cadang", "parts", "part_request", request_id, {"keputusan": status})
    return {"request_status": status}


@router.post("/api/part-requests/{request_id}/fulfill", tags=["Suku cadang"])
def penuhi_permintaan(request_id: int, db=Depends(get_db), u=Depends(butuh_izin("parts.ubah"))):
    """Menyerahkan suku cadang yang sudah disetujui: stok berkurang dan tercatat sebagai pemakaian pada pekerjaan itu. Pekerjaan harus berstatus dijadwalkan atau dikerjakan."""
    r = _permintaan(db, request_id)
    if r["request_status"] != "disetujui":
        raise HTTPException(409, f"Hanya permintaan 'disetujui' yang bisa dipenuhi (sekarang '{r['request_status']}')")
    p = db.execute("SELECT * FROM maintenance_records WHERE maintenance_id=?", (r["maintenance_id"],)).fetchone()
    if p["maintenance_status"] not in ("dijadwalkan", "dikerjakan"):
        raise HTTPException(409, f"Pekerjaan berstatus '{p['maintenance_status']}', suku cadang hanya diserahkan untuk pekerjaan 'dijadwalkan' atau 'dikerjakan'")
    lama = db.execute("SELECT stock_quantity FROM spare_parts WHERE part_id=?", (r["part_id"],)).fetchone()[0]
    cur = db.execute("UPDATE spare_parts SET stock_quantity=stock_quantity-?, updated_at=? WHERE part_id=? AND stock_quantity>=?", (r["quantity"], now(), r["part_id"], r["quantity"]))
    if cur.rowcount == 0:
        raise HTTPException(409, f"Stok tidak cukup (tersedia {lama}, diminta {r['quantity']})")
    db.execute("INSERT INTO inventory_transactions(part_id, maintenance_id, user_id, transaction_type, quantity, transaction_at, notes) VALUES (?,?,?,?,?,?,?)",
               (r["part_id"], r["maintenance_id"], u["user_id"], "keluar", r["quantity"], now(), f"Permintaan #{request_id}"))
    db.execute("UPDATE part_requests SET request_status='dipenuhi', fulfilled_at=? WHERE request_id=?", (now(), request_id))
    beri_tahu_stok_rendah(db, r["part_id"], lama)
    peristiwa(db, r["maintenance_id"], u, "suku_cadang_diserahkan", {"request_id": request_id, "jumlah": r["quantity"]})
    if p["hold_part_request_id"] == request_id:     # pekerjaan yang menunggu suku cadang ini dilanjutkan otomatis
        from .layanan_pemeliharaan import lanjutkan_pekerjaan
        lanjutkan_pekerjaan(db, p, u, f"suku cadang permintaan #{request_id} sudah diserahkan")
    if r["requested_by"] and r["requested_by"] != u["user_id"]:
        kirim_notifikasi(db, [r["requested_by"]], None, f"Suku cadang untuk permintaan #{request_id} sudah diserahkan")
    sisa = db.execute("SELECT stock_quantity, minimum_stock FROM spare_parts WHERE part_id=?", (r["part_id"],)).fetchone()
    db.commit()
    catat(db, u, "penuhi_permintaan_suku_cadang", "parts", "part_request", request_id, {"jumlah": r["quantity"]})
    return {"request_status": "dipenuhi", "stok_sekarang": sisa["stock_quantity"], "stok_rendah": sisa["stock_quantity"] <= sisa["minimum_stock"]}


# ---------------------------------------------------------------- pemakaian dan ringkasan
@router.get("/api/parts-usage", tags=["Suku cadang"])
def riwayat_pemakaian(part_id: Optional[int] = None, machine_id: Optional[int] = None, dari: Optional[str] = None, sampai: Optional[str] = None,
                      limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), db=Depends(get_db), u=Depends(butuh_izin("parts.lihat"))):
    """Riwayat pemakaian suku cadang per work order dan per mesin (transaksi keluar), terbaru di atas."""
    w, a = ["t.transaction_type='keluar'"], []
    for kondisi, nilai in (("t.part_id=?", part_id), ("mr.machine_id=?", machine_id), ("t.transaction_at>=?", dari), ("t.transaction_at<=?", sampai)):
        if nilai:
            w.append(kondisi); a.append(nilai)
    dasar = ("FROM inventory_transactions t JOIN spare_parts s ON s.part_id=t.part_id LEFT JOIN maintenance_records mr ON mr.maintenance_id=t.maintenance_id "
             "LEFT JOIN machines m ON m.machine_id=mr.machine_id LEFT JOIN users u ON u.user_id=t.user_id WHERE " + " AND ".join(w))
    total, jumlah = db.execute("SELECT COUNT(*), COALESCE(SUM(t.quantity),0) " + dasar, a).fetchone()
    items = [dict(r) for r in db.execute("SELECT t.transaction_id, t.transaction_at, s.part_code, s.part_name, t.quantity, s.unit, t.maintenance_id, mr.wo_number, m.machine_code, u.username petugas, t.notes "
                                         + dasar + " ORDER BY t.transaction_id DESC LIMIT ? OFFSET ?", (*a, limit, offset))]
    return {"total_transaksi": total, "total_jumlah_dipakai": jumlah, "limit": limit, "offset": offset, "items": items}


@router.get("/api/inventory/summary", tags=["Suku cadang"])
def ringkasan_persediaan(db=Depends(get_db), u=Depends(butuh_izin("parts.lihat"))):
    """Ringkasan stok, pemakaian 90 hari terakhir, dan kebutuhan pengadaan (kekurangan dari stok minimum ditambah permintaan yang belum dipenuhi)."""
    batas = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
    parts = db.execute("SELECT part_id, part_code, part_name, unit, stock_quantity, minimum_stock FROM spare_parts ORDER BY part_code").fetchall()
    pakai = {r[0]: r[1] for r in db.execute("SELECT part_id, SUM(quantity) FROM inventory_transactions WHERE transaction_type='keluar' AND transaction_at>=? GROUP BY part_id", (batas,))}
    minta = {r[0]: r[1] for r in db.execute("SELECT part_id, SUM(quantity) FROM part_requests WHERE request_status IN ('diminta','disetujui') GROUP BY part_id")}
    rendah = [x for x in parts if x["stock_quantity"] <= x["minimum_stock"]]
    return {"jumlah_jenis": len(parts), "jumlah_stok_rendah": len(rendah), "habis": [x["part_code"] for x in parts if x["stock_quantity"] == 0],
            "pemakaian_90_hari": sorted([{"part_code": x["part_code"], "part_name": x["part_name"], "dipakai": pakai[x["part_id"]]} for x in parts if x["part_id"] in pakai], key=lambda d: -d["dipakai"])[:10],
            "kebutuhan_pengadaan": [{"part_code": x["part_code"], "part_name": x["part_name"], "stok": x["stock_quantity"], "minimum": x["minimum_stock"], "kekurangan_dari_minimum": max(0, x["minimum_stock"] - x["stock_quantity"]),
                                     "permintaan_belum_dipenuhi": minta.get(x["part_id"], 0)} for x in parts if x["stock_quantity"] <= x["minimum_stock"] or minta.get(x["part_id"])],
            "permintaan_terbuka": sum(minta.values()) if minta else 0}