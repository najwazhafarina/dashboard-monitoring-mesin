"""Kartu KPI dashboard: Total Mesin, Normal, Perlu Perhatian, Kritis, Availability, Quality Rate.
Tiap kartu berisi nilai, perubahan dibanding periode sebelumnya, dan deret harian untuk grafik kecil (sparkline).
Aturan: tidak ada angka karangan. Kalau datanya belum ada, kartu berstatus tersedia=false dengan alasan.
Periode berakhir pada DATA TERAKHIR yang ada (bukan jam sekarang), jadi data yang berhenti masuk tetap bisa dibaca dan ditandai 'usang'.
Hari dihitung menurut WIB (UTC+7). Deret tren minimal 7 hari. Data adalah SIMULASI.
Availability dan Quality Rate dibaca dari data mentah (machine_signals); hari yang data mentahnya sudah dihapus oleh retensi diisi dari ringkasan harian (kpi_harian)."""
from datetime import datetime, timedelta, timezone

from . import layanan_oee
from . import layanan_ringkasan as rr

WIB = timedelta(hours=7)
JAM_USANG = 24
MIN_HARI_TREN = 7
KUNCI_STATUS = {"sehat": "normal", "waspada": "perhatian", "kritis": "kritis"}


def _dt(s):
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _iso(d):
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hari_wib(d):
    return (d + WIB).date()


def _kartu(nilai, satuan, alasan=None, perubahan=None, tren=None, **tambahan):
    return {"nilai": nilai, "satuan": satuan, "tersedia": nilai is not None, "alasan": alasan if nilai is None else None, "perubahan": perubahan, "tren": tren, **tambahan}


def _ubah(sekarang, sebelum, satuan, pembanding):
    if sekarang is None or sebelum is None:
        return None
    return {"nilai": round(sekarang - sebelum, 2), "satuan": satuan, "pembanding": pembanding}


# ---------------------------------------------------------------- status mesin (Normal / Perhatian / Kritis)
def _status_pada(db, machine_id, t):
    r = db.execute("SELECT health_status FROM prediction_results WHERE machine_id=? AND COALESCE(window_start, predicted_at)<=? ORDER BY COALESCE(window_start, predicted_at) DESC LIMIT 1",
                   (machine_id, _iso(t))).fetchone()
    return KUNCI_STATUS.get((r[0] or "").lower(), "tidak_tersedia") if r else "tidak_tersedia"


def _hitung_status(db, ids, t):
    h = {"normal": 0, "perhatian": 0, "kritis": 0, "tidak_tersedia": 0}
    for i in ids:
        h[_status_pada(db, i, t)] += 1
    return h


# ---------------------------------------------------------------- availability
def _baris_execution(db, ids, dari, sampai):
    if not ids:
        return []
    q = ",".join("?" * len(ids))
    return db.execute(f"SELECT machine_id, recorded_at, value_text FROM machine_signals WHERE machine_id IN ({q}) AND signal_name='execution' AND value_text IN ('ACTIVE','READY','STOPPED') "
                      "AND recorded_at>=? AND recorded_at<?", (*ids, _iso(dari), _iso(sampai))).fetchall()


def _avail(baris):
    n = len(baris)
    if not n:
        return None
    return round((n - sum(1 for r in baris if r["value_text"] == "STOPPED")) / n * 100, 1)


# ---------------------------------------------------------------- quality rate
def _kenaikan(db, mid, dari, sampai):
    """Per baris waktu: (waktu, total, baik). Bila counter kumulatif (hampir selalu naik), diubah menjadi kenaikan per baris."""
    rows = db.execute("SELECT recorded_at, MAX(CASE WHEN signal_name='characteristics_all' THEN value_num END) t, MAX(CASE WHEN signal_name='characteristics_good' THEN value_num END) g "
                      "FROM machine_signals WHERE machine_id=? AND signal_name IN ('characteristics_all','characteristics_good') AND recorded_at>=? AND recorded_at<? GROUP BY recorded_at ORDER BY recorded_at",
                      (mid, _iso(dari), _iso(sampai))).fetchall()
    rows = [(r["recorded_at"], r["t"], r["g"]) for r in rows if r["t"] is not None and r["g"] is not None]
    if len(rows) >= 10:
        naik = sum(1 for a, b in zip(rows, rows[1:]) if b[1] >= a[1])
        if naik / (len(rows) - 1) >= 0.95 and rows[-1][1] > rows[0][1]:   # counter kumulatif
            return [(b[0], max(b[1] - a[1], 0.0), max(b[2] - a[2], 0.0)) for a, b in zip(rows, rows[1:])]
    return rows


def _qr(db, ids, dari, sampai):
    """-> (quality_rate_persen atau None, deret [(waktu, total, baik)])"""
    deret = []
    for i in ids:
        deret += _kenaikan(db, i, dari, sampai)
    tot = sum(x[1] for x in deret)
    return (round(sum(x[2] for x in deret) / tot * 100, 2) if tot > 0 else None), deret


# ---------------------------------------------------------------- data mentah + ringkasan harian
def _avail_per_hari(db, ids, dari, sampai):
    """-> {hari WIB: [jumlah interval, jumlah STOPPED]}. Data mentah dipakai bila ada; hari yang mentahnya sudah dihapus (retensi) diisi dari ringkasan harian."""
    per, ada = {}, set()
    for r in _baris_execution(db, ids, dari, sampai):
        h = _hari_wib(_dt(r["recorded_at"]))
        ada.add((r["machine_id"], h))
        p = per.setdefault(h, [0, 0])
        p[0] += 1
        p[1] += 1 if r["value_text"] == "STOPPED" else 0
    for mid, h, n, stop, _, _ in rr.baca_harian(db, ids, _hari_wib(dari), _hari_wib(sampai - timedelta(seconds=1))):
        if (mid, h) not in ada and n:
            p = per.setdefault(h, [0, 0])
            p[0] += n
            p[1] += stop
    return per


def _avail_nilai(p):
    return None if not p or not p[0] else round((p[0] - p[1]) / p[0] * 100, 1)


def _avail_total(per):
    n, stop = sum(p[0] for p in per.values()), sum(p[1] for p in per.values())
    return _avail_nilai([n, stop])


def _qr_per_hari(db, ids, dari, sampai):
    """-> {hari WIB: [total karakteristik, yang baik]}. Sama seperti di atas: mentah dulu, ringkasan untuk hari yang mentahnya sudah dihapus."""
    per, ada = {}, set()
    for i in ids:
        for w, t, g in _kenaikan(db, i, dari, sampai):
            h = _hari_wib(_dt(w))
            ada.add((i, h))
            p = per.setdefault(h, [0.0, 0.0])
            p[0] += t
            p[1] += g
    for mid, h, _, _, t, g in rr.baca_harian(db, ids, _hari_wib(dari), _hari_wib(sampai - timedelta(seconds=1))):
        if (mid, h) not in ada and t > 0:
            p = per.setdefault(h, [0.0, 0.0])
            p[0] += t
            p[1] += g
    return per


def _qr_total(per):
    t, g = sum(p[0] for p in per.values()), sum(p[1] for p in per.values())
    return (round(g / t * 100, 2) if t > 0 else None), t


# ---------------------------------------------------------------- gabungan
def hitung_kpi(db, mesin, hari, label_simulasi):
    ids = [m["machine_id"] for m in mesin]
    now = datetime.now(timezone.utc)
    terakhir = []
    if ids:
        q = ",".join("?" * len(ids))
        wajar = _iso(now + timedelta(minutes=5))        # data bertanggal masa depan (mis. simulasi 600x) tidak boleh menggeser jendela grafik
        for sql in (f"SELECT MAX(recorded_at) FROM machine_signals WHERE machine_id IN ({q}) AND recorded_at <= ?", f"SELECT MAX(COALESCE(window_start, predicted_at)) FROM prediction_results WHERE machine_id IN ({q}) AND COALESCE(window_start, predicted_at) <= ?"):
            v = db.execute(sql, (*ids, wajar)).fetchone()[0]
            if v:
                terakhir.append(_dt(v))
    selesai = max(terakhir) if terakhir else now
    mulai = selesai - timedelta(days=hari)
    mulai_prev = mulai - timedelta(days=hari)
    umur_jam = round((now - selesai).total_seconds() / 3600, 1)
    hasil = {"dasar_waktu": _iso(selesai), "periode": {"hari": hari, "dari": _iso(mulai), "sampai": _iso(selesai), "pembanding_dari": _iso(mulai_prev), "pembanding_sampai": _iso(mulai)},
             "kesegaran": {"data_terakhir": _iso(selesai) if terakhir else None, "umur_jam": umur_jam if terakhir else None, "usang": (umur_jam > JAM_USANG) if terakhir else None,
                           "keterangan": "Data terakhir sudah lama (jam sekarang jauh di atas data terakhir). Angka mengikuti data terakhir yang ada." if terakhir and umur_jam > JAM_USANG else None},
             "label_simulasi": label_simulasi, "mesin": [m["machine_code"] for m in mesin]}
    # hari-hari dalam periode (WIB), dari yang lama ke baru
    # deret harian minimal 7 hari, supaya grafik kecil tetap punya bentuk walau periode kartu hanya 1 hari
    hari_tren = max(hari, MIN_HARI_TREN)
    hasil["periode"]["hari_tren"] = hari_tren
    hari_list = sorted({_hari_wib(selesai - timedelta(days=k)) for k in range(hari_tren)})
    batas_hari = {h: min(datetime(h.year, h.month, h.day, tzinfo=timezone.utc) + timedelta(days=1) - WIB, selesai) for h in hari_list}
    kunci = _hari_wib
    titik = lambda h, v: {"tanggal": h.isoformat(), "waktu": _iso(batas_hari[h]), "nilai": v}

    # --- kartu jumlah
    if not ids:
        kosong = _kartu(None, "mesin", "Tidak ada mesin")
        hasil["kartu"] = {k: kosong for k in ("total_mesin", "normal", "perhatian", "kritis", "availability", "quality_rate")}
        return hasil
    sekarang_h = _hitung_status(db, ids, selesai)
    awal_h = _hitung_status(db, ids, mulai)
    ada_prediksi = db.execute(f"SELECT 1 FROM prediction_results WHERE machine_id IN ({','.join('?' * len(ids))}) LIMIT 1", ids).fetchone()
    harian = [(h, _hitung_status(db, ids, batas_hari[h])) for h in hari_list]
    alasan_pred = "Belum ada prediksi. Jalankan prediksi untuk mesin ini (POST /api/machines/{id}/predict) atau muat data simulasi dengan python muat_demo.py"
    kartu = {"total_mesin": _kartu(len(ids), "mesin")}
    for k, nama in (("normal", "normal"), ("perhatian", "perhatian"), ("kritis", "kritis")):
        if not ada_prediksi:
            kartu[k] = _kartu(None, "mesin", alasan_pred)
        else:
            kartu[k] = _kartu(sekarang_h[k], "mesin", perubahan=_ubah(sekarang_h[k], awal_h[k], "mesin", f"{hari} hari lalu"),
                              tren=[titik(h, v[k]) for h, v in harian])
    # nama mesin untuk tiap status saat ini (dipakai donut Kondisi Mesin di frontend)
    per_status = {"normal": [], "perhatian": [], "kritis": [], "tidak_tersedia": []}
    for m in mesin:
        per_status[_status_pada(db, m["machine_id"], selesai)].append(m["machine_code"])
    for k in ("normal", "perhatian", "kritis"):
        if kartu[k]["nilai"] is not None:
            kartu[k]["daftar_mesin"] = per_status[k]
    kartu["total_mesin"]["daftar_tidak_tersedia"] = per_status["tidak_tersedia"]
    kartu["total_mesin"]["tidak_tersedia"] = sekarang_h["tidak_tersedia"]
    kartu["total_mesin"]["keterangan"] = f"{sekarang_h['tidak_tersedia']} mesin belum punya prediksi" if sekarang_h["tidak_tersedia"] else None

    # --- availability
    per_cur = _avail_per_hari(db, ids, mulai, selesai + timedelta(seconds=1))
    per_prev = _avail_per_hari(db, ids, mulai_prev, mulai)
    if not per_cur:
        kartu["availability"] = _kartu(None, "%", "Belum ada data status mesin (execution) pada periode ini. Impor data status, atau jalankan python muat_demo.py")
    else:
        v = _avail_total(per_cur)
        kartu["availability"] = _kartu(v, "%", perubahan=_ubah(v, _avail_total(per_prev), "poin persen", f"{hari} hari sebelumnya"),
                                       tren=[titik(h, _avail_nilai(per_cur.get(h))) for h in hari_list],
                                       jumlah_interval=sum(p[0] for p in per_cur.values()), catatan="Persentase interval status bukan STOPPED (ACTIVE dan READY dihitung tersedia; UNAVAILABLE tidak dihitung)")

    # --- quality rate
    per_q = _qr_per_hari(db, ids, mulai, selesai + timedelta(seconds=1))
    v, tot_q = _qr_total(per_q)
    if v is None:
        kartu["quality_rate"] = _kartu(None, "%", "N/A: belum ada data karakteristik pengukuran pada periode ini, atau totalnya nol. Impor data kualitas, atau jalankan python muat_demo.py")
    else:
        vp, _ = _qr_total(_qr_per_hari(db, ids, mulai_prev, mulai))
        kartu["quality_rate"] = _kartu(v, "%", perubahan=_ubah(v, vp, "poin persen", f"{hari} hari sebelumnya"),
                                       tren=[titik(h, round(per_q[h][1] / per_q[h][0] * 100, 2) if h in per_q and per_q[h][0] > 0 else None) for h in hari_list],
                                       total_karakteristik=round(tot_q), catatan="Karakteristik dalam toleransi dibagi total karakteristik pada periode (dijumlahkan, bukan satu snapshot)")
    hasil["kartu"] = kartu
    hasil["oee"] = layanan_oee.hitung(db, mesin, _iso(mulai), _iso(selesai + timedelta(seconds=1)),
                                      lambda mid: _qr_total(_qr_per_hari(db, [mid], mulai, selesai + timedelta(seconds=1)))[0])
    return hasil

# ---------------------------------------------------------------- tren per jam (filter 24 jam di grafik Performance Trend)
def tren_per_jam(db, mesin, jam=24):
    """Availability dan Quality Rate per jam untuk `jam` jam terakhir, berakhir pada DATA TERAKHIR yang ada (sama seperti kartu KPI).
    Hanya dari data mentah (machine_signals): ringkasan harian tidak punya rincian per jam. Jam tanpa data -> nilai None.
    -> {\"dari\", \"sampai\", \"titik\": [{\"waktu\", \"availability\", \"quality_rate\"}]}"""
    ids = [m["machine_id"] for m in mesin]
    now = datetime.now(timezone.utc)
    terakhir = []
    if ids:
        q = ",".join("?" * len(ids))
        v = db.execute(f"SELECT MAX(recorded_at) FROM machine_signals WHERE machine_id IN ({q}) AND recorded_at <= ?", (*ids, _iso(now + timedelta(minutes=5)))).fetchone()[0]
        if v:
            terakhir.append(_dt(v))
    selesai = max(terakhir) if terakhir else now
    akhir_jam = selesai.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)    # jam terakhir ikut dihitung penuh
    mulai = akhir_jam - timedelta(hours=jam)
    jam_list = [mulai + timedelta(hours=k) for k in range(jam)]
    kunci = lambda d: d.replace(minute=0, second=0, microsecond=0)
    per_a, per_q = {}, {}
    for r in _baris_execution(db, ids, mulai, akhir_jam):
        p = per_a.setdefault(kunci(_dt(r["recorded_at"])), [0, 0])
        p[0] += 1
        p[1] += 1 if r["value_text"] == "STOPPED" else 0
    for i in ids:
        for w, t, g in _kenaikan(db, i, mulai, akhir_jam):
            p = per_q.setdefault(kunci(_dt(w)), [0.0, 0.0])
            p[0] += t
            p[1] += g
    titik = [{"waktu": _iso(h), "availability": _avail_nilai(per_a.get(h)),
              "quality_rate": round(per_q[h][1] / per_q[h][0] * 100, 2) if h in per_q and per_q[h][0] > 0 else None} for h in jam_list]
    return {"dari": _iso(mulai), "sampai": _iso(akhir_jam), "jam": jam, "titik": titik}