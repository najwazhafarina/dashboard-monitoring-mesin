"""Tahap C: peringatan (alert), penugasan, riwayat, evaluasi aturan, dan notifikasi di dalam dashboard.
Kategori alert, matriks tingkat keparahan, dan aturan evaluasi di sini adalah RANCANGAN AWAL. Perlu disepakati dengan Pak Edwin atau AHM.
Notifikasi selalu muncul di dalam dashboard. Email dan webhook (Slack, Teams, dan sejenisnya) bersifat opsional, mati secara bawaan, diatur di pengaturan, dan dikirim lewat antrean (layanan_notifikasi.py)."""
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from . import layanan_pantau as pantau
from .audit import catat
from .db import get_db
from .security import butuh_izin, user_saat_ini

router = APIRouter()

KATEGORI = {
    "prediktif": "Alert dari hasil model prediksi (risiko penurunan kondisi)",
    "kondisi_mesin": "Kondisi mesin, mis. pesan error fatal dari mesin",
    "kualitas": "Kualitas pengukuran di bawah batas (butuh quality_rate_min pada konfigurasi mesin)",
    "jadwal_maintenance": "Pekerjaan maintenance melewati tenggat jadwal",
    "downtime": "Mesin berhenti (STOPPED)",
    "ketersediaan_data": "Data mesin terlambat atau tidak diterima",
}
TINGKAT = ("informasi", "rendah", "sedang", "tinggi", "kritis")
SARAN = {
    "kondisi_mesin": "Periksa pesan error pada mesin dan hubungi teknisi untuk pemeriksaan.",
    "kualitas": "Periksa probe, kalibrasi, dan hasil ukur terakhir.",
    "jadwal_maintenance": "Tinjau jadwal, tugaskan teknisi, atau jadwalkan ulang pekerjaan yang terlambat.",
    "downtime": "Pastikan penyebab mesin berhenti dan catat alasannya.",
    "ketersediaan_data": "Periksa koneksi agent MTConnect dan gateway sensor.",
    "prediktif": "Jadwalkan pemeriksaan teknisi lebih awal; jangan menunggu mesin berhenti.",
}


def now():
    return datetime.now(timezone.utc).isoformat()


def catat_peristiwa(db, alert_id, user, jenis, detail=None):
    db.execute("INSERT INTO alert_events(alert_id, user_id, username, event_type, detail, created_at) VALUES (?,?,?,?,?,?)",
               (alert_id, user["user_id"] if user else None, user["username"] if user else "sistem", jenis, json.dumps(detail, ensure_ascii=False) if detail is not None else None, now()))


def kirim_notifikasi(db, user_ids, alert_id, pesan, severity=None):
    """Notifikasi di dashboard selalu dibuat. Bila email/webhook aktif di pengaturan dan severity memenuhi batas, pesan juga masuk antrean pengiriman eksternal."""
    t = now()
    db.executemany("INSERT INTO notifications(user_id, alert_id, message, created_at) VALUES (?,?,?,?)", [(i, alert_id, pesan, t) for i in sorted(set(user_ids))])
    from .layanan_notifikasi import antre
    antre(db, user_ids, alert_id, pesan, severity)


WIB = timezone(timedelta(hours=7))


def _jam_operasi(waktu):
    """Jam operasi (usulan, dari rancangan model): Senin sampai Sabtu 07:00 sampai 23:00 WIB. Di luar itu STOPPED dianggap wajar, bukan downtime."""
    d = pantau._waktu(waktu).astimezone(WIB)
    return d.weekday() < 6 and 7 <= d.hour < 23


def _sinkron_downtime(db, m, ex, ringkas):
    """Membuka downtime otomatis saat status STOPPED terdeteksi pada jam operasi, dan menutupnya (hanya yang otomatis) saat status bukan STOPPED lagi."""
    from .pengaturan import ambil
    if not ambil(db, "downtime.otomatis") or not pantau._valid(ex):
        return
    ts = pantau._waktu(ex["recorded_at"]).strftime("%Y-%m-%dT%H:%M:%SZ")
    jalan = db.execute("SELECT downtime_id, started_at, source FROM downtime_events WHERE machine_id=? AND ended_at IS NULL", (m["machine_id"],)).fetchone()
    if pantau._nilai(ex) == "STOPPED":
        if not jalan and _jam_operasi(ex["recorded_at"]):
            t = now()
            did = db.execute("INSERT INTO downtime_events(machine_id, started_at, category, reason, source, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                             (m["machine_id"], ts, "lain", "Terdeteksi otomatis dari status mesin STOPPED. Penyebab belum dicatat, mohon lengkapi", "otomatis", t, t)).lastrowid
            db.commit()
            ringkas["dibuka"].append({"downtime_id": did, "machine_code": m["machine_code"], "sejak": ts})
    elif jalan and jalan["source"] == "otomatis" and ts > jalan["started_at"]:
        db.execute("UPDATE downtime_events SET ended_at=?, updated_at=? WHERE downtime_id=?", (ts, now(), jalan["downtime_id"]))
        db.commit()
        ringkas["ditutup"].append({"downtime_id": jalan["downtime_id"], "machine_code": m["machine_code"], "selesai": ts})


def _penerima_alert_baru(db):
    return [r[0] for r in db.execute("SELECT DISTINCT u.user_id FROM users u JOIN permissions p ON p.role_id=u.role_id WHERE p.permission='alert.tugaskan' AND u.account_status='aktif'")]


def buat_alert(db, machine_id, kategori, severity, judul, pemicu, prediction_id=None, alert_type=None):
    """Membuat alert baru. Bila sudah ada alert terbuka (baru/diakui) dengan mesin, kategori, dan tingkat yang sama, alert itu diperbarui saja (tidak dobel).
    Mengembalikan (alert_id, baru). Alert baru mencatat peristiwa 'dibuat' dan mengirim notifikasi ke pengguna yang boleh menugaskan alert."""
    assert kategori in KATEGORI and severity in TINGKAT
    t = now()
    a = db.execute("SELECT alert_id FROM alerts WHERE machine_id=? AND category=? AND severity=? AND alert_status IN ('baru','diakui') ORDER BY alert_id DESC LIMIT 1",
                   (machine_id, kategori, severity)).fetchone()
    if a:
        db.execute("UPDATE alerts SET prediction_id=COALESCE(?, prediction_id), title=?, trigger_detail=?, updated_at=? WHERE alert_id=?",
                   (prediction_id, judul, json.dumps(pemicu, ensure_ascii=False), t, a["alert_id"]))
        db.commit()
        return a["alert_id"], False
    aid = db.execute("INSERT INTO alerts(machine_id, prediction_id, alert_type, severity, alert_status, created_at, updated_at, category, title, trigger_detail) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (machine_id, prediction_id, alert_type or kategori, severity, "baru", t, t, kategori, judul, json.dumps(pemicu, ensure_ascii=False))).lastrowid
    catat_peristiwa(db, aid, None, "dibuat", {"kategori": kategori, "severity": severity, "judul": judul})
    kode = db.execute("SELECT machine_code FROM machines WHERE machine_id=?", (machine_id,)).fetchone()[0]
    kirim_notifikasi(db, _penerima_alert_baru(db), aid, f"[{severity.upper()}] {kode}: {judul}", severity)
    db.commit()
    return aid, True


def _baris(r):
    d = dict(r)
    try:
        d["trigger_detail"] = json.loads(d["trigger_detail"]) if d.get("trigger_detail") else None
    except ValueError:
        d["trigger_detail"] = None
    return d


# ---------------------------------------------------------------- daftar dan detail
@router.get("/api/alerts", tags=["Peringatan"])
def daftar_peringatan(status: Optional[str] = Query(None, pattern="^(baru|diakui|selesai)$"), severity: Optional[str] = Query(None, pattern="^(informasi|rendah|sedang|tinggi|kritis)$"),
                      kategori: Optional[str] = Query(None, pattern="^(prediktif|kondisi_mesin|kualitas|jadwal_maintenance|downtime|ketersediaan_data)$"),
                      machine_id: Optional[int] = None, ditugaskan_ke_saya: bool = False, limit: int = Query(200, ge=1, le=500), offset: int = Query(0, ge=0),
                      db=Depends(get_db), u=Depends(butuh_izin("alert.lihat"))):
    q = "SELECT al.*, m.machine_code, ua.full_name assigned_name FROM alerts al JOIN machines m ON m.machine_id=al.machine_id LEFT JOIN users ua ON ua.user_id=al.assigned_to WHERE 1=1"
    a = []
    for kondisi, nilai in (("al.alert_status=?", status), ("al.severity=?", severity), ("al.category=?", kategori), ("al.machine_id=?", machine_id)):
        if nilai:
            q += " AND " + kondisi; a.append(nilai)
    if ditugaskan_ke_saya:
        q += " AND al.assigned_to=?"; a.append(u["user_id"])
    return [_baris(r) for r in db.execute(q + " ORDER BY al.alert_id DESC LIMIT ? OFFSET ?", (*a, limit, offset))]


@router.get("/api/alerts/categories", tags=["Peringatan"])
def kategori_alert(u=Depends(butuh_izin("alert.lihat"))):
    """Kategori alert dan tingkat keparahan yang dikenal sistem (rancangan, perlu disepakati)."""
    return {"kategori": [{"kode": k, "arti": v} for k, v in KATEGORI.items()], "tingkat_keparahan": list(TINGKAT),
            "catatan": "Matriks severity dan aturan pemicu masih usulan dan perlu persetujuan AHM."}


@router.get("/api/alerts/assignees", tags=["Peringatan"])
def penerima_tugas(db=Depends(get_db), u=Depends(butuh_izin("alert.tugaskan"))):
    """Pengguna aktif yang boleh diberi tugas alert (peran punya izin alert.kerjakan)."""
    return [dict(r) for r in db.execute("SELECT DISTINCT u.user_id, u.username, u.full_name, r.display_name role_tampil FROM users u JOIN roles r ON r.role_id=u.role_id "
                                        "JOIN permissions p ON p.role_id=u.role_id WHERE p.permission='alert.kerjakan' AND u.account_status='aktif' ORDER BY u.full_name")]


@router.get("/api/alerts/history", tags=["Peringatan"])
def riwayat_alert(machine_id: Optional[int] = None, jenis: Optional[str] = Query(None, pattern="^(dibuat|diakui|ditugaskan|diselesaikan)$"),
                  dari: Optional[str] = None, sampai: Optional[str] = None, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                  db=Depends(get_db), u=Depends(butuh_izin("alert.lihat"))):
    """Riwayat seluruh peristiwa alert (dibuat, diakui, ditugaskan, diselesaikan), terbaru di atas."""
    w, a = ["1=1"], []
    for kondisi, nilai in (("m.machine_id=?", machine_id), ("e.event_type=?", jenis), ("e.created_at>=?", dari), ("e.created_at<=?", sampai)):
        if nilai:
            w.append(kondisi); a.append(nilai)
    dasar = "FROM alert_events e JOIN alerts al ON al.alert_id=e.alert_id JOIN machines m ON m.machine_id=al.machine_id WHERE " + " AND ".join(w)
    total = db.execute("SELECT COUNT(*) " + dasar, a).fetchone()[0]
    items = []
    for r in db.execute("SELECT e.event_id, e.alert_id, m.machine_code, al.category, al.severity, e.event_type, e.username, e.detail, e.created_at " + dasar + " ORDER BY e.event_id DESC LIMIT ? OFFSET ?", (*a, limit, offset)):
        d = dict(r); d["detail"] = json.loads(d["detail"]) if d["detail"] else None; items.append(d)
    return {"total": total, "limit": limit, "offset": offset, "items": items}


# ---------------------------------------------------------------- kalender alert (grafik Alert Calendar di Overview)
@router.get("/api/kalender-alert", tags=["Peringatan"])
def kalender_alert(hari: int = Query(365, ge=28, le=730, description="Panjang periode (hari) yang berakhir hari ini"), machine_id: Optional[int] = None,
                   jenis: str = Query("alert", pattern="^(alert|downtime)$", description="alert = alert yang dibuat, downtime = catatan downtime yang dimulai"),
                   db=Depends(get_db), u=Depends(butuh_izin("alert.lihat"))):
    """Jumlah kejadian per hari menurut WIB. Untuk jenis alert hanya kategori prediktif dan kondisi_mesin yang dihitung. Hanya hari yang punya kejadian yang dikirim; hari kosong diisi nol oleh grafik di frontend."""
    akhir = datetime.now(WIB).date()
    awal = akhir - timedelta(days=hari - 1)
    tabel, kolom = ("alerts", "created_at") if jenis == "alert" else ("downtime_events", "started_at")   # nama tetap di kode, bukan dari input pengguna
    hari_wib = f"date({kolom}, '+7 hours')"
    q = f"SELECT {hari_wib}, COUNT(*) FROM {tabel} WHERE {hari_wib} >= ?"
    arg = [awal.isoformat()]
    if jenis == "alert":
        q += " AND category IN ('prediktif', 'kondisi_mesin')"   # hanya alert yang menandai masalah mesin; data terlambat, jadwal, dan downtime tidak dihitung
    if machine_id:
        q += " AND machine_id=?"
        arg.append(machine_id)
    q += f" GROUP BY {hari_wib} ORDER BY 1"
    baris = [{"date": r[0], "count": r[1]} for r in db.execute(q, arg) if r[0] and r[0] <= akhir.isoformat()]
    return {"jenis": jenis, "awal": awal.isoformat(), "akhir": akhir.isoformat(), "total": sum(b["count"] for b in baris), "hari": baris}


@router.get("/api/alerts/{alert_id}", tags=["Peringatan"])
def detail_peringatan(alert_id: int, db=Depends(get_db), u=Depends(butuh_izin("alert.lihat"))):
    """Pemicu, nilai terkait, mesin, penugasan, rekomendasi, dan riwayat satu alert."""
    from . import layanan_prediksi as lp
    r = db.execute("SELECT al.*, m.machine_code, ua.full_name assigned_name FROM alerts al JOIN machines m ON m.machine_id=al.machine_id LEFT JOIN users ua ON ua.user_id=al.assigned_to WHERE al.alert_id=?", (alert_id,)).fetchone()
    if not r:
        raise HTTPException(404, "Peringatan tidak ditemukan")
    d = _baris(r)
    pred = lp.detail(db, d["prediction_id"]) if d["prediction_id"] else None
    d["prediksi"] = pred
    d["rekomendasi"] = pred["rekomendasi"] if pred else [SARAN.get(d["category"], "Tinjau kondisi mesin.")]
    d["label_simulasi"] = lp.LABEL_SIMULASI if (pred and pred["simulasi"]) or not pred else None
    d["riwayat"] = []
    for e in db.execute("SELECT event_id, event_type, username, detail, created_at FROM alert_events WHERE alert_id=? ORDER BY event_id", (alert_id,)):
        x = dict(e); x["detail"] = json.loads(x["detail"]) if x["detail"] else None; d["riwayat"].append(x)
    return d


# ---------------------------------------------------------------- aksi
class Penyelesaian(BaseModel):
    resolution_notes: str = Field(min_length=3)


class Penugasan(BaseModel):
    assigned_to: int
    catatan: Optional[str] = Field(None, max_length=500)


@router.post("/api/alerts/{alert_id}/acknowledge", tags=["Peringatan"])
def akui_peringatan(alert_id: int, db=Depends(get_db), u=Depends(butuh_izin("alert.kerjakan"))):
    t = now()
    cur = db.execute("UPDATE alerts SET alert_status='diakui', acknowledged_by=?, acknowledged_at=?, updated_at=? WHERE alert_id=? AND alert_status='baru'", (u["user_id"], t, t, alert_id))
    if cur.rowcount == 0:
        raise HTTPException(409, "Peringatan tidak ada atau bukan berstatus 'baru'")
    catat_peristiwa(db, alert_id, u, "diakui")
    db.commit()
    catat(db, u, "akui_peringatan", "alert", "alert", alert_id)
    return {"ok": True}


@router.post("/api/alerts/{alert_id}/assign", tags=["Peringatan"])
def tugaskan_peringatan(alert_id: int, b: Penugasan, db=Depends(get_db), u=Depends(butuh_izin("alert.tugaskan"))):
    """Menugaskan alert ke personel. Penerima harus pengguna aktif yang perannya punya izin alert.kerjakan. Alert yang sudah selesai tidak bisa ditugaskan."""
    a = db.execute("SELECT al.alert_id, al.alert_status, al.severity, al.title, m.machine_code FROM alerts al JOIN machines m ON m.machine_id=al.machine_id WHERE al.alert_id=?", (alert_id,)).fetchone()
    if not a:
        raise HTTPException(404, "Peringatan tidak ditemukan")
    if a["alert_status"] == "selesai":
        raise HTTPException(409, "Peringatan sudah selesai, tidak bisa ditugaskan")
    p = db.execute("SELECT u.user_id, u.username, u.full_name FROM users u JOIN permissions pm ON pm.role_id=u.role_id WHERE u.user_id=? AND u.account_status='aktif' AND pm.permission='alert.kerjakan'", (b.assigned_to,)).fetchone()
    if not p:
        raise HTTPException(422, "Penerima tugas harus pengguna aktif yang berperan bisa mengerjakan alert (lihat GET /api/alerts/assignees)")
    t = now()
    db.execute("UPDATE alerts SET assigned_to=?, assigned_by=?, assigned_at=?, updated_at=? WHERE alert_id=?", (p["user_id"], u["user_id"], t, t, alert_id))
    catat_peristiwa(db, alert_id, u, "ditugaskan", {"kepada": p["username"], "catatan": b.catatan})
    kirim_notifikasi(db, [p["user_id"]], alert_id, f"Anda ditugaskan menangani alert [{a['severity'].upper()}] {a['machine_code']}: {a['title'] or 'alert'}", a["severity"])
    db.commit()
    catat(db, u, "tugaskan_peringatan", "alert", "alert", alert_id, {"kepada": p["username"]})
    return {"ok": True, "assigned_to": p["user_id"], "nama": p["full_name"]}


@router.post("/api/alerts/{alert_id}/resolve", tags=["Peringatan"])
def selesaikan_peringatan(alert_id: int, b: Penyelesaian, db=Depends(get_db), u=Depends(butuh_izin("alert.kerjakan"))):
    t = now()
    cur = db.execute("UPDATE alerts SET alert_status='selesai', resolved_at=?, resolution_notes=?, updated_at=? WHERE alert_id=? AND alert_status IN ('baru','diakui')", (t, b.resolution_notes, t, alert_id))
    if cur.rowcount == 0:
        raise HTTPException(409, "Peringatan tidak ada atau sudah selesai")
    catat_peristiwa(db, alert_id, u, "diselesaikan", {"catatan": b.resolution_notes})
    db.commit()
    catat(db, u, "selesaikan_peringatan", "alert", "alert", alert_id)
    return {"ok": True}


# ---------------------------------------------------------------- evaluasi aturan
class Evaluasi(BaseModel):
    machine_id: Optional[int] = Field(None, description="Kosong = semua mesin berstatus aktif")


ATURAN = [
    "ketersediaan_data: data terlambat (lewat batas terlambat_menit) -> rendah; tidak diterima lagi (lewat hilang_menit) -> sedang",
    "downtime: status mesin terakhir STOPPED -> alert sedang; pada jam operasi (Senin sampai Sabtu 07:00 sampai 23:00 WIB) juga membuka catatan downtime otomatis, yang ditutup otomatis saat status bukan STOPPED lagi (pengaturan downtime.otomatis)",
    "kondisi_mesin: pesan error terakhir berisi FATAL -> tinggi; pesan error lain -> sedang",
    "kualitas: hanya bila configuration.quality_rate_min diisi; quality rate di bawah batas -> sedang, lebih dari 10 poin di bawah -> tinggi",
    "jadwal_maintenance: ada pekerjaan dijadwalkan atau dikerjakan yang lewat tenggat -> rendah",
    "Data yang basi (lewat hilang_menit) tidak dipakai untuk aturan downtime, kondisi, dan kualitas, supaya tidak memicu alert dari data lama.",
]


@router.post("/api/alerts/evaluate", tags=["Peringatan"])
def evaluasi_aturan(b: Evaluasi = Evaluasi(), db=Depends(get_db), u=Depends(butuh_izin("monitoring.kerjakan"))):
    """Menjalankan aturan alert (rancangan awal) terhadap data terbaru dan membuat alert bila terpicu. Aman dijalankan berulang: alert terbuka yang sama hanya diperbarui.
    Evaluasi yang sama juga berjalan otomatis di belakang layar (lihat /api/alerts/evaluate/status)."""
    return jalankan_evaluasi(db, b.machine_id, u)


def jalankan_evaluasi(db, machine_id=None, user=None):
    """Menjalankan aturan alert terhadap data terbaru. Dipakai endpoint /api/alerts/evaluate (user = pemanggil) dan penjadwal otomatis (user kosong, tercatat sebagai 'sistem')."""
    if machine_id:
        mesin = db.execute("SELECT * FROM machines WHERE machine_id=?", (machine_id,)).fetchall()
        if not mesin:
            raise HTTPException(404, "Mesin tidak ditemukan")
    else:
        mesin = db.execute("SELECT * FROM machines WHERE machine_status='aktif' ORDER BY machine_code").fetchall()
    sekarang = now()
    dibuat, diperbarui = [], []
    downtime = {"dibuka": [], "ditutup": []}

    def picu(m, kategori, severity, judul, pemicu):
        aid, baru = buat_alert(db, m["machine_id"], kategori, severity, judul, pemicu)
        (dibuat if baru else diperbarui).append({"alert_id": aid, "machine_code": m["machine_code"], "kategori": kategori, "severity": severity})

    for m in mesin:
        konf = pantau.konfigurasi_mesin(m)
        ks = pantau.kesegaran(db, m["machine_id"], konf)
        if ks["status"] == "terlambat":
            picu(m, "ketersediaan_data", "rendah", "Data mesin terlambat", {"umur_menit": ks["umur_menit"], "batas_menit": ks["batas_terlambat_menit"], "waktu_data_terakhir": ks["waktu_data_terakhir"]})
        elif ks["status"] == "tidak_tersedia" and ks["waktu_data_terakhir"]:
            picu(m, "ketersediaan_data", "sedang", "Data mesin tidak diterima lagi", {"umur_menit": ks["umur_menit"], "batas_menit": ks["batas_hilang_menit"], "waktu_data_terakhir": ks["waktu_data_terakhir"]})
        if ks["status"] not in ("segar", "terlambat"):
            # Data tidak masuk lagi: catatan downtime otomatis tetap ditutup bila status terakhir yang diketahui sudah bukan STOPPED
            # (tanpa ini, downtime yang lupa tertutup akan terus berjalan selama data berhenti). Membuka downtime baru tetap hanya dari data segar.
            ex0 = pantau._terbaru(db, m["machine_id"]).get("execution")
            if pantau._valid(ex0) and pantau._nilai(ex0) != "STOPPED":
                _sinkron_downtime(db, m, ex0, downtime)
        if ks["status"] in ("segar", "terlambat"):
            t = pantau._terbaru(db, m["machine_id"])
            ex = t.get("execution")
            _sinkron_downtime(db, m, ex, downtime)
            if pantau._valid(ex) and pantau._nilai(ex) == "STOPPED":
                picu(m, "downtime", "sedang", "Mesin berhenti (STOPPED)", {"sejak_data": ex["recorded_at"]})
            er = t.get("error_text")
            if pantau._valid(er) and str(pantau._nilai(er)).upper() not in ("NORMAL", "NONE"):
                teks = str(pantau._nilai(er))
                picu(m, "kondisi_mesin", "tinggi" if "FATAL" in teks.upper() else "sedang", f"Pesan error mesin: {teks}", {"pesan": teks, "waktu": er["recorded_at"]})
            batas = konf.get("quality_rate_min")
            if batas:
                q = pantau._deret_kualitas(db, m["machine_id"], 1)
                if q and q[0]["quality_rate"] is not None and q[0]["quality_rate"] < batas:
                    picu(m, "kualitas", "tinggi" if q[0]["quality_rate"] < batas - 10 else "sedang", "Quality rate di bawah batas", {"quality_rate": q[0]["quality_rate"], "batas": batas, "waktu": q[0]["waktu"]})
        lewat = [r[0] for r in db.execute("SELECT maintenance_id FROM maintenance_records WHERE machine_id=? AND maintenance_status IN ('dijadwalkan','dikerjakan') AND scheduled_at<? ORDER BY scheduled_at",
                                          (m["machine_id"], sekarang))]
        if lewat:
            picu(m, "jadwal_maintenance", "rendah", f"{len(lewat)} pekerjaan maintenance melewati tenggat", {"maintenance_id": lewat})
    catat(db, user, "evaluasi_alert", "alert", "machine", machine_id, {"dibuat": len(dibuat), "diperbarui": len(diperbarui), "downtime_dibuka": len(downtime["dibuka"]), "downtime_ditutup": len(downtime["ditutup"])}, username=None if user else "sistem")
    return {"mesin_dievaluasi": len(mesin), "dibuat": dibuat, "diperbarui": diperbarui, "downtime_otomatis": downtime, "aturan": ATURAN, "catatan": "Aturan dan ambang adalah usulan, perlu disepakati dengan AHM."}


# ---------------------------------------------------------------- evaluasi otomatis (utas di belakang layar)
_eval = {"hidup": False, "terakhir": None, "ringkasan": None, "galat": None}


def siklus_evaluasi(sekarang=None):
    """Satu putaran penjadwal: bila pengaturan mengizinkan dan interval sudah lewat, evaluasi semua mesin aktif. Mengembalikan True bila dijalankan."""
    from .db import connect
    from .pengaturan import ambil
    t = sekarang if sekarang is not None else time.time()
    db = connect()
    try:
        if not ambil(db, "alert.evaluasi_otomatis"):
            return False
        menit = ambil(db, "alert.interval_evaluasi_menit")
        if _eval["terakhir"] is not None and t - _eval["terakhir"] < menit * 60:
            return False
        _eval["terakhir"] = t
        try:
            h = jalankan_evaluasi(db)
            _eval["ringkasan"] = {"mesin_dievaluasi": h["mesin_dievaluasi"], "dibuat": len(h["dibuat"]), "diperbarui": len(h["diperbarui"]),
                                  "waktu": datetime.fromtimestamp(t, timezone.utc).isoformat()}
            _eval["galat"] = None
        except Exception as e:      # satu putaran gagal tidak boleh mematikan penjadwal
            _eval["galat"] = f"{type(e).__name__}: {e}"
            print("[alert] evaluasi otomatis galat:", _eval["galat"])
        return True
    finally:
        db.close()


def _loop_evaluasi():
    _eval["terakhir"] = time.time()          # evaluasi pertama setelah satu interval penuh, bukan saat server baru menyala
    while _eval["hidup"]:
        for _ in range(10):
            if not _eval["hidup"]:
                return
            time.sleep(1)
        siklus_evaluasi()


def mulai_evaluasi_otomatis():
    """Dipanggil sekali saat server menyala (satu proses saja). Dimatikan penuh dengan ALERT_OTOMATIS=0; jadwal dan interval diatur di pengaturan sistem."""
    if _eval["hidup"]:
        return
    _eval["hidup"] = True
    threading.Thread(target=_loop_evaluasi, daemon=True, name="evaluasi-alert").start()


def henti_evaluasi_otomatis():
    _eval["hidup"] = False


@router.get("/api/alerts/evaluate/status", tags=["Peringatan"])
def status_evaluasi(db=Depends(get_db), u=Depends(butuh_izin("alert.lihat"))):
    """Apakah evaluasi otomatis menyala, setiap berapa menit, kapan terakhir berjalan, dan hasil ringkasnya."""
    from .pengaturan import ambil
    return {"utas_hidup": _eval["hidup"], "aktif": bool(ambil(db, "alert.evaluasi_otomatis")), "interval_menit": ambil(db, "alert.interval_evaluasi_menit"),
            "terakhir": _eval["ringkasan"], "galat": _eval["galat"]}


# ---------------------------------------------------------------- notifikasi
@router.get("/api/notifications", tags=["Notifikasi"])
def daftar_notifikasi(belum_dibaca: bool = False, limit: int = Query(50, ge=1, le=200), db=Depends(get_db), u=Depends(user_saat_ini)):
    """Notifikasi milik pengguna yang sedang login (di dalam dashboard)."""
    w = " AND read_at IS NULL" if belum_dibaca else ""
    items = [dict(r) for r in db.execute(f"SELECT notif_id, alert_id, message, created_at, read_at FROM notifications WHERE user_id=?{w} ORDER BY notif_id DESC LIMIT ?", (u["user_id"], limit))]
    n = db.execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND read_at IS NULL", (u["user_id"],)).fetchone()[0]
    return {"belum_dibaca": n, "items": items}


@router.post("/api/notifications/read-all", tags=["Notifikasi"])
def baca_semua(db=Depends(get_db), u=Depends(user_saat_ini)):
    cur = db.execute("UPDATE notifications SET read_at=? WHERE user_id=? AND read_at IS NULL", (now(), u["user_id"]))
    db.commit()
    return {"ditandai": cur.rowcount}


@router.post("/api/notifications/{notif_id}/read", tags=["Notifikasi"])
def baca_notifikasi(notif_id: int, db=Depends(get_db), u=Depends(user_saat_ini)):
    cur = db.execute("UPDATE notifications SET read_at=COALESCE(read_at, ?) WHERE notif_id=? AND user_id=?", (now(), notif_id, u["user_id"]))
    if cur.rowcount == 0:
        raise HTTPException(404, "Notifikasi tidak ditemukan")
    db.commit()
    return {"ok": True}