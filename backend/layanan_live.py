"""Data live untuk SKOR KESEHATAN mesin: backend menerima titik sensor dari gateway, menyimpannya, lalu menghitung skor dari data yang tersimpan.

Backend TIDAK membangkitkan angka. Asal data (mesin sungguhan lewat gateway sensor, atau simulator di sensor_simulator.py) tidak dibedakan di sini,
jadi mengganti simulator dengan gateway asli hanya soal siapa yang memanggil POST /api/machines/{id}/live-signals.

Alur:
  gateway sensor --POST /live-signals--> live_stream.db (tabel live_sensor, ada retensi) --GET /live--> skor, tren, peristiwa

Mengapa dipisah dari backend.db: telemetri live masuk sering (sampai satu titik per detik per mesin) dan hanya perlu disimpan sementara.
live_stream.db juga file yang dipakai stream_client.py (data agent MTConnect), jadi semua data live ada di satu tempat dan tidak tercampur dengan data
latih (dataset.db) maupun data induk (backend.db). Jalur POST /api/machines/{id}/signals tetap dipakai untuk impor sinyal historis yang idempoten.

Skor kondisi BUKAN keluaran model prediksi. Rumusnya: 100 - 12 x rata-rata (penyimpangan sinyal kesehatan di atas rata-rata normal, dalam satuan simpangan baku),
dihaluskan dengan rata-rata bergerak (alfa 0,15). Status: sehat bila >= 85, waspada bila >= 65, kritis di bawahnya (sama dengan tiga status di bagian lain sistem).
Rata-rata dan simpangan baku normal diambil dari signal_catalog di dataset.db bila terbaca, selain itu dari nilai bawaan di bawah.

Impor otomatis data agent: bila LIVE_IMPOR_INTERVAL > 0, satu utas memanggil layanan_integrasi.impor_stream tiap sekian detik untuk tiap mesin, sehingga
data agent (status mesin, pengukuran) masuk ke machine_signals tanpa perlu memanggil POST /import-stream. Galat satu mesin tidak menghentikan yang lain.

Pengaturan lewat variabel lingkungan:
  LIVE_STREAM_DB=...        lokasi file (bawaan: sama dengan LIVE_DB milik layanan_integrasi dan stream_client.py, yaitu live_stream.db di folder proyek)
  LIVE_IMPOR_INTERVAL=0     detik antar impor otomatis dari live_stream.db ke machine_signals (0 = mati; jalankan_live.py --backend mengisinya 5)
  LIVE_RETENSI_JAM=24       titik yang lebih tua dari ini dihapus otomatis
  LIVE_USANG_DETIK=15       titik terakhir lebih tua dari ini = data terlambat
Jalankan server dengan satu proses saja (tanpa banyak worker): pembersih retensi berjalan sebagai satu utas.
"""
import json
import math
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Union

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from . import layanan_integrasi as li
from .db import DATASET_DB, ROOT, connect, get_db
from .security import butuh_izin

router = APIRouter()

ALFA = 0.15
BATAS_SEHAT, BATAS_WASPADA = 85.0, 65.0
JENDELA_HITUNG = 3600        # titik terakhir yang dipakai menghitung skor dan peristiwa
HARI_TREN_MS = 24 * 3600 * 1000
MAKS_TITIK_KIRIM = 2000
NAMA_SINYAL = re.compile(r"^[A-Za-z0-9_]{1,64}$")


def _retensi_jam():
    return max(1.0, float(os.environ.get("LIVE_RETENSI_JAM", "24")))


def _usang_detik():
    return max(1.0, float(os.environ.get("LIVE_USANG_DETIK", "15")))


def _path_db():
    # satu file untuk semua data live: sama dengan yang dibaca impor_stream dan ditulis stream_client.py, kecuali LIVE_STREAM_DB diisi sengaja
    return os.environ.get("LIVE_STREAM_DB") or li.LIVE_DB


# nama: (rata-rata normal, simpangan baku, satuan). Dipakai bila signal_catalog tidak terbaca.
BAWAAN_KESEHATAN = {
    "cmm": {"vibration_rms": (0.30, 0.045, "satuan relatif"), "pos_jitter_um": (0.90, 0.15, "um"), "probe_qual_error_um": (0.40, 0.04, "um")},
    "contour": {"vibration_rms": (0.30, 0.045, "satuan relatif"), "pos_jitter_x_um": (0.90, 0.15, "um"), "pos_jitter_z_um": (0.90, 0.15, "um"),
                "radius_err_um": (0.80, 0.10, "um"), "angle_err_arcmin": (0.50, 0.08, "menit busur"), "hole_spacing_err_um": (1.50, 0.20, "um")},
}
BAWAAN_LAIN = {"air_pressure_mpa": (0.40, 0.004, "MPa"), "room_temp_c": (23.0, 0.4, "C"), "room_humidity_pct": (49.0, 3.0, "persen")}


def _jenis(machine_type):
    return "contour" if "contour" in (machine_type or "").lower() else "cmm"


def _katalog(machine_type):
    """{nama_sinyal: (rata_normal, sd_normal, satuan)} dari signal_catalog; kosong bila dataset.db tidak ada atau tidak punya tabelnya."""
    try:
        con = sqlite3.connect(f"file:{DATASET_DB}?mode=ro", uri=True, timeout=2)
        try:
            rows = con.execute("SELECT signal_name, normal_mean, normal_sd, unit FROM signal_catalog WHERE machine_type=?", (machine_type,)).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return {}
    return {n: (m, s, u) for n, m, s, u in rows if m is not None and s not in (None, 0)}


_cache_dasar = {}


def dasar(machine_type):
    """Mengembalikan (sinyal_kesehatan, semua_dasar). Masing-masing {nama: (rata, sd, satuan)}. Katalog menimpa nilai bawaan, daftar sinyal kesehatan tetap dari kode."""
    k = machine_type or ""
    if k not in _cache_dasar:
        kes = dict(BAWAAN_KESEHATAN[_jenis(k)])
        lain = dict(BAWAAN_LAIN)
        for n, (m, s, u) in _katalog(k).items():
            if n in kes:
                kes[n] = (m, s, u or kes[n][2])
            elif n in lain:
                lain[n] = (m, s, u or lain[n][2])
        _cache_dasar[k] = (kes, {**lain, **kes})
    return _cache_dasar[k]


def _status(skor):
    return "sehat" if skor >= BATAS_SEHAT else "waspada" if skor >= BATAS_WASPADA else "kritis"


def _iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ penyimpanan
def _buka():
    con = sqlite3.connect(_path_db(), timeout=10)
    con.execute("PRAGMA busy_timeout=10000")
    return con


def siapkan_tabel():
    con = _buka()
    try:
        con.execute("PRAGMA journal_mode=WAL")   # pengirim menulis sementara API membaca (dan stream_client.py menulis ke file yang sama)
        con.execute("CREATE TABLE IF NOT EXISTS live_sensor (machine_code TEXT NOT NULL, ts_ms INTEGER NOT NULL, vals TEXT NOT NULL, PRIMARY KEY (machine_code, ts_ms)) WITHOUT ROWID")
        con.commit()
    finally:
        con.close()


_siap = set()


def _pastikan_tabel():
    """siapkan_tabel sekali per file (dan lagi bila file hilang), supaya tiap permintaan /live tidak menjalankan CREATE TABLE dan PRAGMA ulang."""
    p = _path_db()
    if p in _siap and os.path.exists(p):
        return
    siapkan_tabel()
    _siap.add(p)


def bersihkan(sekarang_ms=None):
    """Hapus titik yang lewat masa retensi. Mengembalikan jumlah baris terhapus."""
    batas = (sekarang_ms if sekarang_ms is not None else int(time.time() * 1000)) - int(_retensi_jam() * 3600 * 1000)
    con = _buka()
    try:
        n = con.execute("DELETE FROM live_sensor WHERE ts_ms < ?", (batas,)).rowcount
        con.commit()
        return n
    finally:
        con.close()


_jalan = {"hidup": False}


def _loop_retensi():
    while _jalan["hidup"]:
        try:
            bersihkan()
        except Exception as e:  # pembersih tidak boleh mati karena satu galat
            print("[live] retensi galat:", repr(e))
        for _ in range(300):           # tidur 5 menit, tapi cepat berhenti saat server dimatikan
            if not _jalan["hidup"]:
                return
            time.sleep(1)


_kunci_impor = threading.Lock()
_impor = {"interval": 0.0, "mesin": {}}     # keadaan terakhir impor otomatis per mesin (ditampilkan di /live)


def _catat_impor(kode, **isi):
    with _kunci_impor:
        _impor["mesin"][kode] = {"waktu": datetime.now(timezone.utc).isoformat(), **isi}


def info_impor(kode):
    with _kunci_impor:
        return {"interval_detik": _impor["interval"], "terakhir": dict(_impor["mesin"].get(kode) or {}) or None}


def impor_sekali(db):
    """Satu putaran: impor data agent semua mesin ke machine_signals. Galat satu mesin dicatat dan tidak menghentikan mesin lain."""
    for m in db.execute("SELECT machine_id, machine_code FROM machines ORDER BY machine_code").fetchall():
        try:
            h = li.impor_stream(db, m)
            _catat_impor(m["machine_code"], ok=True, baru=h.get("baru"), sinyal=h.get("sinyal"), catatan=h.get("catatan"))
        except LookupError as e:        # live_stream.db belum ada atau mesin belum punya pengamatan: biasa saat agent belum menyala
            _catat_impor(m["machine_code"], ok=False, galat=str(e))
        except sqlite3.OperationalError as e:
            if "live_observations" in str(e):    # backend menyala lebih dulu: file sudah ada tetapi stream_client belum membuat tabelnya
                _catat_impor(m["machine_code"], ok=False, galat="Belum ada data dari agent: stream_client belum menyala (tabel live_observations belum dibuat).")
            else:
                _catat_impor(m["machine_code"], ok=False, galat=repr(e)[:300])
        except Exception as e:          # satu galat tidak boleh mematikan pemicu
            _catat_impor(m["machine_code"], ok=False, galat=repr(e)[:300])


def _loop_impor(interval):
    db = connect()
    try:
        while _jalan["hidup"]:
            try:
                impor_sekali(db)
            except Exception as e:
                print("[live] galat putaran impor:", repr(e))
            t_akhir = time.time() + interval
            while _jalan["hidup"] and time.time() < t_akhir:       # tidur dalam langkah kecil supaya cepat berhenti
                time.sleep(min(0.25, max(0.0, t_akhir - time.time())))
    finally:
        db.close()


def mulai_live():
    """Dipanggil sekali saat server menyala: menyiapkan tabel, menjalankan pembersih retensi, dan (bila LIVE_IMPOR_INTERVAL > 0) impor otomatis data agent."""
    if _jalan["hidup"]:
        return
    siapkan_tabel()
    _siap.add(_path_db())
    _jalan["hidup"] = True
    threading.Thread(target=_loop_retensi, daemon=True, name="live-retensi").start()
    try:
        interval = float(os.environ.get("LIVE_IMPOR_INTERVAL", "0") or 0)
    except ValueError:
        interval = 0.0
    _impor["interval"] = interval
    if interval > 0:
        threading.Thread(target=_loop_impor, args=(max(0.5, interval),), daemon=True, name="live-impor").start()


def henti_live():
    _jalan["hidup"] = False


# ------------------------------------------------------------------ perhitungan skor (murni, tanpa database)
def hitung(titik, kesehatan):
    """titik: [(ms, {sinyal: nilai})] urut waktu naik. kesehatan: {sinyal: (rata, sd, satuan)}.
    Mengembalikan (daftar (ms, skor, mentah, status), daftar peristiwa (ms, jenis, tingkat, detail))."""
    ema, status = None, "sehat"
    berturut, dingin, hasil, per = {}, {}, [], []
    urut = {"sehat": 0, "waspada": 1, "kritis": 2}
    for i, (ms, v) in enumerate(titik):
        z = {n: (v[n] - mu) / sd for n, (mu, sd, _u) in kesehatan.items() if n in v and sd}
        if not z:
            continue                                   # titik tanpa satu pun sinyal kesehatan tidak ikut dihitung
        mentah = max(0.0, min(100.0, 100 - 12 * sum(max(0.0, x) for x in z.values()) / len(z)))
        ema = mentah if ema is None else ema + ALFA * (mentah - ema)
        # histeresis: naik kembali butuh selisih 3 poin supaya status tidak bolak-balik di dekat batas
        st = _status(ema)
        if urut[st] < urut[status] and _status(ema - 3) != st:
            st = status
        if st != status:
            per.append((ms, "status_berubah", "kritis" if st == "kritis" else "waspada" if st == "waspada" else "info",
                        {"dari": status, "ke": st, "skor": round(ema, 1), "kondisi_saat_itu": _snapshot(v)}))
            status = st
        for n, x in z.items():
            berturut[n] = berturut.get(n, 0) + 1 if x > 3.0 else 0
            if berturut[n] >= 4 and i - dingin.get(n, -10**9) >= 120:
                per.append((ms, "sinyal_tinggi", "waspada", {"sinyal": n, "nilai": round(v[n], 4), "z": round(x, 1), "kondisi_saat_itu": _snapshot(v)}))
                dingin[n] = i
        hasil.append((ms, ema, mentah, status))
    return hasil, per


def _snapshot(v):
    return {n: round(x, 3) for n, x in v.items() if n in ("room_temp_c", "room_humidity_pct", "vibration_rms")}


# ------------------------------------------------------------------ endpoint
class TitikLive(BaseModel):
    t: Union[int, str] = Field(description="Waktu titik: epoch milidetik, atau teks ISO (UTC bila tanpa zona)")
    values: dict[str, float] = Field(min_length=1, max_length=64, description="Nilai tiap sinyal pada titik ini, mis. {\"vibration_rms\": 0.31}")


class BatchLive(BaseModel):
    points: list[TitikLive] = Field(min_length=1, max_length=MAKS_TITIK_KIRIM)


def _ke_ms(t):
    if isinstance(t, int):
        return t
    try:
        d = datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, f"Waktu tidak terbaca: {t!r}. Pakai epoch milidetik atau teks ISO.")
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return int(d.timestamp() * 1000)


def _mesin_atau_404(db, machine_id):
    m = db.execute("SELECT machine_id, machine_code, machine_name, machine_type FROM machines WHERE machine_id=?", (machine_id,)).fetchone()
    if not m:
        raise HTTPException(404, "Mesin tidak ditemukan")
    return m


@router.post("/api/machines/{machine_id}/live-signals", status_code=201, tags=["Integrasi data"])
def kirim_live(machine_id: int, b: BatchLive, db=Depends(get_db), u=Depends(butuh_izin("monitoring.tambah"))):
    """Penerima telemetri live dari gateway sensor. Idempoten per (mesin, waktu). Tidak dicatat satu per satu di audit log karena frekuensinya tinggi."""
    m = _mesin_atau_404(db, machine_id)
    batas_depan = int(time.time() * 1000) + 3600 * 1000
    baris = []
    for p in b.points:
        ms = _ke_ms(p.t)
        if ms > batas_depan:
            raise HTTPException(422, "Waktu titik lebih dari 1 jam di depan jam server")
        for nama, nilai in p.values.items():
            if not NAMA_SINYAL.match(nama):
                raise HTTPException(422, f"Nama sinyal tidak valid: {nama!r}")
            if not math.isfinite(nilai):
                raise HTTPException(422, f"Nilai sinyal {nama} harus bilangan biasa (bukan NaN atau tak hingga)")
        baris.append((m["machine_code"], ms, json.dumps(p.values, separators=(",", ":"))))
    _pastikan_tabel()
    con = _buka()
    try:
        con.executemany("INSERT OR REPLACE INTO live_sensor(machine_code, ts_ms, vals) VALUES (?,?,?)", baris)
        con.commit()
    finally:
        con.close()
    return {"disimpan": len(baris)}


def _status_mesin(db, machine_id):
    """Status jalan terakhir mesin (ACTIVE, READY, STOPPED) dari sinyal execution, sumber yang sama dengan downtime otomatis. None bila belum ada."""
    from . import layanan_pantau as pantau
    ex = pantau._terbaru(db, machine_id).get("execution")
    return str(pantau._nilai(ex)) if pantau._valid(ex) else None


@router.get("/api/machines/{machine_id}/live", tags=["Pemantauan"])
def data_live(machine_id: int,
              detik: int = Query(300, ge=10, le=JENDELA_HITUNG, description="Berapa detik terakhir yang diminta"),
              sejak: int = Query(None, description="Epoch milidetik. Bila diisi, hanya titik yang lebih baru dari ini yang dikirim (untuk polling ringan)."),
              db=Depends(get_db), u=Depends(butuh_izin("monitoring.lihat"))):
    """Skor kesehatan live, deret skor dan sinyal, kesegaran data, dan peristiwa terbaru. Panggil tiap 1 sampai 2 detik dengan `sejak` = waktu titik terakhir."""
    m = _mesin_atau_404(db, machine_id)
    kode = m["machine_code"]
    sm = _status_mesin(db, machine_id)
    try:
        _pastikan_tabel()
        con = _buka()
    except sqlite3.Error as e:
        return {"machine_code": kode, "tersedia": False, "kesegaran": "tidak_tersedia", "alasan": f"Penyimpanan live tidak bisa dibuka: {e}"}
    try:
        akhir = con.execute("SELECT MAX(ts_ms) FROM live_sensor WHERE machine_code=?", (kode,)).fetchone()[0]
        if akhir is None:
            return {"machine_code": kode, "machine_name": m["machine_name"], "status_mesin": sm, "tersedia": False, "kesegaran": "tidak_tersedia",
                    "alasan": "Belum ada data live dari gateway sensor untuk mesin ini.", "impor_otomatis": info_impor(kode)}
        rows = con.execute("SELECT ts_ms, vals FROM live_sensor WHERE machine_code=? AND ts_ms > ? ORDER BY ts_ms",
                           (kode, akhir - JENDELA_HITUNG * 1000)).fetchall()
        lalu = con.execute("SELECT ts_ms, vals FROM live_sensor WHERE machine_code=? AND ts_ms BETWEEN ? AND ? ORDER BY ts_ms",
                           (kode, akhir - HARI_TREN_MS - 300_000, akhir - HARI_TREN_MS + 300_000)).fetchall()
    finally:
        con.close()
    kes, semua = dasar(m["machine_type"])
    titik = [(ms, json.loads(v)) for ms, v in rows]
    skor_titik, peristiwa = hitung(titik, kes)
    if not skor_titik:
        return {"machine_code": kode, "machine_name": m["machine_name"], "status_mesin": sm, "tersedia": False, "kesegaran": "tidak_tersedia",
                "alasan": "Data live yang masuk tidak memuat satu pun sinyal kesehatan untuk tipe mesin ini."}
    ms_akhir, skor, _, status = skor_titik[-1]
    sekarang = int(time.time() * 1000)
    umur = max(0.0, (sekarang - ms_akhir) / 1000)

    batas = max(ms_akhir - detik * 1000, sejak if sejak is not None else 0)
    pts = [(ms, v) for ms, v in titik if ms > batas]
    skor_pts = [[ms, round(s, 2)] for ms, s, _m, _st in skor_titik if ms > batas]
    mentah_pts = [[ms, round(mt, 2)] for ms, _s, mt, _st in skor_titik if ms > batas]     # skor sebelum dihaluskan (EMA), untuk grafik yang bergerak naik turun

    # tren 24 jam: rata-rata skor mentah 5 menit terakhir dibanding rata-rata di sekitar 24 jam sebelumnya (kosong bila retensi lebih pendek)
    tren = None
    if lalu:
        lama, _ = hitung([(ms, json.loads(v)) for ms, v in lalu], kes)
        baru = [mt for ms, _s, mt, _st in skor_titik if ms > ms_akhir - 300_000]
        if lama and baru:
            tren = {"nilai": round(sum(baru) / len(baru) - sum(x[2] for x in lama) / len(lama), 1), "satuan": "poin", "jendela_jam": 24}

    sinyal = []
    nama_ada = sorted({n for _ms, v in titik for n in v})
    for n in nama_ada:
        mu, sd, unit = semua.get(n, (None, None, None))
        sinyal.append({"nama": n, "unit": unit, "kesehatan": n in kes, "rata_normal": mu, "sd_normal": sd,
                       "terakhir": next((round(v[n], 4) for _ms, v in reversed(titik) if n in v), None),
                       "titik": [[ms, round(v[n], 4)] for ms, v in pts if n in v]})
    per = [{"waktu": _iso(ms), "jenis": j, "tingkat": t, "detail": d} for ms, j, t, d in sorted(peristiwa, key=lambda x: x[0], reverse=True)[:20]]
    return {"machine_code": kode, "machine_name": m["machine_name"], "tersedia": True, "status_mesin": sm,
            "kesegaran": "terlambat" if umur > _usang_detik() else "segar", "umur_detik": round(umur, 1),
            "waktu": _iso(ms_akhir), "sekarang_ms": ms_akhir,
            "skor": {"nilai": round(skor, 1), "status": status, "tren": tren, "titik": skor_pts, "titik_mentah": mentah_pts, "batas_sehat": BATAS_SEHAT, "batas_waspada": BATAS_WASPADA},
            "sinyal": sinyal, "peristiwa": per, "impor_otomatis": info_impor(kode)}