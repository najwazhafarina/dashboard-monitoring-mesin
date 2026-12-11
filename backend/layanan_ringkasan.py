"""Ringkasan harian, penghapusan data mentah lama, dan prediksi harian otomatis.

Tujuan: data dari mesin masuk terus (sampai tiap detik), tetapi database tidak boleh menumpuk. Maka:
  1. Tiap hari (WIB) diringkas ke tabel kpi_harian: jumlah interval status mesin, jumlah STOPPED, total karakteristik dan yang baik.
     Ringkasan ini kecil (satu baris per mesin per hari) dan disimpan seterusnya, jadi grafik tren Availability dan Quality Rate tetap bisa digambar.
  2. Data mentah di machine_signals yang lebih tua dari data.retensi_mentah_hari DIHAPUS, tetapi hanya hari yang sudah punya ringkasan.
     Data mentah di live_stream.db (live_observations) yang lebih tua dari data.retensi_stream_hari juga dihapus; baris terbaru tiap aliran selalu disisakan
     supaya stream_client tahu harus lanjut dari urutan berapa.
  3. Sekali sehari (setelah jam prediksi.jam_harian_wib) tiap mesin diprediksi dari data live (layanan_prediksi.jalankan, sumber live).
     Dicoba sekali per mesin per hari; bila datanya belum cukup, alasannya muncul di status.
Dashboard tetap membaca data mentah hari ini langsung (layanan_kpi), dan memakai ringkasan hanya untuk hari yang data mentahnya sudah tidak ada.

Catatan: fitur prediksi (layanan_integrasi.fitur_live) membaca machine_signals sejak batas riwayat dan memakai baseline 7 hari pertama setelah kalibrasi.
Karena itu retensi bawaan 90 hari cukup longgar. Jangan dipendekkan di bawah selang kalibrasi mesin.
Jalankan server dengan satu proses saja (satu utas pekerja). Dimatikan dengan RINGKASAN_OTOMATIS=0, atau lewat pengaturan data.ringkas_otomatis.
"""
import os
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends

from . import layanan_integrasi as li
from .db import connect, get_db
from .security import butuh_izin

router = APIRouter()
WIB = timedelta(hours=7)
INTERVAL_DETIK = float(os.environ.get("RINGKASAN_INTERVAL", "3600") or 3600)
KUNCI_SINYAL = ("execution", "characteristics_all", "characteristics_good")
POTONG = 20000                      # baris per sekali hapus, supaya database tidak terkunci lama
MAKS_PUTARAN_HAPUS = 100

SKEMA = """
CREATE TABLE IF NOT EXISTS kpi_harian (
    machine_id INTEGER NOT NULL REFERENCES machines(machine_id), hari TEXT NOT NULL,
    n_status INTEGER NOT NULL DEFAULT 0, n_stopped INTEGER NOT NULL DEFAULT 0,
    qr_total REAL NOT NULL DEFAULT 0, qr_baik REAL NOT NULL DEFAULT 0, diperbarui TEXT NOT NULL,
    PRIMARY KEY (machine_id, hari));
"""

_kunci = threading.Lock()
_status = {"hidup": False, "putaran_terakhir": None, "ringkas": None, "hapus": None, "prediksi": {}, "galat": None}
_coba_prediksi = {}                 # kode mesin -> tanggal WIB (teks) percobaan prediksi terakhir


def _iso(d):
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dt(s):
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _batas_hari(hari):
    """Hari WIB (date) -> (awal UTC, akhir UTC) sebagai objek datetime."""
    awal = datetime(hari.year, hari.month, hari.day, tzinfo=timezone.utc) - WIB
    return awal, awal + timedelta(days=1)


def siapkan_tabel(db):
    db.executescript(SKEMA)
    db.commit()


# ------------------------------------------------------------------ ringkasan
def baca_harian(db, ids, dari, sampai):
    """Ringkasan harian untuk mesin `ids` pada hari WIB dari..sampai (date, inklusif).
    -> [(machine_id, hari(date), n_status, n_stopped, qr_total, qr_baik)]"""
    if not ids:
        return []
    siapkan_tabel(db)
    q = ",".join("?" * len(ids))
    rows = db.execute(f"SELECT machine_id, hari, n_status, n_stopped, qr_total, qr_baik FROM kpi_harian WHERE machine_id IN ({q}) AND hari>=? AND hari<=?",
                      (*ids, dari.isoformat(), sampai.isoformat())).fetchall()
    return [(r[0], date.fromisoformat(r[1]), r[2], r[3], r[4], r[5]) for r in rows]


def ringkas_hari(db, machine_id, hari):
    """Hitung dan simpan ringkasan satu mesin untuk satu hari WIB dari data mentah. -> True bila ada data mentah hari itu, False bila tidak (tabel tidak diubah)."""
    from .layanan_kpi import _kenaikan          # impor di sini: layanan_kpi juga mengimpor modul ini
    awal, akhir = _batas_hari(hari)
    a, b = _iso(awal), _iso(akhir)
    ada = db.execute("SELECT 1 FROM machine_signals WHERE machine_id=? AND recorded_at>=? AND recorded_at<? LIMIT 1", (machine_id, a, b)).fetchone()
    if not ada:
        return False
    n, stop = db.execute("SELECT COUNT(*), COALESCE(SUM(value_text='STOPPED'),0) FROM machine_signals WHERE machine_id=? AND signal_name='execution' "
                         "AND value_text IN ('ACTIVE','READY','STOPPED') AND recorded_at>=? AND recorded_at<?", (machine_id, a, b)).fetchone()
    deret = _kenaikan(db, machine_id, awal, akhir)
    tot, baik = sum(x[1] for x in deret), sum(x[2] for x in deret)
    db.execute("INSERT OR REPLACE INTO kpi_harian(machine_id, hari, n_status, n_stopped, qr_total, qr_baik, diperbarui) VALUES (?,?,?,?,?,?,?)",
               (machine_id, hari.isoformat(), n, stop, tot, baik, _iso(datetime.now(timezone.utc))))
    return True


def ringkas_semua(db, ulang_hari=2):
    """Isi ringkasan untuk semua mesin. Hari yang sudah diringkas dilewati, kecuali `ulang_hari` hari terakhir (hari berjalan masih bertambah)."""
    siapkan_tabel(db)
    jumlah = 0
    for m in db.execute("SELECT machine_id FROM machines").fetchall():
        mid = m[0]
        pertama = db.execute("SELECT recorded_at FROM machine_signals WHERE machine_id=? ORDER BY recorded_at LIMIT 1", (mid,)).fetchone()
        wajar = _iso(datetime.now(timezone.utc) + timedelta(days=1))      # data masa depan (simulasi 600x) tidak ikut diringkas
        terakhir = db.execute("SELECT recorded_at FROM machine_signals WHERE machine_id=? AND recorded_at <= ? ORDER BY recorded_at DESC LIMIT 1", (mid, wajar)).fetchone()
        if not pertama or not terakhir:
            continue
        h0, h1 = (_dt(pertama[0]) + WIB).date(), (_dt(terakhir[0]) + WIB).date()
        sudah = db.execute("SELECT MAX(hari) FROM kpi_harian WHERE machine_id=? AND hari<=?", (mid, h1.isoformat())).fetchone()[0]
        if sudah:
            h0 = max(h0, date.fromisoformat(sudah) - timedelta(days=ulang_hari - 1))
        h = h0
        while h <= h1:
            if ringkas_hari(db, mid, h):
                jumlah += 1
            h += timedelta(days=1)
        db.commit()
    return jumlah


# ------------------------------------------------------------------ penghapusan data lama
def bersihkan_mentah(db, hari, sekarang=None):
    """Hapus machine_signals yang lebih tua dari `hari` hari, hanya untuk hari yang sudah punya ringkasan. -> jumlah baris terhapus."""
    siapkan_tabel(db)
    batas = _iso((sekarang or datetime.now(timezone.utc)) - timedelta(days=hari))
    total = 0
    for _ in range(MAKS_PUTARAN_HAPUS):
        n = db.execute("DELETE FROM machine_signals WHERE rowid IN (SELECT s.rowid FROM machine_signals s WHERE s.recorded_at < ? AND EXISTS "
                       "(SELECT 1 FROM kpi_harian k WHERE k.machine_id=s.machine_id AND k.hari=date(s.recorded_at,'+7 hours')) LIMIT ?)", (batas, POTONG)).rowcount
        db.commit()
        total += n
        if n < POTONG:
            break
    return total


def bersihkan_stream(hari, live_db=None, sekarang=None):
    """Hapus live_observations lama di live_stream.db. Baris dengan nomor urut tertinggi tiap (device, instance) selalu disisakan. -> jumlah baris terhapus."""
    path = live_db or li.LIVE_DB
    if not os.path.exists(path):
        return 0
    batas = _iso((sekarang or datetime.now(timezone.utc)) - timedelta(days=hari))
    con = sqlite3.connect(path, timeout=30)
    try:
        con.execute("PRAGMA busy_timeout=30000")
        n = con.execute("DELETE FROM live_observations WHERE received_at < ? AND sequence < "
                        "(SELECT MAX(o.sequence) FROM live_observations o WHERE o.device=live_observations.device AND o.instance_id=live_observations.instance_id)", (batas,)).rowcount
        con.commit()
        return n
    except sqlite3.OperationalError:       # tabel belum ada (stream_client belum pernah jalan)
        return 0
    finally:
        con.close()


# ------------------------------------------------------------------ prediksi harian
def prediksi_harian(db, sekarang=None):
    """Prediksi dari data live, sekali per mesin per hari WIB, setelah jam yang diatur. -> {kode mesin: hasil}"""
    from .pengaturan import ambil
    from . import layanan_prediksi as lp
    if not ambil(db, "prediksi.harian_otomatis"):
        return {}
    wib = (sekarang or datetime.now(timezone.utc)) + WIB
    if wib.hour < ambil(db, "prediksi.jam_harian_wib"):
        return {}
    hari = wib.date().isoformat()
    hasil = {}
    for m in db.execute("SELECT machine_id, machine_code FROM machines ORDER BY machine_code").fetchall():
        kode = m["machine_code"]
        if _coba_prediksi.get(kode) == hari:
            continue
        _coba_prediksi[kode] = hari
        waktu = _iso(datetime.now(timezone.utc))
        if db.execute("SELECT 1 FROM prediction_results WHERE machine_id=? AND input_source='live' AND date(predicted_at,'+7 hours')=? LIMIT 1", (m["machine_id"], hari)).fetchone():
            hasil[kode] = {"waktu": waktu, "ok": True, "catatan": "sudah ada prediksi hari ini"}
            continue
        try:
            pid, aid = lp.jalankan(db, m, sumber="live")
            hasil[kode] = {"waktu": waktu, "ok": True, "prediction_id": pid, "alert_id": aid}
        except LookupError as e:             # data live belum cukup (mesin baru menyala, sensor belum kirim, jendela 4 jam belum lengkap)
            hasil[kode] = {"waktu": waktu, "ok": False, "menunggu": True, "galat": str(e)[:300]}
        except Exception as e:
            hasil[kode] = {"waktu": waktu, "ok": False, "galat": repr(e)[:300]}
    return hasil


# ------------------------------------------------------------------ pekerja
def satu_putaran(db, sekarang=None, dengan_prediksi=True):
    from .pengaturan import ambil
    n_ringkas = ringkas_semua(db)
    n_hapus = bersihkan_mentah(db, ambil(db, "data.retensi_mentah_hari"), sekarang)
    n_stream = bersihkan_stream(ambil(db, "data.retensi_stream_hari"), sekarang=sekarang)
    pred = prediksi_harian(db, sekarang) if dengan_prediksi else {}
    with _kunci:
        _status["putaran_terakhir"] = _iso(datetime.now(timezone.utc))
        _status["ringkas"] = {"hari_diringkas": n_ringkas}
        _status["hapus"] = {"machine_signals": n_hapus, "live_observations": n_stream}
        _status["prediksi"].update(pred)
        _status["galat"] = None
    return {"hari_diringkas": n_ringkas, "dihapus_machine_signals": n_hapus, "dihapus_live_observations": n_stream, "prediksi": pred}


def _loop():
    from .pengaturan import ambil
    db = connect()
    try:
        while _status["hidup"]:
            try:
                if ambil(db, "data.ringkas_otomatis"):
                    satu_putaran(db)
            except Exception as e:           # satu galat tidak boleh mematikan pekerja
                with _kunci:
                    _status["galat"] = repr(e)[:300]
                print("[ringkasan] galat putaran:", repr(e))
            akhir = time.time() + INTERVAL_DETIK
            while _status["hidup"] and time.time() < akhir:
                time.sleep(min(0.5, max(0.0, akhir - time.time())))
    finally:
        db.close()


def mulai_ringkasan():
    """Dipanggil sekali saat server menyala (satu proses saja)."""
    if _status["hidup"]:
        return
    _status["hidup"] = True
    threading.Thread(target=_loop, daemon=True, name="ringkasan-harian").start()


def henti_ringkasan():
    _status["hidup"] = False


# ------------------------------------------------------------------ endpoint
@router.get("/api/system/ringkasan/status", tags=["Sistem"])
def status_ringkasan(db=Depends(get_db), u=Depends(butuh_izin("admin.lihat"))):
    """Status pekerja ringkasan harian: kapan putaran terakhir, berapa hari diringkas, berapa baris lama dihapus, dan hasil prediksi harian per mesin."""
    from .pengaturan import ambil
    siapkan_tabel(db)
    with _kunci:
        s = {k: (dict(v) if isinstance(v, dict) else v) for k, v in _status.items()}
    s["pengaturan"] = {k: ambil(db, k) for k in ("data.ringkas_otomatis", "data.retensi_mentah_hari", "data.retensi_stream_hari", "prediksi.harian_otomatis", "prediksi.jam_harian_wib")}
    s["interval_detik"] = INTERVAL_DETIK
    s["jumlah_baris_ringkasan"] = db.execute("SELECT COUNT(*) FROM kpi_harian").fetchone()[0]
    return s


@router.post("/api/system/ringkasan/jalankan", tags=["Sistem"])
def jalankan_ringkasan(dengan_prediksi: bool = False, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    """Menjalankan satu putaran sekarang juga: ringkas hari, hapus data lama, dan (bila dengan_prediksi=true) prediksi harian. Tanpa menunggu jadwal."""
    return satu_putaran(db, dengan_prediksi=dengan_prediksi)