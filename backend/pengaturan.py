"""Pengaturan sistem (global). Disimpan di tabel system_settings dengan nilai bawaan di sini.
Hanya parameter OPERASIONAL yang bisa diubah. Ambang risiko model (ambang_sedang, ambang_tinggi) sengaja TIDAK bisa diubah lewat pengaturan:
ambang itu bagian dari model yang sudah divalidasi (K1-K6); mengubahnya diam-diam akan membuat angka validasi tidak berlaku lagi.
Kata sandi SMTP tidak disimpan di database; dibaca dari variabel lingkungan SMTP_PASSWORD."""
import json
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .audit import catat
from .db import get_db
from .security import butuh_izin

router = APIRouter(prefix="/api/admin")
TINGKAT_NOTIF = ("informasi", "rendah", "sedang", "tinggi", "kritis")

# kunci: (tipe, bawaan, aturan, deskripsi, rahasia)
DEFINISI = {
    "alert.prediktif_min_tingkat": ("enum", "SEDANG", ("SEDANG", "TINGGI"), "Tingkat risiko prediksi terendah yang membuat alert prediktif (SEDANG = alert untuk SEDANG dan TINGGI; TINGGI = hanya TINGGI)", False),
    "tren.ambang_arah": ("float", 0.05, (0.01, 0.5), "Selisih skor antar prediksi yang dianggap naik atau turun pada tren risiko", False),
    "estimasi.min_titik": ("int", 5, (3, 50), "Jumlah prediksi minimal untuk menghitung estimasi waktu menuju risiko TINGGI", False),
    "estimasi.maks_titik": ("int", 30, (5, 200), "Jumlah prediksi terbaru yang dipakai untuk estimasi", False),
    "alert.evaluasi_otomatis": ("bool", True, None, "Aturan alert (data terlambat, mesin berhenti, error, kualitas, jadwal terlambat) dievaluasi otomatis di belakang layar, tanpa menunggu ada yang menekan tombol", False),
    "alert.interval_evaluasi_menit": ("int", 5, (1, 1440), "Jarak antar evaluasi alert otomatis (menit)", False),
    "downtime.otomatis": ("bool", True, None, "Evaluasi alert otomatis membuka dan menutup downtime dari status mesin STOPPED pada jam operasi", False),
    "model.cek_otomatis": ("bool", True, None, "Pemantau di belakang layar memeriksa secara berkala apakah model perlu dilatih ulang", False),
    "model.interval_cek_jam": ("int", 24, (1, 720), "Jarak antar pemeriksaan otomatis (jam)", False),
    "model.retrain_otomatis": ("bool", True, None, "Bila pemeriksaan menyimpulkan perlu, latih ulang otomatis (bila mati, hanya ditandai di dashboard)", False),
    "model.aktifkan_otomatis": ("bool", True, None, "Model hasil latih ulang yang lolos uji kelayakan langsung dipakai (bila mati, tetap berstatus kandidat sampai diaktifkan manual)", False),
    "model.maks_umur_hari": ("int", 90, (7, 730), "Model dianggap perlu diperbarui bila lebih tua dari ini (hari)", False),
    "model.min_kejadian_baru": ("int", 5, (1, 100), "Model dianggap perlu diperbarui bila ada kejadian kerusakan baru sebanyak ini sejak dilatih", False),
    "model.ambang_drift_psi": ("float", 0.25, (0.1, 1.0), "Nilai PSI per fitur yang dianggap sudah bergeser jelas (0.25 = patokan umum)", False),
    "model.maks_fitur_bergeser": ("float", 0.2, (0.05, 1.0), "Bila porsi fitur yang bergeser mencapai ini, model dianggap perlu diperbarui", False),
    "model.min_recall_kejadian": ("float", 0.8, (0.3, 1.0), "Bila kurang dari porsi ini kejadian kerusakan baru yang didahului peringatan sedang atau tinggi (7 hari sebelumnya), model dianggap perlu diperbarui", False),
    "model.jeda_retrain_hari": ("int", 7, (1, 90), "Jarak minimal antar pelatihan ulang otomatis untuk satu mesin (hari)", False),
    "data.ringkas_otomatis": ("bool", True, None, "Pekerja di belakang layar meringkas data mentah per hari, menghapus data mentah yang sudah lewat masa simpan, dan menjalankan prediksi harian", False),
    "data.retensi_mentah_hari": ("int", 90, (14, 3650), "Data sinyal mentah (machine_signals) yang lebih tua dari ini dihapus, hanya untuk hari yang sudah punya ringkasan harian. Jangan lebih pendek dari selang kalibrasi mesin", False),
    "data.retensi_stream_hari": ("int", 14, (3, 365), "Pengamatan mentah di live_stream.db yang lebih tua dari ini dihapus (yang terbaru selalu disisakan)", False),
    "prediksi.harian_otomatis": ("bool", True, None, "Prediksi dari data live dijalankan otomatis sekali sehari untuk tiap mesin", False),
    "prediksi.jam_harian_wib": ("int", 6, (0, 23), "Jam (WIB) paling awal prediksi harian dijalankan", False),
    "notifikasi.min_tingkat": ("enum", "tinggi", TINGKAT_NOTIF, "Tingkat alert terendah yang dikirim ke email atau webhook (notifikasi di dashboard tetap semua)", False),
    "notifikasi.webhook_aktif": ("bool", False, None, "Kirim notifikasi ke webhook (cocok untuk Slack, Teams, atau layanan lain yang menerima JSON)", False),
    "notifikasi.webhook_url": ("str", "", None, "Alamat webhook. Harus https (http hanya untuk localhost)", True),
    "notifikasi.email_aktif": ("bool", False, None, "Kirim notifikasi ke email pengguna yang punya alamat email", False),
    "notifikasi.smtp_host": ("str", "", None, "Server SMTP", False),
    "notifikasi.smtp_port": ("int", 587, (1, 65535), "Port SMTP", False),
    "notifikasi.smtp_tls": ("bool", True, None, "Pakai STARTTLS", False),
    "notifikasi.smtp_user": ("str", "", None, "Nama pengguna SMTP (kata sandi lewat variabel lingkungan SMTP_PASSWORD)", False),
    "notifikasi.smtp_dari": ("str", "", None, "Alamat pengirim email", False),
}


def _cek(kunci, nilai):
    tipe, _, aturan, _, _ = DEFINISI[kunci]
    if tipe == "bool":
        if not isinstance(nilai, bool):
            raise HTTPException(422, f"{kunci}: harus true atau false")
    elif tipe == "int":
        if isinstance(nilai, bool) or not isinstance(nilai, int) or not aturan[0] <= nilai <= aturan[1]:
            raise HTTPException(422, f"{kunci}: harus bilangan bulat {aturan[0]} sampai {aturan[1]}")
    elif tipe == "float":
        if isinstance(nilai, bool) or not isinstance(nilai, (int, float)) or not aturan[0] <= nilai <= aturan[1]:
            raise HTTPException(422, f"{kunci}: harus angka {aturan[0]} sampai {aturan[1]}")
        nilai = float(nilai)
    elif tipe == "enum":
        if nilai not in aturan:
            raise HTTPException(422, f"{kunci}: pilihan {', '.join(aturan)}")
    else:
        if not isinstance(nilai, str) or len(nilai) > 300:
            raise HTTPException(422, f"{kunci}: harus teks maksimal 300 karakter")
        nilai = nilai.strip()
        if kunci == "notifikasi.webhook_url" and nilai and not re.match(r"^(https://[^\s/]+|http://(localhost|127\.0\.0\.1)(:\d+)?)(/\S*)?$", nilai):
            raise HTTPException(422, "notifikasi.webhook_url: harus diawali https:// (http:// hanya untuk localhost)")
        if kunci == "notifikasi.smtp_dari" and nilai and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", nilai):
            raise HTTPException(422, "notifikasi.smtp_dari: format email tidak valid")
    return nilai


def ambil(db, kunci):
    """Nilai pengaturan (bawaan bila belum pernah diubah). Dibaca tiap dipanggil, jadi perubahan langsung berlaku."""
    r = db.execute("SELECT value FROM system_settings WHERE key=?", (kunci,)).fetchone()
    if r:
        try:
            return json.loads(r[0])
        except ValueError:
            pass
    return DEFINISI[kunci][1]


def _tampil(kunci, nilai):
    if DEFINISI[kunci][4] and nilai:
        return "…" + nilai[-6:]
    return nilai


class PengaturanUbah(BaseModel):
    nilai: dict[str, Any]


@router.get("/settings", tags=["Administrasi"])
def daftar_pengaturan(db=Depends(get_db), u=Depends(butuh_izin("admin.lihat"))):
    """Semua pengaturan dengan nilai sekarang, nilai bawaan, dan penjelasan. Alamat webhook hanya ditampilkan 6 karakter terakhir."""
    out = []
    for k, (tipe, bawaan, aturan, ket, rahasia) in DEFINISI.items():
        r = db.execute("SELECT s.updated_at, u.username FROM system_settings s LEFT JOIN users u ON u.user_id=s.updated_by WHERE s.key=?", (k,)).fetchone()
        out.append({"kunci": k, "tipe": tipe, "nilai": _tampil(k, ambil(db, k)), "bawaan": bawaan, "aturan": list(aturan) if aturan else None, "keterangan": ket,
                    "diubah_oleh": r["username"] if r else None, "diubah_pada": r["updated_at"] if r else None})
    return {"pengaturan": out, "catatan": "Ambang risiko model tidak bisa diubah di sini (bagian dari model tervalidasi). Kata sandi SMTP lewat variabel lingkungan SMTP_PASSWORD."}


@router.patch("/settings", tags=["Administrasi"])
def ubah_pengaturan(b: PengaturanUbah, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    """Mengubah satu atau lebih pengaturan sekaligus. Bila ada satu yang tidak valid, tidak ada yang berubah."""
    if not b.nilai:
        raise HTTPException(422, "Tidak ada pengaturan yang diubah")
    tak_dikenal = [k for k in b.nilai if k not in DEFINISI]
    if tak_dikenal:
        raise HTTPException(422, f"Kunci tidak dikenal: {', '.join(tak_dikenal)}")
    baru = {k: _cek(k, v) for k, v in b.nilai.items()}
    # saling-ketergantungan
    cek_min, cek_maks = baru.get("estimasi.min_titik", ambil(db, "estimasi.min_titik")), baru.get("estimasi.maks_titik", ambil(db, "estimasi.maks_titik"))
    if cek_min > cek_maks:
        raise HTTPException(422, "estimasi.min_titik tidak boleh lebih besar dari estimasi.maks_titik")
    if baru.get("notifikasi.webhook_aktif") and not (baru.get("notifikasi.webhook_url") or ambil(db, "notifikasi.webhook_url")):
        raise HTTPException(422, "Isi notifikasi.webhook_url dulu sebelum mengaktifkan webhook")
    if baru.get("notifikasi.email_aktif") and not (baru.get("notifikasi.smtp_host") or ambil(db, "notifikasi.smtp_host")):
        raise HTTPException(422, "Isi notifikasi.smtp_host dulu sebelum mengaktifkan email")
    t = datetime.now(timezone.utc).isoformat()
    perubahan = {}
    for k, v in baru.items():
        lama = ambil(db, k)
        if lama != v:
            perubahan[k] = {"dari": _tampil(k, lama), "menjadi": _tampil(k, v)}
        db.execute("INSERT INTO system_settings(key, value, updated_by, updated_at) VALUES (?,?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                   (k, json.dumps(v), u["user_id"], t))
    db.commit()
    catat(db, u, "ubah_pengaturan", "admin", "settings", None, perubahan)
    return {"ok": True, "berubah": sorted(perubahan)}