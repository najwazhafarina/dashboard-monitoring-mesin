"""Tahap D: perencanaan pemeliharaan. Dashboard, kalender, indikator kinerja (MTTR, MTBF, completion rate, overdue rate), riwayat per mesin, dan rekomendasi.
Definisi indikator di sini RANCANGAN AWAL dan dihitung dari data aplikasi, bukan dari catatan downtime mesin (belum ada). Perlu dikonfirmasi dengan Pak Edwin."""
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from . import layanan_prediksi as lp
from .db import get_db
from .layanan_pemeliharaan import terlihat
from .security import butuh_izin

router = APIRouter()
TERBUKA = ("diajukan", "dijadwalkan", "dikerjakan")
URUT_PRIORITAS = {"mendesak": 0, "tinggi": 1, "sedang": 2, "rendah": 3}


def _dt(s):
    """Membaca waktu ISO (bentuk '...Z' maupun '+00:00', dengan atau tanpa pecahan detik). Hasil selalu berzona UTC."""
    if not s:
        return None
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _batas(r):
    """Tenggat pekerjaan: due_at bila ada, kalau tidak jadwal pengerjaan."""
    return _dt(r["due_at"] or r["scheduled_at"])


def _baris(db, u, machine_id=None):
    q, a = "SELECT p.*, m.machine_code FROM maintenance_records p JOIN machines m USING(machine_id) WHERE 1=1", []
    if machine_id:
        q += " AND p.machine_id=?"; a.append(machine_id)
    if terlihat(u):
        q += " AND (p.assigned_to=? OR p.assigned_to IS NULL)"; a.append(u["user_id"])
    return db.execute(q, a).fetchall()


def _ringkas(r, sekarang=None):
    d = {"maintenance_id": r["maintenance_id"], "wo_number": r["wo_number"], "machine_code": r["machine_code"], "maintenance_type": r["maintenance_type"], "priority": r["priority"],
         "maintenance_status": r["maintenance_status"], "review_status": r["review_status"], "scheduled_at": r["scheduled_at"], "due_at": r["due_at"]}
    if sekarang and _batas(r):
        d["hari_terlambat"] = round((sekarang - _batas(r)).total_seconds() / 86400, 1)
    return d


# ---------------------------------------------------------------- dashboard
@router.get("/api/maintenance/dashboard", tags=["Pemeliharaan"])
def dashboard(db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    """Ringkasan: jumlah per status, menunggu tinjauan, terbuka per prioritas, jadwal 7 hari ke depan, dan pekerjaan terlambat."""
    sekarang = datetime.now(timezone.utc)
    rows = _baris(db, u)
    per_status = {s: 0 for s in ("diajukan", "dijadwalkan", "dikerjakan", "selesai", "batal")}
    prio = {p: 0 for p in URUT_PRIORITAS}
    terlambat, depan = [], []
    for r in rows:
        per_status[r["maintenance_status"]] += 1
        if r["maintenance_status"] in TERBUKA:
            prio[r["priority"]] += 1
            b = _batas(r)
            if b and b < sekarang:
                terlambat.append(r)
            if r["maintenance_status"] == "dijadwalkan" and r["scheduled_at"] and sekarang <= _dt(r["scheduled_at"]) <= sekarang + timedelta(days=7):
                depan.append(r)
    terlambat.sort(key=lambda r: (URUT_PRIORITAS[r["priority"]], _batas(r)))
    depan.sort(key=lambda r: _dt(r["scheduled_at"]))
    return {"dibuat_pada": sekarang.isoformat(), "per_status": per_status,
            "menunggu_tinjauan": sum(1 for r in rows if r["maintenance_status"] == "diajukan" and r["review_status"] == "menunggu"),
            "perlu_revisi": sum(1 for r in rows if r["review_status"] == "revisi" and r["maintenance_status"] == "diajukan"),
            "jumlah_ditahan": sum(1 for r in rows if r["hold_since"] and r["maintenance_status"] in TERBUKA),
            "terbuka_per_prioritas": prio, "jumlah_terlambat": len(terlambat), "terlambat": [_ringkas(r, sekarang) for r in terlambat[:20]],
            "tujuh_hari_ke_depan": [_ringkas(r) for r in depan[:20]]}


# ---------------------------------------------------------------- kalender
@router.get("/api/maintenance/calendar", tags=["Pemeliharaan"])
def kalender(dari: Optional[str] = Query(None, description="Tanggal mulai (UTC), mis. 2026-11-01. Kosong = hari ini"), sampai: Optional[str] = Query(None, description="Tanggal akhir, kosong = 30 hari dari mulai"),
             machine_id: Optional[int] = None, db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    """Pekerjaan terjadwal per tanggal (UTC). Pekerjaan batal tidak ditampilkan. Rentang maksimal 366 hari."""
    try:
        a = _dt(dari) if dari else datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        z = _dt(sampai) if sampai else a + timedelta(days=30)
    except ValueError:
        raise HTTPException(422, "Format tanggal tidak dikenali, pakai mis. 2026-11-01 atau 2026-11-01T00:00:00Z")
    if z < a or (z - a).days > 366:
        raise HTTPException(422, "Rentang tanggal tidak valid (akhir sebelum mulai, atau lebih dari 366 hari)")
    hari = {}
    for r in _baris(db, u, machine_id):
        if r["maintenance_status"] == "batal" or not r["scheduled_at"]:
            continue
        t = _dt(r["scheduled_at"])
        if a <= t <= z:
            hari.setdefault(t.strftime("%Y-%m-%d"), []).append((t, r))
    return {"dari": a.isoformat(), "sampai": z.isoformat(), "zona_waktu": "UTC",
            "hari": [{"tanggal": k, "pekerjaan": [{**_ringkas(r), "jam": t.strftime("%H:%M")} for t, r in sorted(v, key=lambda x: x[0])]} for k, v in sorted(hari.items())]}


# ---------------------------------------------------------------- kinerja
def _rata(x):
    return round(sum(x) / len(x), 2) if x else None


@router.get("/api/maintenance/performance", tags=["Pemeliharaan"])
def kinerja(machine_id: Optional[int] = None, dari: Optional[str] = None, sampai: Optional[str] = None, db=Depends(get_db), u=Depends(butuh_izin("report.lihat"))):
    """Completion rate, overdue rate, MTTR, MTBF, total downtime, dan total biaya (rupiah). Downtime dan biaya tersedia=false bila belum ada catatan.
    Definisi: lihat field 'definisi' pada hasil. Butuh izin report.lihat."""
    try:
        a, z = _dt(dari), _dt(sampai)
    except ValueError:
        raise HTTPException(422, "Format tanggal tidak dikenali")
    return hitung_kinerja(db, machine_id, a, z)


def hitung_kinerja(db, machine_id=None, a=None, z=None):
    """Dipakai juga oleh modul laporan. a dan z: batas waktu (datetime) atau None."""
    rows = list(db.execute("SELECT p.*, m.machine_code FROM maintenance_records p JOIN machines m USING(machine_id)" + (" WHERE p.machine_id=?" if machine_id else ""), (machine_id,) if machine_id else ()))
    rows = [r for r in rows if (not a or _dt(r["requested_at"]) >= a) and (not z or _dt(r["requested_at"]) <= z)]
    sekarang = datetime.now(timezone.utc)
    batal = [r for r in rows if r["maintenance_status"] == "batal"]
    selesai = [r for r in rows if r["maintenance_status"] == "selesai"]
    aktif = [r for r in rows if r["maintenance_status"] != "batal"]
    cr = round(len(selesai) / len(aktif) * 100, 1) if aktif else None
    dengan_batas = [r for r in aktif if _batas(r)]
    telat = [r for r in dengan_batas if (_dt(r["completed_at"]) or sekarang) > _batas(r)]
    orate = round(len(telat) / len(dengan_batas) * 100, 1) if dengan_batas else None
    durasi = [(_dt(r["completed_at"]) - _dt(r["started_at"])).total_seconds() / 3600 for r in selesai if r["maintenance_type"] == "korektif" and r["started_at"] and r["completed_at"]]
    per_mesin = {}
    for r in aktif:
        if r["maintenance_type"] == "korektif":
            per_mesin.setdefault(r["machine_id"], []).append(_dt(r["requested_at"]))
    jarak = []
    for ts in per_mesin.values():
        ts.sort()
        jarak += [(ts[i + 1] - ts[i]).total_seconds() / 86400 for i in range(len(ts) - 1)]

    ids = [r["maintenance_id"] for r in rows if r["maintenance_status"] != "batal"]
    biaya = None
    if ids:
        biaya = db.execute(f"SELECT COUNT(*), COALESCE(SUM(amount),0) FROM maintenance_costs WHERE maintenance_id IN ({','.join('?' * len(ids))})", ids).fetchone()
    q, qa = "SELECT machine_id, category, started_at, ended_at FROM downtime_events WHERE 1=1", []
    if machine_id:
        q += " AND machine_id=?"; qa.append(machine_id)
    dt_rows = [r for r in db.execute(q, qa) if (not a or _dt(r["started_at"]) >= a) and (not z or _dt(r["started_at"]) <= z)]
    dt_jam = sum(((_dt(r["ended_at"]) or sekarang) - _dt(r["started_at"])).total_seconds() / 3600 for r in dt_rows)

    # MTTR dan MTBF dari catatan downtime kategori 'kerusakan' (definisi baku). Bila belum ada, dipakai pendekatan dari data pekerjaan.
    rusak = [r for r in dt_rows if r["category"] == "kerusakan" and r["ended_at"]]
    mttr_dt = _rata([(_dt(r["ended_at"]) - _dt(r["started_at"])).total_seconds() / 3600 for r in rusak])
    jam_operasi = 0.0
    for m in db.execute("SELECT machine_id FROM machines" + (" WHERE machine_id=?" if machine_id else ""), (machine_id,) if machine_id else ()):
        awal = db.execute("SELECT MIN(recorded_at) FROM machine_signals WHERE machine_id=?", (m["machine_id"],)).fetchone()[0]
        mulai = a or (_dt(awal) if awal else None)
        if not mulai:
            continue
        akhir = z or sekarang
        if akhir <= mulai:
            continue
        mati = sum(((_dt(r["ended_at"]) or sekarang) - _dt(r["started_at"])).total_seconds() / 3600 for r in dt_rows if r["machine_id"] == m["machine_id"])
        jam_operasi += max(0.0, (akhir - mulai).total_seconds() / 3600 - mati)
    mtbf_dt = round(jam_operasi / len(rusak), 1) if rusak and jam_operasi > 0 else None

    def hasil(nilai, satuan, alasan):
        return {"tersedia": True, "nilai": nilai, "satuan": satuan} if nilai is not None else {"tersedia": False, "alasan": alasan}
    return {"jumlah_pekerjaan": len(rows), "selesai": len(selesai), "batal": len(batal), "terbuka": len([r for r in rows if r["maintenance_status"] in TERBUKA]),
            "completion_rate": hasil(cr, "persen", "Belum ada pekerjaan selain yang dibatalkan"),
            "overdue_rate": hasil(orate, "persen", "Belum ada pekerjaan yang punya tenggat atau jadwal"),
            "mttr": {**hasil(mttr_dt, "jam", ""), "sumber": "downtime"} if mttr_dt is not None else {**hasil(_rata(durasi), "jam", "Belum ada downtime kerusakan yang ditutup, dan belum ada pekerjaan korektif selesai yang punya waktu mulai dan selesai"), "sumber": "pendekatan_dari_pekerjaan"},
            "mtbf": {**hasil(mtbf_dt, "jam", ""), "sumber": "downtime"} if mtbf_dt is not None else {**hasil(_rata(jarak), "hari", "Belum ada downtime kerusakan, dan butuh minimal 2 pekerjaan korektif pada mesin yang sama"), "sumber": "pendekatan_dari_pekerjaan"},
            "downtime": {"tersedia": True, "jumlah_kejadian": len(dt_rows), "total_jam": round(dt_jam, 2)} if dt_rows else {"tersedia": False, "alasan": "Belum ada catatan downtime pada rentang ini"},
            "biaya": {"tersedia": True, "mata_uang": "IDR", "total": biaya[1], "jumlah_catatan": biaya[0]} if biaya and biaya[0] else {"tersedia": False, "alasan": "Belum ada catatan biaya pada rentang ini"},
            "definisi": {"completion_rate": "selesai dibagi semua pekerjaan selain batal, dikali 100%",
                         "overdue_rate": "pekerjaan yang selesai setelah tenggat, atau belum selesai dan sudah lewat tenggat, dibagi pekerjaan yang punya tenggat (due_at, kalau kosong jadwal)",
                         "mttr": "sumber=downtime: rata-rata lama downtime berkategori kerusakan yang sudah ditutup. sumber=pendekatan_dari_pekerjaan (dipakai hanya bila belum ada downtime kerusakan): rata-rata lama pengerjaan pekerjaan korektif",
                         "mtbf": "sumber=downtime: (waktu pengamatan semua mesin dalam cakupan dikurangi total downtime) dibagi jumlah downtime kerusakan; pengamatan dimulai dari sinyal pertama tiap mesin atau batas 'dari', sampai 'sampai' atau sekarang. sumber=pendekatan_dari_pekerjaan: rata-rata jarak antar permintaan korektif pada mesin yang sama",
                         "downtime": "jumlah jam dari catatan downtime yang mulai pada rentang; yang masih berjalan dihitung sampai sekarang",
                         "biaya": "jumlah catatan biaya pada pekerjaan selain batal"}}


# ---------------------------------------------------------------- riwayat dan rekomendasi per mesin
def _mesin(db, machine_id):
    m = db.execute("SELECT * FROM machines WHERE machine_id=?", (machine_id,)).fetchone()
    if not m:
        raise HTTPException(404, "Mesin tidak ditemukan")
    return m


@router.get("/api/machines/{machine_id}/maintenance-history", tags=["Pemeliharaan"])
def riwayat_mesin(machine_id: int, limit: int = Query(50, ge=1, le=200), db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    """Riwayat pekerjaan selesai pada satu mesin: tindakan, pelaksana, hasil inspeksi, dan suku cadang yang dipakai (terbaru di atas)."""
    m = _mesin(db, machine_id)
    out = []
    for r in db.execute("SELECT * FROM maintenance_records WHERE machine_id=? AND maintenance_status='selesai' ORDER BY completed_at DESC LIMIT ?", (machine_id, limit)):
        nama = db.execute("SELECT full_name FROM users WHERE user_id=?", (r["assigned_to"],)).fetchone() if r["assigned_to"] else None
        out.append({"maintenance_id": r["maintenance_id"], "wo_number": r["wo_number"], "maintenance_type": r["maintenance_type"], "description": r["description"], "priority": r["priority"],
                    "pelaksana": nama[0] if nama else None, "started_at": r["started_at"], "completed_at": r["completed_at"],
                    "inspeksi": [dict(x) for x in db.execute("SELECT inspected_at, inspection_result, inspection_notes FROM inspection_records WHERE maintenance_id=? ORDER BY inspection_id", (r["maintenance_id"],))],
                    "suku_cadang": [dict(x) for x in db.execute("SELECT s.part_code, s.part_name, t.quantity FROM inventory_transactions t JOIN spare_parts s USING(part_id) WHERE t.maintenance_id=? AND t.transaction_type='keluar'", (r["maintenance_id"],))]})
    return {"machine_code": m["machine_code"], "jumlah": len(out), "riwayat": out}


@router.get("/api/machines/{machine_id}/maintenance-recommendation", tags=["Pemeliharaan"])
def rekomendasi(machine_id: int, db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    """Saran pemeriksaan atau pemeliharaan dari prediksi terakhir, alert terbuka, dan pekerjaan yang sedang berjalan. Hanya saran: keputusan tetap di tangan supervisor dan teknisi."""
    m = _mesin(db, machine_id)
    p = db.execute("SELECT * FROM prediction_results WHERE machine_id=? ORDER BY COALESCE(window_start, predicted_at) DESC, prediction_id DESC LIMIT 1", (machine_id,)).fetchone()
    alert = [dict(r) for r in db.execute("SELECT alert_id, category, severity, title FROM alerts WHERE machine_id=? AND alert_status IN ('baru','diakui') ORDER BY alert_id DESC", (machine_id,))]
    berjalan = [dict(r) for r in db.execute("SELECT maintenance_id, wo_number, maintenance_type, maintenance_status FROM maintenance_records WHERE machine_id=? AND maintenance_status IN ('diajukan','dijadwalkan','dikerjakan')", (machine_id,))]
    saran, prioritas, jenis = [], None, None
    if p and p["risk_level"] == "TINGGI":
        prioritas, jenis = "tinggi", "inspeksi"
        saran.append("Risiko prediksi TINGGI: jadwalkan inspeksi teknisi lebih awal dan jangan menunggu mesin berhenti.")
    elif p and p["risk_level"] == "SEDANG":
        prioritas, jenis = "sedang", "inspeksi"
        saran.append("Risiko prediksi SEDANG: masukkan inspeksi ke jadwal terdekat.")
    elif p:
        saran.append("Risiko prediksi RENDAH: lanjutkan pemantauan rutin.")
    else:
        saran.append("Belum ada prediksi untuk mesin ini, jalankan prediksi dulu.")
    if any(a["severity"] in ("tinggi", "kritis") for a in alert):
        prioritas = "tinggi" if prioritas != "mendesak" else prioritas
        jenis = jenis or "korektif"
        saran.append("Ada alert tingkat tinggi yang belum selesai: tinjau alert dan hubungkan ke permintaan pemeliharaan (isi alert_id).")
    if berjalan:
        saran.append(f"Sudah ada {len(berjalan)} pekerjaan terbuka pada mesin ini. Cek dulu agar tidak dobel.")
    return {"machine_code": m["machine_code"], "prediksi_terakhir": lp.beri_label(dict(p)) if p else None, "alert_terbuka": alert, "pekerjaan_terbuka": berjalan,
            "rekomendasi": saran, "usulan": {"maintenance_type": jenis, "priority": prioritas} if jenis else None,
            "perlu_validasi_teknisi": True, "label_simulasi": lp.LABEL_SIMULASI,
            "catatan": "Saran dari aturan sederhana atas hasil model simulasi. Bukan keputusan perbaikan otomatis."}