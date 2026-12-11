"""
Feature engineering (kotak D1-D7 di flowchart): FEATURE_CATALOG, XML_FEATURES, SYNTHETIC_FEATURES.

Pemakaian (setelah generator_historis.py):
  python bangun_fitur.py
  python bangun_fitur.py --db dataset.db --mesin CMM1

Yang DIBACA (tidak diubah): synthetic_signals, scenario_log, generator_run, signal_catalog, machines, xml_observations.
Yang DITULIS (dibuat ulang tiap dijalankan, untuk mesin yang dipilih):
  feature_catalog     : definisi fitur (origin REAL / DERIVED / SYNTHETIC, rumus, satuan, status)
  synthetic_features  : fitur per jendela waktu dari sinyal dummy
  xml_features        : fitur dari XML asli (hanya satu pengamatan per data item)
  feature_baselines   : baseline tetap pasca kalibrasi (untuk z-score), supaya angkanya bisa dilacak
  feature_params, feature_run

Aturan yang dipakai:
  - Jendela: 4 jam, tidak tumpang tindih, sejajar jam operasi (WIB 07-11, 11-15, 15-19, 19-23; di database tertulis UTC).
  - Fitur dasar tiap sinyal angka: mean, std, min, max, trend (kemiringan per jam). Tambahan untuk getaran dan jitter: RMS dan peak-to-peak.
  - Baseline tetap: rata-rata dan simpangan baku dari 7 hari pertama setelah tiap kalibrasi, dihitung terpisah per mode kerja
    (AUTOMATIC / MANUAL; kalau data MANUAL kurang dari 30 interval, dipakai baseline gabungan). Interval STOPPED tidak ikut.
    z-score = (mean jendela - baseline mode dominan jendela) / simpangan baku baseline, lalu dihaluskan (EWMA alpha 0.3,
    mulai ulang tiap kalibrasi). Untuk laju karakteristik tidak lolos dipakai simpangan binomial.
  - Fitur hanya dihitung dari sinyal dan jadwal kalibrasi. scenario_log TIDAK dipakai untuk menghitung nilai fitur;
    kolom scenario_id di synthetic_features hanya penelusur asal (jangan dipakai sebagai fitur model).
  - Jendela dengan data kurang dari 3 interval untuk suatu sinyal: fitur sinyal itu tidak dibuat (tidak diisi nol).
  - Tanpa kebocoran waktu (fitur-1.1): baseline dari 7 hari pertama baru dipakai untuk jendela yang MULAI setelah 7 hari itu selesai.
    Jendela yang mulai di dalam 7 hari itu (termasuk yang melintasi batasnya) memakai nilai normal referensi dari signal_catalog,
    karena baseline dari data hari ke-1 sampai ke-7 belum lengkap pada saat itu. Sebelumnya (fitur-1.0) jendela di 7 hari itu
    memakai baseline yang dihitung dari data sesudahnya. Nilai z-score pada periode itu sekarang berarti "selisih dari nilai normal
    referensi", bukan "selisih dari baseline mesin ini". EWMA tidak direset saat peralihan baseline (alpha 0.3, pengaruhnya cepat hilang).
  - Penjaga kontaminasi: kalau baseline 7 hari menyimpang lebih dari 3 simpangan baku dari nilai normal referensi (signal_catalog),
    mesin kemungkinan sudah menurun di masa itu dan baseline diganti nilai referensi; statusnya tercatat di feature_baselines.status.
Catatan jujur: nilai referensi berasal dari parameter generator; di mesin nyata mutu referensi menentukan mutu z-score.
"""
import argparse
import math
import os
import sqlite3
import sys
from datetime import datetime, timedelta

VERSION = "fitur-1.1"
FMT = "%Y-%m-%dT%H:%M:%SZ"
P = {"window_hours": 4, "baseline_days": 7, "ewma_alpha": 0.3, "min_n": 3, "min_baseline_n": 30, "probe_ffill_days": 3,
     "baseline_max_shift_sd": 3}

ENV = ("room_temp_c", "room_humidity_pct", "air_pressure_mpa", "dew_point_c")
NOISE = ("vibration_rms", "pos_jitter_um", "pos_jitter_x_um", "pos_jitter_z_um")
MEASURE = ("cycle_time_ratio", "hole_spacing_err_um", "radius_err_um", "angle_err_arcmin")
PATH = ("path_position", "path_position_x", "path_position_y", "path_position_z")
Z_SIGNALS = ENV + NOISE + MEASURE

SCHEMA = """
DROP TABLE IF EXISTS feature_params;
CREATE TABLE feature_params (parameter TEXT PRIMARY KEY, value REAL NOT NULL, notes TEXT);
CREATE TABLE IF NOT EXISTS feature_catalog (
    feature_name TEXT PRIMARY KEY,
    origin TEXT NOT NULL CHECK (origin IN ('REAL','DERIVED','SYNTHETIC')),
    synthetic_group TEXT CHECK (synthetic_group IN ('xml_like','sensor_tambahan') OR synthetic_group IS NULL),
    unit TEXT,
    source_data_item_id TEXT,
    formula TEXT NOT NULL,
    applies_to TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('dihitung','tidak_bisa_dihitung')),
    notes TEXT
);
CREATE TABLE IF NOT EXISTS synthetic_features (
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    window_start_utc TEXT NOT NULL,
    window_end_utc TEXT NOT NULL,
    feature_name TEXT NOT NULL REFERENCES feature_catalog(feature_name),
    feature_value REAL NOT NULL,
    scenario_id TEXT REFERENCES scenario_log(scenario_id),
    source_provenance TEXT NOT NULL,
    PRIMARY KEY (machine_id, window_start_utc, feature_name)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS xml_features (
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    timestamp_utc TEXT NOT NULL,
    feature_name TEXT NOT NULL REFERENCES feature_catalog(feature_name),
    feature_value REAL NOT NULL,
    source_observation_id INTEGER NOT NULL REFERENCES xml_observations(observation_id),
    PRIMARY KEY (machine_id, feature_name, source_observation_id)
);
CREATE TABLE IF NOT EXISTS feature_baselines (
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    epoch_start_utc TEXT NOT NULL,
    mode TEXT NOT NULL,
    signal_name TEXT NOT NULL,
    n INTEGER NOT NULL, mean REAL NOT NULL, sd REAL NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('dari_data','diganti_referensi')),
    PRIMARY KEY (machine_id, epoch_start_utc, mode, signal_name)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS feature_run (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, version TEXT, machine_id TEXT,
    n_windows INTEGER, n_features INTEGER, generator_version TEXT, generator_seed INTEGER, notes TEXT
);
"""


def pt(s):
    return datetime.strptime(s, FMT)


def fs(t):
    return t.strftime(FMT)


def basic(vals, times):
    """mean, std (n-1), min, max, rms, p2p, slope per jam."""
    n = len(vals)
    m = sum(vals) / n
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / (n - 1)) if n > 1 else 0.0
    tm = sum(times) / n
    den = sum((t - tm) ** 2 for t in times)
    slope = sum((t - tm) * (v - m) for t, v in zip(times, vals)) / den if den > 0 else 0.0
    return dict(mean=m, std=sd, min=min(vals), max=max(vals), rms=math.sqrt(sum(v * v for v in vals) / n),
                p2p=max(vals) - min(vals), trend=slope)


class Registry:
    def __init__(self):
        self.d = {}

    def add(self, name, origin, group, unit, src, formula, mtype, status="dihitung", notes=""):
        e = self.d.setdefault(name, dict(origin=origin, group=group, unit=unit, src=src, formula=formula, types=set(), status=status, notes=notes))
        e["types"].add(mtype)

    def rows(self):
        for k, e in sorted(self.d.items()):
            yield (k, e["origin"], e["group"], e["unit"], e["src"], e["formula"], ", ".join(sorted(e["types"])), e["status"], e["notes"])


def build_synthetic(con, mid, mtype, sigs, reg, out_rows, base_rows, run, ng_ref=None):
    # --- muat semua interval mesin ini
    iv, cur_t, cur = [], None, None
    for ts, name, vn, vt, sid in con.execute(
            "SELECT timestamp_utc, signal_name, value_num, value_text, scenario_id FROM synthetic_signals WHERE machine_id=? ORDER BY timestamp_utc", (mid,)):
        if ts != cur_t:
            cur_t = ts
            cur = {"t": pt(ts), "v": {}, "sid": None}
            iv.append(cur)
        if vn is None and vt == "UNAVAILABLE":
            continue                                   # nilai hilang: tidak dihitung sebagai nilai (interval tetap dihitung di window__n_intervals)
        cur["v"][name] = vn if vn is not None else vt
        if sid and cur["sid"] is None:
            cur["sid"] = sid
    if not iv:
        return 0, 0
    t0 = iv[0]["t"]
    cal_ends = [pt(r[0]) for r in con.execute("SELECT end_time_utc FROM scenario_log WHERE machine_id=? AND type='kalibrasi_terjadwal' ORDER BY end_time_utc", (mid,))]
    epoch_starts = [t0] + [c for c in cal_ends if c > t0]
    # epoch tiap interval (penunjuk bergerak)
    k = 0
    for it in iv:
        while k + 1 < len(epoch_starts) and epoch_starts[k + 1] <= it["t"]:
            k += 1
        it["ep"] = k
    # --- baseline: 7 hari pertama tiap epoch, per mode
    acc = {}                                           # (ep, mode, sig) -> [n, sum, sumsq]
    probe_vals = {}                                    # ep -> daftar nilai probe_qual (baseline harian)

    def addacc(key, v):
        a = acc.setdefault(key, [0, 0.0, 0.0])
        a[0] += 1
        a[1] += v
        a[2] += v * v
    bl_days = timedelta(days=P["baseline_days"])
    for it in iv:
        if it["t"] - epoch_starts[it["ep"]] >= bl_days or it["v"].get("execution") == "STOPPED":
            continue
        mode = it["v"].get("controller_mode", "AUTOMATIC")
        for s in Z_SIGNALS:
            v = it["v"].get(s)
            if isinstance(v, (int, float)):
                addacc((it["ep"], mode, s), v)
                addacc((it["ep"], "ALL", s), v)
        ca, cb = it["v"].get("characteristics_all"), it["v"].get("characteristics_bad")
        if isinstance(ca, (int, float)) and ca > 0:
            for md in (mode, "ALL"):
                addacc((it["ep"], md, "_n_all"), ca)
                addacc((it["ep"], md, "_n_bad"), cb or 0)
        pq = it["v"].get("probe_qual_error_um")
        if isinstance(pq, (int, float)):
            addacc((it["ep"], "ALL", "probe_qual_error_um"), pq)

    def msd(a):
        n, s1, s2 = a
        m = s1 / n
        return n, m, (math.sqrt(max(s2 / n - m * m, 0.0) * n / (n - 1)) if n > 1 else 0.0)

    ref = {s["signal_name"]: (s["normal_mean"], s["normal_sd"]) for s in sigs if s["normal_mean"] is not None and s["normal_sd"]}

    def resolve(sig, n, m, sd):
        """Baseline dari data 7 hari pertama setelah kalibrasi. Kalau menyimpang lebih dari 3 sd dari nilai normal referensi
        (signal_catalog: pengganti spesifikasi teknis / nilai commissioning), mesin kemungkinan sudah menurun di masa itu,
        jadi dipakai nilai referensi. Hasil: (n, mean, sd, status)."""
        if sig in ref:
            rm, rsd = ref[sig]
            if abs(m - rm) > P["baseline_max_shift_sd"] * rsd:
                return n, rm, rsd, "diganti_referensi"
        return n, m, sd, "dari_data"

    def base(ep, mode, sig, early=False):
        """(n, mean, sd, status) baseline mode kerja; kalau datanya kurang dipakai baseline gabungan (mode ALL), lalu referensi.
        early=True: jendela mulai di dalam 7 hari baseline, jadi hanya nilai normal referensi yang boleh dipakai (tanpa data masa depan)."""
        if early:
            return (0, ref[sig][0], ref[sig][1], "referensi_awal") if sig in ref else None
        need = 3 if sig == "probe_qual_error_um" else P["min_baseline_n"]
        a = acc.get((ep, mode, sig))
        if not a or a[0] < need:
            a = acc.get((ep, "ALL", sig))
        if a and a[0] >= need:
            return resolve(sig, *msd(a))
        if sig in ref:
            return 0, ref[sig][0], ref[sig][1], "diganti_referensi"
        return None

    def rate_base(ep, mode, early=False):
        if early:
            return ng_ref if ng_ref and 0 < ng_ref < 1 else None
        for md in (mode, "ALL"):
            na, nb = acc.get((ep, md, "_n_all")), acc.get((ep, md, "_n_bad"))
            if na and na[0] >= P["min_baseline_n"] and na[1] > 0:
                p = nb[1] / na[1]
                if ng_ref and 0 < ng_ref < 1 and abs(p - ng_ref) > 6 * math.sqrt(ng_ref * (1 - ng_ref) / na[1]):
                    return ng_ref                   # laju tidak lolos di masa baseline jauh di atas normal: pakai referensi
                return p
        return ng_ref if ng_ref and 0 < ng_ref < 1 else None
    for (ep, mode, sig), a in sorted(acc.items()):
        need = 3 if sig == "probe_qual_error_um" else P["min_baseline_n"]
        if sig.startswith("_") or a[0] < need:
            continue
        n, m, sd, status = resolve(sig, *msd(a))
        base_rows.append((mid, fs(epoch_starts[ep]), mode, sig, n, m, sd, status))

    # --- jendela 4 jam
    W = timedelta(hours=P["window_hours"])
    wins, key_of = {}, lambda t: (t.replace(minute=0, second=0, microsecond=0) - timedelta(hours=t.hour % P["window_hours"]))
    for it in iv:
        wins.setdefault(key_of(it["t"]), []).append(it)
    alpha = P["ewma_alpha"]
    smooth, last_ep, probe_last = {}, None, (None, None)
    nfeat = 0
    prov = {"xml_like": "sintetik:xml_like", "sensor_tambahan": "sintetik:sensor_tambahan"}
    origin_of = {s["signal_name"]: s["origin"] for s in sigs}
    gsrc = lambda sn: "sensor_tambahan" if origin_of.get(sn) == "sensor_tambahan" else "xml_like"
    xml_id = {s["signal_name"]: s["xml_data_item_id"] for s in sigs}
    unit_of = {s["signal_name"]: s["unit"] for s in sigs}
    present = {s["signal_name"] for s in sigs}

    for ws in sorted(wins):
        items = wins[ws]
        we = ws + W
        ep = items[-1]["ep"]
        early = ws < epoch_starts[ep] + bl_days            # baseline 7 hari belum selesai saat jendela ini mulai: pakai referensi
        if ep != last_ep:
            smooth, last_ep = {}, ep
        sid_count = {}
        for it in items:
            if it["sid"]:
                sid_count[it["sid"]] = sid_count.get(it["sid"], 0) + 1
        sid = max(sid_count, key=sid_count.get) if sid_count else None
        modes = [it["v"].get("controller_mode") for it in items if it["v"].get("controller_mode")]
        mode = "MANUAL" if modes and modes.count("MANUAL") > len(modes) / 2 else "AUTOMATIC"
        feats = []                                     # (nama, nilai, group)

        def put(name, value, group, unit, src, formula):
            if value is None or (isinstance(value, float) and (math.isnan(value) or math.isinf(value))):
                return
            reg.add(name, "SYNTHETIC", group, unit, src, formula, mtype)
            feats.append((name, float(value), group))
        for s in sorted(present):
            if s in ENV or s in NOISE or s in MEASURE or s in PATH:
                pts = [((it["t"] - ws).total_seconds() / 3600, it["v"][s]) for it in items if isinstance(it["v"].get(s), (int, float))]
                if len(pts) < P["min_n"]:
                    continue
                times, vals = [a for a, _ in pts], [b for _, b in pts]
                st = basic(vals, times)
                g, u, src = gsrc(s), unit_of[s], xml_id.get(s)
                names = ["mean", "std"] if s in PATH else ["mean", "std", "min", "max", "trend"] + (["rms", "p2p"] if s in NOISE else [])
                for nm in names:
                    unit = u + "/jam" if nm == "trend" and u else u
                    put(f"{s}__{nm}", st[nm], g, unit, src, {
                        "mean": f"rata-rata {s} dalam jendela", "std": f"simpangan baku sampel {s} dalam jendela", "min": f"minimum {s}",
                        "max": f"maksimum {s}", "trend": f"kemiringan regresi linear {s} terhadap jam dalam jendela",
                        "rms": f"akar rata-rata kuadrat {s}", "p2p": f"maksimum - minimum {s}"}[nm])
                if s in Z_SIGNALS:
                    b = base(ep, mode, s, early)
                    if b and b[2] > 0:
                        z = (st["mean"] - b[1]) / b[2]
                        smooth[s] = z if s not in smooth else alpha * z + (1 - alpha) * smooth[s]
                        put(f"{s}__z_smooth", smooth[s], g, "sd baseline", src,
                            f"EWMA(alpha={alpha}) dari (mean {s} - baseline mode kerja) / sd baseline; baseline = 7 hari pertama setelah kalibrasi; jendela yang mulai di dalam 7 hari itu memakai nilai normal referensi")
        # karakteristik
        ca = [it["v"].get("characteristics_all") for it in items if isinstance(it["v"].get("characteristics_all"), (int, float))]
        cb = [it["v"].get("characteristics_bad") for it in items if isinstance(it["v"].get("characteristics_bad"), (int, float))]
        if len(ca) >= P["min_n"]:
            sa, sb = sum(ca), sum(cb)
            put("characteristics_all__sum", sa, "xml_like", "hitungan", "CharacteristicsAll", "jumlah characteristics_all dalam jendela")
            put("characteristics_bad__sum", sb, "xml_like", "hitungan", "CharacteristicsOutOfTolerance", "jumlah characteristics_bad dalam jendela")
            if sa > 0:
                put("characteristics_bad__rate", sb / sa, "xml_like", "pecahan", "CharacteristicsOutOfTolerance", "jumlah characteristics_bad / jumlah characteristics_all")
                p0 = rate_base(ep, mode, early)
                if p0 is not None:
                    if 0 < p0 < 1:
                        z = (sb / sa - p0) / math.sqrt(p0 * (1 - p0) / sa)
                        smooth["_bad"] = z if "_bad" not in smooth else alpha * z + (1 - alpha) * smooth["_bad"]
                        put("characteristics_bad__rate_z_smooth", smooth["_bad"], "xml_like", "sd binomial", "CharacteristicsOutOfTolerance",
                            f"EWMA(alpha={alpha}) dari (laju tidak lolos jendela - laju baseline) / sqrt(p0(1-p0)/jumlah karakteristik); jendela di dalam 7 hari pertama setelah kalibrasi memakai laju normal referensi")
        # status
        ex = [it["v"].get("execution") for it in items if it["v"].get("execution")]
        if ex:
            for lab in ("ACTIVE", "READY", "STOPPED"):
                put(f"execution__frac_{lab.lower()}", ex.count(lab) / len(ex), "xml_like", "pecahan", "MachineState", f"pecahan interval dengan execution={lab}")
        if modes:
            put("controller_mode__frac_manual", modes.count("MANUAL") / len(modes), "xml_like", "pecahan", "ControllerMode", "pecahan interval dengan controller_mode=MANUAL")
        errs = [it["v"].get("error_text") for it in items if it["v"].get("error_text") is not None]
        if errs:
            put("error_text__n_error", sum(1 for e in errs if e), "xml_like" if gsrc("error_text") == "xml_like" else "sensor_tambahan", "hitungan",
                xml_id.get("error_text"), "jumlah interval dengan error_text tidak kosong")
        st_tr = [it["v"].get("stylus_travel_m") for it in items if isinstance(it["v"].get("stylus_travel_m"), (int, float))]
        if len(st_tr) >= 2:
            put("stylus_travel_m__delta", st_tr[-1] - st_tr[0], "sensor_tambahan", "m", None, "stylus_travel_m interval terakhir - pertama dalam jendela (negatif = direset: kalibrasi, ganti stylus, atau penghitung mulai ulang)")
            put("stylus_travel_m__last", st_tr[-1], "sensor_tambahan", "m", None, "stylus_travel_m interval terakhir dalam jendela")
        # kualifikasi probe: nilai terakhir yang diketahui (maksimal 3 hari)
        if "probe_qual_error_um" in present:
            vals = [(it["t"], it["v"]["probe_qual_error_um"]) for it in items if isinstance(it["v"].get("probe_qual_error_um"), (int, float))]
            if vals:
                probe_last = vals[-1]
            if probe_last[0] is not None and we - probe_last[0] <= timedelta(days=P["probe_ffill_days"]):
                put("probe_qual_error_um__last", probe_last[1], "sensor_tambahan", unit_of["probe_qual_error_um"], None,
                    "nilai kualifikasi probe terakhir yang diketahui (diteruskan maksimal 3 hari)")
                b = base(ep, "ALL", "probe_qual_error_um", early)
                if b and b[2] > 0:
                    put("probe_qual_error_um__z_last", (probe_last[1] - b[1]) / b[2], "sensor_tambahan", "sd baseline", None,
                        "(nilai kualifikasi probe terakhir - baseline) / sd baseline; baseline = 7 hari pertama setelah kalibrasi (nilai normal referensi untuk jendela di dalam 7 hari itu)")
        # waktu sejak kalibrasi
        if ep > 0:
            put("days_since_calibration", (we - epoch_starts[ep]).total_seconds() / 86400, "xml_like", "hari", None,
                "hari dari akhir kalibrasi terjadwal terakhir sampai akhir jendela (kosong sebelum kalibrasi pertama di data)")
        put("window__n_intervals", len(items), "xml_like", "hitungan", None, "jumlah interval 10 menit yang ada dalam jendela")
        for name, value, g in feats:
            out_rows.append((mid, fs(ws), fs(we), name, value, sid, prov[g]))
        nfeat += len(feats)
    return len(wins), nfeat


def build_xml(con, mid, mtype, reg, out_rows):
    obs = {r[0]: r[1:] for r in con.execute(
        "SELECT data_item_id, observation_id, timestamp_utc, value_raw, value_status FROM xml_observations WHERE machine_id=?", (mid,))}

    def num(item):
        o = obs.get(item)
        if not o or o[3] != "ok":
            return None
        try:
            return o[0], o[1], float(o[2])
        except ValueError:
            return None
    n = 0

    def put(name, origin, unit, src, formula, oid, ts, val):
        nonlocal n
        reg.add(name, origin, None, unit, src, formula, mtype)
        out_rows.append((mid, ts, name, float(val), oid))
        n += 1
    for item, name, unit in (("CharacteristicsAll", "xml_characteristics_all", "hitungan"), ("CharacteristicsInTolerance", "xml_characteristics_good", "hitungan"),
                             ("CharacteristicsOutOfTolerance", "xml_characteristics_bad", "hitungan")):
        r = num(item)
        if r:
            put(name, "REAL", unit, item, f"nilai {item} apa adanya", r[0], r[1], r[2])
    for item, name, key in (("ControllerMode", "xml_controller_mode_manual", "MANUAL"), ("MachineState", "xml_machine_state_active", "ACTIVE")):
        o = obs.get(item)
        if o and o[3] == "ok":
            put(name, "REAL", "0/1", item, f"1 kalau {item} = {key}, selain itu 0", o[0], o[1], 1.0 if o[2] == key else 0.0)
    wp = obs.get("WORKOFFSET_XYZ_AXIS")
    if wp and wp[3] == "ok":
        parts = wp[2].split()
        axes = ["xml_path_position"] if len(parts) == 1 else ["xml_path_position_x", "xml_path_position_y", "xml_path_position_z"]
        for ax, v in zip(axes, parts):
            try:
                put(ax, "REAL", "mm", "WORKOFFSET_XYZ_AXIS", "nilai PathPosition apa adanya (format dan satuan masih dugaan)", wp[0], wp[1], float(v))
            except ValueError:
                pass
    st, en, ex = obs.get("StartMeasurementTime"), obs.get("EndMeasurementTime"), obs.get("ExpectedEndMeasurementTime")
    if st and en and ex and st[3] == en[3] == ex[3] == "ok":
        try:
            ts_, te_, tx_ = (datetime.strptime(o[2][:19], "%Y-%m-%dT%H:%M:%S") for o in (st, en, ex))
            if te_.year > 1970 and te_ > ts_ and tx_ > ts_:
                act, exp = (te_ - ts_).total_seconds(), (tx_ - ts_).total_seconds()
                put("xml_cycle_time_sec", "DERIVED", "detik", "EndMeasurementTime", "EndMeasurementTime - StartMeasurementTime", en[0], en[1], act)
                put("xml_cycle_time_expected_sec", "DERIVED", "detik", "ExpectedEndMeasurementTime", "ExpectedEndMeasurementTime - StartMeasurementTime", ex[0], ex[1], exp)
                put("xml_cycle_time_ratio", "DERIVED", "rasio", "EndMeasurementTime", "waktu ukur aktual / waktu ukur yang diperkirakan", en[0], en[1], act / exp)
        except ValueError:
            pass
    return n


def xml_unavailable(reg):
    for name, unit, src, formula, note, types in (
        ("xml_path_position_change", "mm", "WORKOFFSET_XYZ_AXIS", "selisih PathPosition antar pengamatan berurutan",
         "Perlu minimal dua pengamatan; XML yang ada hanya satu per data item", "CMM, Contour"),
        ("xml_part_count", "hitungan", "PartCount", "kenaikan PartCount antar pengamatan",
         "Data item PartCount tidak ada di XML CMM1 maupun Contour (yang ada MachinePartSerialNumber)", "CMM, Contour"),
        ("xml_status_duration_frequency", "detik, hitungan", "MachineState", "durasi dan frekuensi tiap status",
         "Perlu riwayat perubahan status (dari /sample Agent); XML yang ada hanya satu snapshot", "CMM, Contour"),
    ):
        reg.d[name] = dict(origin="DERIVED", group=None, unit=unit, src=src, formula=formula, types=set(types.split(", ")),
                           status="tidak_bisa_dihitung", notes=note)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    ap.add_argument("--mesin", nargs="*")
    a = ap.parse_args()
    con = sqlite3.connect(a.db)
    con.execute("PRAGMA foreign_keys=ON")
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    miss = [t for t in ("machines", "synthetic_signals", "scenario_log", "signal_catalog", "xml_observations", "generator_run") if t not in have]
    if miss:
        sys.exit(f"Tabel belum ada: {miss}. Jalankan generator_historis.py dulu.")
    machines = con.execute("SELECT machine_id, machine_type FROM machines ORDER BY machine_id").fetchall()
    if a.mesin:
        unk = set(a.mesin) - {m for m, _ in machines}
        if unk:
            sys.exit(f"Mesin tidak ada: {sorted(unk)}")
        machines = [(m, t) for m, t in machines if m in set(a.mesin)]
    kolom = [r[1] for r in con.execute("PRAGMA table_info(feature_baselines)")]
    if kolom and kolom != ["machine_id", "epoch_start_utc", "mode", "signal_name", "n", "mean", "sd", "status"]:
        con.execute("DROP TABLE feature_baselines")   # versi tabel berbeda: dibuat ulang, isinya turunan dan dihitung ulang di bawah
        print("  catatan: feature_baselines versi lama dibuat ulang. Jalankan tanpa --mesin supaya semua mesin terisi.")
    con.executescript(SCHEMA)
    for k, v in P.items():
        con.execute("INSERT INTO feature_params VALUES (?,?,?)", (k, v, "tingkat bukti E (rancangan)"))
    reg = Registry()
    cols = ["signal_name", "origin", "unit", "xml_data_item_id", "normal_mean", "normal_sd"]
    for mid, mt in machines:
        sigs = [dict(zip(cols, r)) for r in con.execute(f"SELECT {','.join(cols)} FROM signal_catalog WHERE machine_type=?", (mt,))]
        run = con.execute("SELECT version, seed FROM generator_run WHERE machine_id=? ORDER BY run_id DESC LIMIT 1", (mid,)).fetchone() or (None, None)
        out_s, out_x, base_rows = [], [], []
        ng = con.execute("SELECT value FROM generator_config WHERE machine_id=? AND key='ng_rate_normal'", (mid,)).fetchone()
        n_win, n_feat = build_synthetic(con, mid, mt, sigs, reg, out_s, base_rows, run, float(ng[0]) if ng else None)
        n_x = build_xml(con, mid, mt, reg, out_x)
        # hapus hasil lama, lalu tulis (katalog ditulis dulu agar FK terpenuhi)
        for t in ("synthetic_features", "xml_features", "feature_baselines"):
            con.execute(f"DELETE FROM {t} WHERE machine_id=?", (mid,))
        xml_unavailable(reg)
        for r in reg.rows():                    # gabungkan applies_to dengan yang sudah ada (kalau hanya satu mesin dijalankan)
            old = con.execute("SELECT applies_to FROM feature_catalog WHERE feature_name=?", (r[0],)).fetchone()
            types = sorted(set(r[6].split(", ")) | (set(old[0].split(", ")) if old else set()))
            con.execute("""INSERT INTO feature_catalog VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(feature_name) DO UPDATE SET
                           origin=excluded.origin, synthetic_group=excluded.synthetic_group, unit=excluded.unit, source_data_item_id=excluded.source_data_item_id,
                           formula=excluded.formula, applies_to=excluded.applies_to, status=excluded.status, notes=excluded.notes""",
                        r[:6] + (", ".join(types),) + r[7:])
        con.executemany("INSERT INTO synthetic_features VALUES (?,?,?,?,?,?,?)", out_s)
        con.executemany("INSERT INTO xml_features VALUES (?,?,?,?,?)", out_x)
        con.executemany("INSERT INTO feature_baselines VALUES (?,?,?,?,?,?,?,?)", base_rows)
        con.execute("INSERT INTO feature_run (started_at, version, machine_id, n_windows, n_features, generator_version, generator_seed, notes) VALUES (?,?,?,?,?,?,?,?)",
                    (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), VERSION, mid, n_win, n_feat, run[0], run[1], ""))
        con.commit()
        print(f"{mid}: {n_win} jendela, {n_feat} nilai fitur sintetik, {n_x} fitur XML, {len(base_rows)} baris baseline")
    # tampilan aman untuk membangun dataset pelatihan: tanpa scenario_id (penelusur asal = sama dengan label)
    con.executescript("""
        DROP VIEW IF EXISTS v_sinyal_tanpa_label;
        CREATE VIEW v_sinyal_tanpa_label AS
            SELECT machine_id, timestamp_utc, signal_name, value_num, value_text, unit, data_source FROM synthetic_signals;
        DROP VIEW IF EXISTS v_fitur_tanpa_label;
        CREATE VIEW v_fitur_tanpa_label AS
            SELECT machine_id, window_start_utc, window_end_utc, feature_name, feature_value FROM synthetic_features;
    """)
    n_cat = con.execute("SELECT COUNT(*), SUM(status='tidak_bisa_dihitung') FROM feature_catalog").fetchone()
    print(f"feature_catalog: {n_cat[0]} fitur ({n_cat[1]} belum bisa dihitung, alasannya ada di kolom notes)")
    con.close()


if __name__ == "__main__":
    main()