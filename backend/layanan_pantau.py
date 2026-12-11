"""Tahap B: pemantauan mesin, kualitas pengukuran, riwayat mesin, sumber data, dan ringkasan Overview.
Sumber data: machine_signals (impor stream MTConnect tiruan + sensor tambahan simulasi), prediction_results, alerts, maintenance_records, audit_logs.
Prinsip spesifikasi: tampilkan hanya data yang ada, tulis 'tersedia: false' bila tidak ada, jangan membagi dengan nol, nilai placeholder tidak ditampilkan."""
import json
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Query

from .db import get_db
from .izin import IZIN_VALID  # noqa: F401  (memastikan modul izin termuat)
from .security import butuh_izin

router = APIRouter()

LABEL_DATA_SIMULASI = "SIMULASI: data sinyal berasal dari agent MTConnect tiruan dan simulator sensor, bukan dari mesin produksi."
KONFIGURASI_BAWAAN = {"terlambat_menit": 30, "hilang_menit": 1440, "kualitas_tidak_berubah_jam": 24}
FMT = "%Y-%m-%dT%H:%M:%SZ"
SINYAL_SUHU = {"room_temp_c"}
SINYAL_POSISI_AWAL = "path_position"


def _sekarang():
    return datetime.now(timezone.utc)


def _waktu(s):
    return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)


def _mesin(db, machine_id):
    m = db.execute("SELECT * FROM machines WHERE machine_id=?", (machine_id,)).fetchone()
    if not m:
        raise HTTPException(404, "Mesin tidak ditemukan")
    return m


def konfigurasi_mesin(m):
    """Konfigurasi mesin = bawaan ditimpa isi kolom configuration (JSON) bila ada."""
    k = dict(KONFIGURASI_BAWAAN)
    try:
        k.update(json.loads(m["configuration"]) if m["configuration"] else {})
    except (ValueError, TypeError):
        pass
    return k


@lru_cache(maxsize=8)
def _asal_sinyal(tipe):
    """Peta nama sinyal -> asal (mirip_xml, sensor_tambahan, turunan_xml) dari signal_catalog di dataset.db. Kosong bila dataset.db tidak ada."""
    import sqlite3
    from .db import DATASET_DB
    try:
        con = sqlite3.connect(DATASET_DB)
        try:
            return {r[0]: r[1] for r in con.execute("SELECT signal_name, origin FROM signal_catalog WHERE machine_type=?", (tipe,))}
        finally:
            con.close()
    except sqlite3.Error:
        return {}


def _terbaru(db, machine_id):
    rows = db.execute("""SELECT s.signal_name, s.recorded_at, s.value_num, s.value_text, s.unit, s.data_quality_status FROM machine_signals s
                         JOIN (SELECT signal_name, MAX(recorded_at) t FROM machine_signals WHERE machine_id=? GROUP BY signal_name) x
                         ON x.signal_name=s.signal_name AND x.t=s.recorded_at WHERE s.machine_id=? ORDER BY s.signal_name""", (machine_id, machine_id)).fetchall()
    return {r["signal_name"]: dict(r) for r in rows}


def kesegaran(db, machine_id, konf):
    """Kesegaran data: segar, terlambat, atau tidak_tersedia, dihitung dari waktu sinyal terakhir terhadap batas pada konfigurasi mesin."""
    t = db.execute("SELECT MAX(recorded_at) FROM machine_signals WHERE machine_id=?", (machine_id,)).fetchone()[0]
    if not t:
        return {"status": "tidak_tersedia", "waktu_data_terakhir": None, "umur_menit": None, "alasan": "Belum ada sinyal yang diterima untuk mesin ini",
                "batas_terlambat_menit": konf["terlambat_menit"], "batas_hilang_menit": konf["hilang_menit"]}
    umur = (_sekarang() - _waktu(t)).total_seconds() / 60
    st = "segar" if umur <= konf["terlambat_menit"] else ("terlambat" if umur <= konf["hilang_menit"] else "tidak_tersedia")
    return {"status": st, "waktu_data_terakhir": t, "umur_menit": round(umur, 1),
            "batas_terlambat_menit": konf["terlambat_menit"], "batas_hilang_menit": konf["hilang_menit"]}


def _nilai(r):
    return r["value_num"] if r["value_num"] is not None else r["value_text"]


def _valid(r):
    """Nilai dianggap valid bila ada dan bukan UNAVAILABLE."""
    return r is not None and r["data_quality_status"] != "hilang" and _nilai(r) not in (None, "", "UNAVAILABLE")


# ---------------------------------------------------------------- riwayat perubahan mesin
@router.get("/api/machines/{machine_id}/history", tags=["Mesin"])
def riwayat_mesin(machine_id: int, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                  db=Depends(get_db), u=Depends(butuh_izin("machine.lihat"))):
    """Riwayat perubahan data, lokasi, status siklus hidup, dan konfigurasi mesin (terbaru di atas)."""
    _mesin(db, machine_id)
    total = db.execute("SELECT COUNT(*) FROM machine_history WHERE machine_id=?", (machine_id,)).fetchone()[0]
    items = [dict(r) for r in db.execute("SELECT history_id, changed_at, username, field, old_value, new_value FROM machine_history WHERE machine_id=? ORDER BY history_id DESC LIMIT ? OFFSET ?",
                                         (machine_id, limit, offset))]
    return {"total": total, "limit": limit, "offset": offset, "items": items}


# ---------------------------------------------------------------- sumber data
@router.get("/api/machines/{machine_id}/data-source", tags=["Mesin"])
def sumber_data(machine_id: int, db=Depends(get_db), u=Depends(butuh_izin("monitoring.lihat"))):
    """Sumber data yang terhubung ke mesin: status aliran MTConnect, jumlah sinyal per asal, dan kesegarannya."""
    m = _mesin(db, machine_id)
    konf = konfigurasi_mesin(m)
    asal = _asal_sinyal(m["machine_type"])
    per_sinyal = db.execute("SELECT signal_name, COUNT(*) n, MAX(recorded_at) terakhir FROM machine_signals WHERE machine_id=? GROUP BY signal_name ORDER BY signal_name", (machine_id,)).fetchall()
    per_asal = {}
    for r in per_sinyal:
        a = asal.get(r["signal_name"], "tidak_diketahui")
        d = per_asal.setdefault(a, {"jumlah_sinyal": 0, "jumlah_data": 0, "nama_sinyal": []})
        d["jumlah_data"] += r["n"]; d["nama_sinyal"].append(r["signal_name"])
        d["jumlah_sinyal"] += 1
    cp = db.execute("SELECT instance_id, next_sequence, updated_at FROM stream_checkpoints WHERE machine_id=?", (machine_id,)).fetchone()
    return {"machine_code": m["machine_code"], "aliran_mtconnect": dict(cp) if cp else None, "per_asal": per_asal,
            "kesegaran": kesegaran(db, machine_id, konf), "label_simulasi": LABEL_DATA_SIMULASI,
            "keterangan_asal": {"mirip_xml": "dari agent MTConnect", "sensor_tambahan": "dari gateway sensor tambahan", "turunan_xml": "dihitung dari XML"}}


# ---------------------------------------------------------------- monitoring mesin
@router.get("/api/machines/{machine_id}/monitoring", tags=["Pemantauan"])
def pantau_mesin(machine_id: int, db=Depends(get_db), u=Depends(butuh_izin("monitoring.lihat"))):
    """Kondisi terakhir mesin: status, mode operasi, posisi, temperatur, sensor tambahan, dan kesegaran data. Yang tidak tersedia ditandai tersedia=false."""
    m = _mesin(db, machine_id)
    konf = konfigurasi_mesin(m)
    asal = _asal_sinyal(m["machine_type"])
    t = _terbaru(db, machine_id)

    def satu(nama):
        r = t.get(nama)
        if not _valid(r):
            return {"tersedia": False, "nilai": None, "waktu": r["recorded_at"] if r else None}
        return {"tersedia": True, "nilai": _nilai(r), "waktu": r["recorded_at"]}

    posisi = [{"sinyal": n, "nilai": r["value_num"], "unit": r["unit"], "waktu": r["recorded_at"]} for n, r in t.items() if n.startswith(SINYAL_POSISI_AWAL) and _valid(r)]
    suhu, diabaikan = [], []
    for n in sorted(SINYAL_SUHU):
        r = t.get(n)
        if r is None or not _valid(r):
            continue
        if r["value_num"] == 0:
            diabaikan.append({"sinyal": n, "alasan": "bernilai 0, dianggap placeholder dan tidak ditampilkan"})
            continue
        suhu.append({"sinyal": n, "nilai": r["value_num"], "unit": r["unit"], "waktu": r["recorded_at"], "bukan_data_sensor_kontinu": True})
    sensor = []
    for n, r in sorted(t.items()):
        if asal.get(n) == "sensor_tambahan" and n not in SINYAL_SUHU and r["value_num"] is not None and _valid(r):
            sensor.append({"sinyal": n, "nilai": r["value_num"], "unit": r["unit"], "waktu": r["recorded_at"], "simulasi": True})
    err = t.get("error_text")
    return {"machine_code": m["machine_code"], "machine_name": m["machine_name"], "kesegaran": kesegaran(db, machine_id, konf),
            "status_mesin": satu("execution"), "mode_operasi": satu("controller_mode"),
            "pesan_error": {"tersedia": True, "nilai": _nilai(err), "waktu": err["recorded_at"]} if _valid(err) else {"tersedia": False, "nilai": None},
            "posisi": posisi, "temperatur": suhu, "sensor_tambahan": sensor, "diabaikan": diabaikan,
            "label_simulasi": LABEL_DATA_SIMULASI}


@router.get("/api/machines/{machine_id}/monitoring/timeline", tags=["Pemantauan"])
def garis_waktu(machine_id: int, limit: int = Query(50, ge=1, le=500), db=Depends(get_db), u=Depends(butuh_izin("monitoring.lihat"))):
    """Garis waktu event: setiap perubahan status mesin (execution) dan setiap pesan error baru, terbaru di atas."""
    _mesin(db, machine_id)
    rows = db.execute("SELECT recorded_at, signal_name, value_text FROM machine_signals WHERE machine_id=? AND signal_name IN ('execution','error_text') AND value_text IS NOT NULL "
                      "ORDER BY recorded_at ASC LIMIT 20000", (machine_id,)).fetchall()
    terakhir, event = {}, []
    for r in rows:
        v = r["value_text"]
        if r["signal_name"] == "error_text" and v in ("", "UNAVAILABLE", "NORMAL"):
            terakhir["error_text"] = v
            continue
        if terakhir.get(r["signal_name"]) != v and v != "UNAVAILABLE":
            event.append({"waktu": r["recorded_at"], "jenis": "perubahan_status" if r["signal_name"] == "execution" else "pesan_error", "nilai": v,
                          "dari": terakhir.get(r["signal_name"])})
        if v != "UNAVAILABLE":
            terakhir[r["signal_name"]] = v
    event.reverse()
    return {"total_event": len(event), "event": event[:limit], "label_simulasi": LABEL_DATA_SIMULASI}


@router.get("/api/machines/{machine_id}/monitoring/history", tags=["Pemantauan"])
def riwayat_pantau(machine_id: int, sinyal: str = Query(..., description="Nama sinyal, mis. execution, vibration_rms"),
                   dari: str = Query(None, description="UTC, mis. 2026-10-01T00:00:00Z"), sampai: str = Query(None),
                   limit: int = Query(200, ge=1, le=2000), db=Depends(get_db), u=Depends(butuh_izin("monitoring.lihat"))):
    """Riwayat nilai satu sinyal menurut waktu rekam (terbaru di atas). Titik yang jarang tidak boleh dibaca sebagai deret waktu kontinu."""
    _mesin(db, machine_id)
    w, a = ["machine_id=?", "signal_name=?"], [machine_id, sinyal]
    if dari:
        w.append("recorded_at>=?"); a.append(dari)
    if sampai:
        w.append("recorded_at<=?"); a.append(sampai)
    where = " AND ".join(w)
    total = db.execute(f"SELECT COUNT(*) FROM machine_signals WHERE {where}", a).fetchone()[0]
    items = [dict(r) for r in db.execute(f"SELECT recorded_at, value_num, value_text, unit, data_quality_status FROM machine_signals WHERE {where} ORDER BY recorded_at DESC LIMIT ?", (*a, limit))]
    return {"sinyal": sinyal, "total": total, "ditampilkan": len(items), "items": items, "label_simulasi": LABEL_DATA_SIMULASI}


# ---------------------------------------------------------------- kualitas pengukuran
def _deret_kualitas(db, machine_id, limit, dari=None, sampai=None):
    w, a = ["machine_id=?", "signal_name IN ('characteristics_all','characteristics_good','characteristics_bad')"], [machine_id]
    if dari:
        w.append("recorded_at>=?"); a.append(dari)
    if sampai:
        w.append("recorded_at<=?"); a.append(sampai)
    rows = db.execute("SELECT recorded_at, MAX(CASE WHEN signal_name='characteristics_all' THEN value_num END) total, "
                      "MAX(CASE WHEN signal_name='characteristics_good' THEN value_num END) dalam, MAX(CASE WHEN signal_name='characteristics_bad' THEN value_num END) luar "
                      f"FROM machine_signals WHERE {' AND '.join(w)} GROUP BY recorded_at ORDER BY recorded_at DESC LIMIT ?", (*a, limit)).fetchall()
    out = []
    for r in rows:
        tot, dl, lr = r["total"], r["dalam"], r["luar"]
        out.append({"waktu": r["recorded_at"], "total": tot, "dalam_toleransi": dl, "luar_toleransi": lr,
                    "quality_rate": round(dl / tot * 100, 2) if (tot and dl is not None) else None})
    return out


@router.get("/api/machines/{machine_id}/quality", tags=["Kualitas"])
def kualitas(machine_id: int, db=Depends(get_db), u=Depends(butuh_izin("quality.lihat"))):
    """Ringkasan kualitas pengukuran: total, dalam toleransi, luar toleransi, dan quality rate (dalam/total x 100%).
    Total kosong atau nol -> quality_rate 'N/A' (tidak dibagi nol). Counter tidak berubah lama -> ditandai kemungkinan tidak diperbarui."""
    m = _mesin(db, machine_id)
    konf = konfigurasi_mesin(m)
    deret = _deret_kualitas(db, machine_id, 5000)
    if not deret:
        return {"machine_code": m["machine_code"], "tersedia": False, "alasan": "Belum ada data karakteristik pengukuran", "quality_rate": "N/A", "label_simulasi": LABEL_DATA_SIMULASI}
    p = deret[0]
    valid = p["total"] is not None
    rate = p["quality_rate"] if p["quality_rate"] is not None else "N/A"
    # sejak kapan nilai (total, dalam, luar) tidak berubah
    sejak = p["waktu"]
    for d in deret[1:]:
        if (d["total"], d["dalam_toleransi"], d["luar_toleransi"]) != (p["total"], p["dalam_toleransi"], p["luar_toleransi"]):
            break
        sejak = d["waktu"]
    jam = (_waktu(p["waktu"]) - _waktu(sejak)).total_seconds() / 3600
    stale = jam >= konf["kualitas_tidak_berubah_jam"] and len(deret) > 1
    return {"machine_code": m["machine_code"], "tersedia": valid, "waktu": p["waktu"], "total_karakteristik": p["total"], "dalam_toleransi": p["dalam_toleransi"],
            "luar_toleransi": p["luar_toleransi"], "quality_rate": rate,
            "kemungkinan_tidak_diperbarui": bool(stale), "counter_tidak_berubah_selama_jam": round(jam, 1), "batas_jam": konf["kualitas_tidak_berubah_jam"],
            "jumlah_titik_data": len(deret), "label_simulasi": LABEL_DATA_SIMULASI}


@router.get("/api/machines/{machine_id}/quality/history", tags=["Kualitas"])
def riwayat_kualitas(machine_id: int, dari: str = Query(None), sampai: str = Query(None), limit: int = Query(200, ge=1, le=2000),
                     db=Depends(get_db), u=Depends(butuh_izin("quality.lihat"))):
    """Riwayat hasil ukur menurut waktu (terbaru di atas)."""
    _mesin(db, machine_id)
    items = _deret_kualitas(db, machine_id, limit, dari, sampai)
    return {"ditampilkan": len(items), "items": items, "label_simulasi": LABEL_DATA_SIMULASI}


@router.get("/api/machines/{machine_id}/quality/trend", tags=["Kualitas"])
def tren_kualitas(machine_id: int, db=Depends(get_db), u=Depends(butuh_izin("quality.lihat"))):
    """Tren quality rate. Hanya dibuat bila ada minimal 6 titik dengan nilai berbeda; kalau hanya snapshot, tersedia=false."""
    _mesin(db, machine_id)
    deret = _deret_kualitas(db, machine_id, 2000)
    nilai = {(d["total"], d["dalam_toleransi"]) for d in deret if d["quality_rate"] is not None}
    if len(nilai) < 6:
        return {"tersedia": False, "alasan": f"Titik data berbeda baru {len(nilai)}, minimal 6. Data berupa snapshot tidak dibuat menjadi tren kontinu.", "label_simulasi": LABEL_DATA_SIMULASI}
    seri = [d for d in reversed(deret) if d["quality_rate"] is not None]
    return {"tersedia": True, "jumlah_titik": len(seri), "dari": seri[0]["waktu"], "sampai": seri[-1]["waktu"], "titik": [{"waktu": d["waktu"], "quality_rate": d["quality_rate"]} for d in seri],
            "label_simulasi": LABEL_DATA_SIMULASI}


# ---------------------------------------------------------------- overview
def _kondisi(status):
    return {"sehat": "normal", "waspada": "perhatian", "kritis": "kritis"}.get((status or "").lower(), "tidak_tersedia")


def _durasi_execution(baris, akhir):
    """Perkiraan jam operasi (ACTIVE atau READY) dan jam berhenti (STOPPED) dari sampel status execution.
    Tiap sampel dianggap berlaku sampai sampel berikutnya (atau `akhir`), dibatasi 3x selisih tipikal antar sampel,
    supaya celah data yang panjang tidak dihitung sebagai waktu operasi. Hasil berupa perkiraan, bukan pencatatan resmi."""
    if not baris:
        return 0.0, 0.0
    sel = [(_waktu(r["recorded_at"]), r["value_text"]) for r in baris]
    celah = sorted((b[0] - a[0]).total_seconds() for a, b in zip(sel, sel[1:]) if b[0] > a[0])
    batas = max(3 * (celah[len(celah) // 2] if celah else 60.0), 60.0)
    operasi = berhenti = 0.0
    for i, (t, v) in enumerate(sel):
        berikut = sel[i + 1][0] if i + 1 < len(sel) else akhir
        d = min(max((berikut - t).total_seconds(), 0.0), batas)
        if v == "STOPPED":
            berhenti += d
        else:
            operasi += d
    return operasi / 3600, berhenti / 3600


@router.get("/api/performa-tren", tags=["Overview"])
def performa_tren(machine_id: int = Query(None, description="Batasi ke satu mesin (kosong = semua mesin)"), jam: int = Query(24, ge=1, le=72, description="Jumlah jam terakhir"),
                  db=Depends(get_db), u=Depends(butuh_izin("overview.lihat"))):
    """Availability dan Quality Rate per jam untuk grafik Performance Trend (filter 24 jam). Pilihan 7 dan 30 hari memakai deret harian di /api/overview."""
    from .layanan_kpi import tren_per_jam
    mesin = db.execute("SELECT * FROM machines ORDER BY machine_code").fetchall()
    if machine_id is not None:
        mesin = [m for m in mesin if m["machine_id"] == machine_id]
        if not mesin:
            raise HTTPException(404, "Mesin tidak ditemukan")
    return {**tren_per_jam(db, mesin, jam), "label_simulasi": LABEL_DATA_SIMULASI}


@router.get("/api/overview", tags=["Overview"])
def overview(machine_id: int = Query(None, description="Batasi ke satu mesin (kosong = semua mesin)"), hari: int = Query(7, ge=1, le=90, description="Panjang periode kartu KPI dalam hari"),
             db=Depends(get_db), u=Depends(butuh_izin("overview.lihat"))):
    """Ringkasan seluruh mesin: kondisi, ketersediaan (periode, termasuk jam operasi dan berhenti), downtime tercatat, prediksi, alert aktif, pemeliharaan, jadwal terdekat, dan aktivitas terbaru.
    Blok `kpi` berisi enam kartu (Total Mesin, Normal, Perhatian, Kritis, Availability, Quality Rate) lengkap dengan perubahan dan deret harian untuk grafik kecil."""
    sekarang_dt = _sekarang()
    sekarang = sekarang_dt.isoformat()
    dari_dt = sekarang_dt - timedelta(days=hari)
    mesin = db.execute("SELECT * FROM machines ORDER BY machine_code").fetchall()
    if machine_id is not None:
        mesin = [m for m in mesin if m["machine_id"] == machine_id]
        if not mesin:
            raise HTTPException(404, "Mesin tidak ditemukan")
    ringkas, hitung = [], {"normal": 0, "perhatian": 0, "kritis": 0, "tidak_tersedia": 0}
    perlu_periksa, ketersediaan = [], []
    for m in mesin:
        p = db.execute("SELECT * FROM prediction_results WHERE machine_id=? ORDER BY COALESCE(window_start, predicted_at) DESC, prediction_id DESC LIMIT 1", (m["machine_id"],)).fetchone()   # urutan sama dengan kartu KPI (layanan_kpi._status_pada)
        k = _kondisi(p["health_status"] if p else None)
        hitung[k] += 1
        ks = kesegaran(db, m["machine_id"], konfigurasi_mesin(m))
        terbuka = db.execute("SELECT COUNT(*) FROM alerts WHERE machine_id=? AND alert_status IN ('baru','diakui')", (m["machine_id"],)).fetchone()[0]
        ringkas.append({"machine_id": m["machine_id"], "machine_code": m["machine_code"], "machine_name": m["machine_name"], "machine_status": m["machine_status"], "kondisi": k,
                        "health_status": p["health_status"] if p else None, "health_index": p["health_index"] if p else None, "risk_level": p["risk_level"] if p else None,
                        "rul_hari": round(p["rul_days"], 1) if p and p["rul_days"] is not None else None, "prediksi_terakhir": p["predicted_at"] if p else None, "simulasi": bool(p["is_simulated"]) if p else None,
                        "peringatan_terbuka": terbuka, "kesegaran_data": ks["status"], "waktu_data_terakhir": ks["waktu_data_terakhir"]})
        if p and p["risk_level"] in ("SEDANG", "TINGGI"):
            perlu_periksa.append({"machine_code": m["machine_code"], "risk_level": p["risk_level"], "prediction_score": p["prediction_score"]})
        # ketersediaan mengikuti periode (hari), sama dengan kartu KPI Availability
        ex = db.execute("SELECT recorded_at, value_text FROM machine_signals WHERE machine_id=? AND signal_name='execution' AND value_text IN ('ACTIVE','READY','STOPPED') "
                        "AND recorded_at>=? AND recorded_at<? ORDER BY recorded_at", (m["machine_id"], dari_dt.strftime(FMT), sekarang_dt.strftime(FMT))).fetchall()
        if ex:
            henti = sum(1 for r in ex if r["value_text"] == "STOPPED")
            jam_op, jam_henti = _durasi_execution(ex, sekarang_dt)
            ketersediaan.append({"machine_code": m["machine_code"], "ketersediaan_persen": round((len(ex) - henti) / len(ex) * 100, 1), "jumlah_interval": len(ex),
                                 "jam_operasi": round(jam_op, 1), "jam_berhenti": round(jam_henti, 1)})
    avail = {"tersedia": bool(ketersediaan), "per_mesin": ketersediaan}
    if ketersediaan:
        tot = sum(x["jumlah_interval"] for x in ketersediaan)
        avail["rata_rata_persen"] = round(sum(x["ketersediaan_persen"] * x["jumlah_interval"] for x in ketersediaan) / tot, 1)
        avail["jam_operasi_total"] = round(sum(x["jam_operasi"] for x in ketersediaan), 1)
        avail["jam_berhenti_total"] = round(sum(x["jam_berhenti"] for x in ketersediaan), 1)
        avail["catatan_durasi"] = "Perkiraan dari sampel status execution, bukan pencatatan resmi."
    else:
        avail["alasan"] = "Belum ada data status mesin (execution) pada periode ini"
    fm, am = ("AND machine_id=?", (machine_id,)) if machine_id is not None else ("", ())   # filter mesin untuk blok di bawah
    risiko = {r[0]: r[1] for r in db.execute(f"SELECT risk_level, COUNT(*) FROM prediction_results WHERE 1=1 {fm} GROUP BY risk_level", am)}
    alert_aktif = [dict(r) for r in db.execute(
        "SELECT a.alert_id, m.machine_code, a.severity, a.alert_status, a.created_at FROM alerts a JOIN machines m USING(machine_id) WHERE a.alert_status IN ('baru','diakui') " + fm.replace("machine_id", "a.machine_id") +
        " ORDER BY CASE a.severity WHEN 'tinggi' THEN 0 WHEN 'sedang' THEN 1 ELSE 2 END, a.created_at DESC LIMIT 20", am)]
    sev = {r[0]: r[1] for r in db.execute(f"SELECT severity, COUNT(*) FROM alerts WHERE alert_status IN ('baru','diakui') {fm} GROUP BY severity", am)}
    # umur alert aktif (sejak dibuat) per tingkat, untuk radar Alert Aging & Severity. Dihitung dari SEMUA alert aktif, bukan dari daftar 20 baris di atas.
    umur = {"lt1": {}, "j1_8": {}, "j8_24": {}, "gt24": {}}
    for r in db.execute(f"SELECT severity, created_at FROM alerts WHERE alert_status IN ('baru','diakui') {fm}", am):
        try:
            dibuat = datetime.fromisoformat(str(r[1]).replace("Z", "+00:00"))
        except ValueError:
            continue
        dibuat = dibuat if dibuat.tzinfo else dibuat.replace(tzinfo=timezone.utc)
        jam = max((sekarang_dt - dibuat).total_seconds() / 3600, 0)
        kunci = "lt1" if jam < 1 else "j1_8" if jam < 8 else "j8_24" if jam < 24 else "gt24"
        umur[kunci][r[0]] = umur[kunci].get(r[0], 0) + 1
    pem = {r[0]: r[1] for r in db.execute(f"SELECT maintenance_status, COUNT(*) FROM maintenance_records WHERE 1=1 {fm} GROUP BY maintenance_status", am)}
    mendatang = [dict(r) for r in db.execute(
        "SELECT r.maintenance_id, m.machine_code, r.maintenance_type, r.scheduled_at, r.maintenance_status FROM maintenance_records r JOIN machines m USING(machine_id) "
        "WHERE r.maintenance_status='dijadwalkan' AND r.scheduled_at>=? " + fm.replace("machine_id", "r.machine_id") + " ORDER BY r.scheduled_at LIMIT 10", (sekarang, *am))]
    lewat = [dict(r) for r in db.execute(
        "SELECT r.maintenance_id, m.machine_code, r.maintenance_type, r.scheduled_at, r.maintenance_status FROM maintenance_records r JOIN machines m USING(machine_id) "
        "WHERE r.maintenance_status IN ('dijadwalkan','dikerjakan') AND r.scheduled_at<? " + fm.replace("machine_id", "r.machine_id") + " ORDER BY r.scheduled_at LIMIT 10", (sekarang, *am))]
    # jumlah eksak (daftar `lewat` di atas dibatasi 10 baris, jadi panjangnya bukan jumlah sebenarnya)
    lewat_total = db.execute(f"SELECT COUNT(*) FROM maintenance_records WHERE maintenance_status IN ('dijadwalkan','dikerjakan') AND scheduled_at<? {fm}", (sekarang, *am)).fetchone()[0]
    # downtime yang dicatat (tabel downtime_events), dipotong ke periode; yang belum ditutup dihitung sampai sekarang
    dt_menit, dt_jumlah, dt_buka = 0.0, 0, 0
    dt_per_mesin = {}   # rincian per mesin untuk grafik Pareto Downtime
    garis_waktu = []   # potongan downtime (sudah dipotong ke periode) untuk timeline per mesin; selesai null = masih berjalan
    for r in db.execute(f"SELECT d.machine_id, m.machine_code, d.started_at, d.ended_at FROM downtime_events d JOIN machines m ON m.machine_id=d.machine_id WHERE d.started_at<? AND (d.ended_at IS NULL OR d.ended_at>=?) {fm.replace('machine_id', 'd.machine_id')}", (sekarang_dt.strftime(FMT), dari_dt.strftime(FMT), *am)):
        try:
            mulai = max(_waktu(r["started_at"]), dari_dt)
            selesai = min(_waktu(r["ended_at"]) if r["ended_at"] else sekarang_dt, sekarang_dt)
        except (ValueError, TypeError):
            continue
        if selesai > mulai:
            menit = (selesai - mulai).total_seconds() / 60
            dt_jumlah += 1
            dt_menit += menit
            dt_buka += 0 if r["ended_at"] else 1
            pm = dt_per_mesin.setdefault(r["machine_id"], {"machine_id": r["machine_id"], "machine_code": r["machine_code"], "menit": 0.0, "jumlah": 0})
            pm["menit"] += menit
            pm["jumlah"] += 1
            garis_waktu.append({"machine_code": r["machine_code"], "mulai": mulai.isoformat(), "selesai": selesai.isoformat() if r["ended_at"] else None})
    per_mesin_dt = sorted(({"machine_id": v["machine_id"], "machine_code": v["machine_code"], "jam": round(v["menit"] / 60, 1), "jumlah": v["jumlah"]} for v in dt_per_mesin.values()), key=lambda x: -x["jam"])
    downtime_tercatat = {"jumlah": dt_jumlah, "total_jam": round(dt_menit / 60, 1), "berlangsung": dt_buka, "per_mesin": per_mesin_dt, "garis_waktu": sorted(garis_waktu, key=lambda x: x["mulai"])[-300:]}

    # aktivitas terbaru: audit log (non-mesin) + peristiwa alert + peristiwa maintenance, digabung dan diurutkan menurut waktu.
    # Aksi alert dan maintenance diambil dari tabel peristiwanya (lebih rinci), jadi modul itu dilewati di audit log supaya tidak ganda.
    aktivitas = []
    if machine_id is None:
        aktivitas += [dict(r) for r in db.execute("SELECT created_at, username, action, module, entity, entity_id, NULL AS machine_code FROM audit_logs "
                                                  "WHERE action<>'login_gagal' AND COALESCE(module,'') NOT IN ('alert','maintenance') ORDER BY log_id DESC LIMIT 10")]
    aktivitas += [dict(r) for r in db.execute(
        "SELECT e.created_at, e.username, e.event_type AS action, 'alert' AS module, 'alert' AS entity, e.alert_id AS entity_id, m.machine_code FROM alert_events e "
        "JOIN alerts a ON a.alert_id=e.alert_id JOIN machines m ON m.machine_id=a.machine_id WHERE 1=1 " + fm.replace("machine_id", "a.machine_id") + " ORDER BY e.event_id DESC LIMIT 10", am)]
    aktivitas += [dict(r) for r in db.execute(
        "SELECT e.created_at, e.username, e.event_type AS action, 'maintenance' AS module, 'maintenance' AS entity, e.maintenance_id AS entity_id, m.machine_code FROM maintenance_events e "
        "JOIN maintenance_records r ON r.maintenance_id=e.maintenance_id JOIN machines m ON m.machine_id=r.machine_id WHERE 1=1 " + fm.replace("machine_id", "r.machine_id") + " ORDER BY e.event_id DESC LIMIT 10", am)]
    aktivitas.sort(key=lambda x: x["created_at"] or "", reverse=True)
    aktivitas = aktivitas[:10]
    from .layanan_kpi import hitung_kpi
    return {"dibuat_pada": sekarang, "label_simulasi": LABEL_DATA_SIMULASI, "kpi": hitung_kpi(db, mesin, hari, LABEL_DATA_SIMULASI),
            "ringkasan_mesin": {"jumlah_mesin": len(mesin), **hitung},
            "ketersediaan_mesin": avail, "kesehatan_mesin": ringkas,
            "ringkasan_prediksi": {"jumlah_prediksi": sum(risiko.values()), "per_risiko": risiko, "perlu_diperiksa": perlu_periksa},
            "alert_aktif": {"per_tingkat": sev, "daftar": alert_aktif, "umur": umur},
            "ringkasan_pemeliharaan": {s: pem.get(s, 0) for s in ("diajukan", "dijadwalkan", "dikerjakan", "selesai", "batal")},
            "pemeliharaan_mendatang": mendatang, "pemeliharaan_lewat_tenggat": lewat, "jumlah_lewat_tenggat": lewat_total, "aktivitas_terbaru": aktivitas,
            "downtime_tercatat": downtime_tercatat}