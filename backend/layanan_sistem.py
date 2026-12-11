"""Tahap E (bagian 3): administrasi sistem. Kesehatan sistem, pemantauan penerimaan data, kualitas data, dan pencadangan basis data.
Pemulihan cadangan lewat API dengan pengaman: konfirmasi PULIHKAN, pemeriksaan cadangan, dan cadangan otomatis kondisi saat ini."""
import os
import re
import sqlite3
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .audit import catat
from .db import DATASET_DB, ROOT, SCHEMA, get_db, migrasi
from .layanan_pantau import KONFIGURASI_BAWAAN, kesegaran, konfigurasi_mesin
from .security import butuh_izin

router = APIRouter()
TABEL = ("users", "machines", "machine_signals", "quality_records", "prediction_results", "alerts", "maintenance_records", "downtime_events", "maintenance_costs",
         "spare_parts", "kb_articles", "shift_assignments", "audit_logs", "notifications")


def _berkas_db(db):
    r = db.execute("PRAGMA database_list").fetchone()
    return r["file"] if r and r["file"] else None


def _folder_cadangan(db):
    f = _berkas_db(db)
    return os.path.join(os.path.dirname(os.path.abspath(f)) if f else ROOT, "backups")


@router.get("/api/system/health", tags=["Sistem"])
def kesehatan(db=Depends(get_db), u=Depends(butuh_izin("admin.lihat"))):
    """Pemeriksaan cepat: basis data aplikasi, basis data dataset, berkas model, dan jumlah baris tiap tabel utama."""
    f = _berkas_db(db)
    try:
        ok_db = db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    except sqlite3.Error:
        ok_db = False
    folder_model = os.path.join(ROOT, "models")
    model = sorted(x for x in os.listdir(folder_model) if x.endswith(".joblib")) if os.path.isdir(folder_model) else []
    tabel = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABEL}
    komponen = {"database_aplikasi": {"ok": ok_db, "ukuran_mb": round(os.path.getsize(f) / 1048576, 2) if f and os.path.exists(f) else None},
                "database_dataset": {"ok": os.path.exists(DATASET_DB)},
                "berkas_model": {"ok": len(model) > 0, "jumlah": len(model), "nama": model}}
    return {"status": "sehat" if all(k["ok"] for k in komponen.values()) else "perlu_perhatian", "waktu": datetime.now(timezone.utc).isoformat(), "komponen": komponen, "jumlah_baris": tabel}


@router.get("/api/system/ingestion", tags=["Sistem"])
def penerimaan_data(db=Depends(get_db), u=Depends(butuh_izin("admin.lihat"))):
    """Per mesin: sinyal terakhir, kesegarannya, jumlah sinyal, dan checkpoint stream."""
    out = []
    for m in db.execute("SELECT * FROM machines ORDER BY machine_code"):
        n = db.execute("SELECT COUNT(*), MIN(recorded_at), MAX(recorded_at) FROM machine_signals WHERE machine_id=?", (m["machine_id"],)).fetchone()
        cp = db.execute("SELECT instance_id, next_sequence, updated_at FROM stream_checkpoints WHERE machine_id=?", (m["machine_id"],)).fetchone()
        out.append({"machine_id": m["machine_id"], "machine_code": m["machine_code"], "jumlah_sinyal": n[0], "dari": n[1], "sampai": n[2],
                    "kesegaran": kesegaran(db, m["machine_id"], konfigurasi_mesin(m)), "checkpoint": dict(cp) if cp else None})
    return {"mesin": out, "ringkasan": {"segar": sum(x["kesegaran"]["status"] == "segar" for x in out), "terlambat": sum(x["kesegaran"]["status"] == "terlambat" for x in out),
                                        "tidak_tersedia": sum(x["kesegaran"]["status"] == "tidak_tersedia" for x in out)}}


@router.get("/api/system/data-quality", tags=["Sistem"])
def kualitas_data(db=Depends(get_db), u=Depends(butuh_izin("admin.lihat"))):
    """Per mesin: sebaran status kualitas data sinyal, jumlah nilai kosong atau UNAVAILABLE, dan persentase data valid. Pembagi nol menghasilkan tersedia=false."""
    out = []
    for m in db.execute("SELECT machine_id, machine_code FROM machines ORDER BY machine_code"):
        mid = m["machine_id"]
        total = db.execute("SELECT COUNT(*) FROM machine_signals WHERE machine_id=?", (mid,)).fetchone()[0]
        sebaran = {(r[0] or "tanpa_status"): r[1] for r in db.execute("SELECT data_quality_status, COUNT(*) FROM machine_signals WHERE machine_id=? GROUP BY 1", (mid,))}
        kosong = db.execute("SELECT COUNT(*) FROM machine_signals WHERE machine_id=? AND (data_quality_status='hilang' OR (value_num IS NULL AND (value_text IS NULL OR value_text IN ('', 'UNAVAILABLE'))))", (mid,)).fetchone()[0]
        out.append({"machine_id": mid, "machine_code": m["machine_code"], "jumlah_sinyal": total, "sebaran_status": sebaran, "nilai_kosong": kosong,
                    "persen_valid": {"tersedia": True, "nilai": round((total - kosong) / total * 100, 2)} if total else {"tersedia": False, "alasan": "Belum ada sinyal"}})
    return {"mesin": out, "definisi": "Valid = status bukan 'hilang' dan ada nilai angka atau teks yang bukan UNAVAILABLE"}


@router.post("/api/system/backups", status_code=201, tags=["Sistem"])
def buat_cadangan(db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    """Membuat salinan konsisten basis data aplikasi (memakai fitur backup SQLite) di folder backups/. Memulihkan dilakukan manual."""
    f = _berkas_db(db)
    if not f:
        raise HTTPException(409, "Basis data berada di memori, tidak bisa dicadangkan")
    folder = _folder_cadangan(db)
    os.makedirs(folder, exist_ok=True)
    nama = f"backend-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')}.db"
    tujuan = os.path.join(folder, nama)
    dst = sqlite3.connect(tujuan)
    try:
        db.backup(dst)
    finally:
        dst.close()
    catat(db, u, "buat_cadangan", "admin", "backup", nama)
    return {"nama": nama, "ukuran_mb": round(os.path.getsize(tujuan) / 1048576, 3)}


class Pulihkan(BaseModel):
    konfirmasi: str = Field(description="Ketik persis: PULIHKAN")


@router.post("/api/system/backups/{nama}/restore", tags=["Sistem"])
def pulihkan_cadangan(nama: str, b: Pulihkan, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    """Memulihkan basis data aplikasi dari satu cadangan. Pengamanan: harus mengetik konfirmasi PULIHKAN; cadangan diperiksa dulu (utuh dan berisi tabel inti);
    kondisi saat ini otomatis dicadangkan lebih dulu sebagai backend-prapulih-...db supaya pemulihan bisa dibatalkan. Setelah pulih, akun yang tidak ada di cadangan harus login ulang."""
    if b.konfirmasi != "PULIHKAN":
        raise HTTPException(422, "Konfirmasi salah. Kirim konfirmasi: \"PULIHKAN\"")
    if not re.fullmatch(r"backend-[A-Za-z0-9-]+\.db", nama):
        raise HTTPException(422, "Nama cadangan tidak valid")
    folder = _folder_cadangan(db)
    sumber = os.path.join(folder, nama)
    if not os.path.isfile(sumber):
        raise HTTPException(404, "Cadangan tidak ditemukan")
    try:
        src = sqlite3.connect(f"file:{sumber}?mode=ro", uri=True)
        ok = src.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        tabel = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.Error:
        raise HTTPException(422, "Berkas cadangan rusak atau bukan basis data SQLite")
    if not ok or not {"users", "roles", "permissions", "machines"} <= tabel:
        src.close()
        raise HTTPException(422, "Cadangan tidak lolos pemeriksaan (rusak atau tidak berisi tabel inti)")
    pengaman = f"backend-prapulih-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')}.db"
    dst = sqlite3.connect(os.path.join(folder, pengaman))
    try:
        db.backup(dst)
    finally:
        dst.close()
    try:
        src.backup(db)
    finally:
        src.close()
    db.executescript(SCHEMA)     # cadangan lama mungkin belum punya tabel atau kolom terbaru
    migrasi(db)
    db.commit()
    catat(db, None, "pulihkan_cadangan", "admin", "backup", nama, {"oleh": u["username"], "cadangan_pengaman": pengaman}, username=u["username"])
    return {"ok": True, "dipulihkan_dari": nama, "cadangan_pengaman": pengaman, "catatan": "Bila akun Anda tidak ada di cadangan itu, login ulang. Untuk membatalkan, pulihkan dari cadangan_pengaman."}


@router.get("/api/system/backups", tags=["Sistem"])
def daftar_cadangan(db=Depends(get_db), u=Depends(butuh_izin("admin.lihat"))):
    folder = _folder_cadangan(db)
    items = []
    if os.path.isdir(folder):
        for x in sorted(os.listdir(folder), reverse=True):
            if re.fullmatch(r"backend-[A-Za-z0-9-]+\.db", x):
                p = os.path.join(folder, x)
                items.append({"nama": x, "ukuran_mb": round(os.path.getsize(p) / 1048576, 3), "dibuat": datetime.fromtimestamp(os.path.getmtime(p), timezone.utc).isoformat()})
    return {"folder": "backups/", "jumlah": len(items), "items": items, "catatan": "Untuk memulihkan: POST /api/system/backups/{nama}/restore dengan konfirmasi PULIHKAN."}
