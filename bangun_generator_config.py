"""
Tahap 3 alur (C1 dan C2): konfigurasi generator dan cetakan skenario dinamis.
Membuat tabel: signal_catalog, scenario_templates, cause_mix, generator_config di dataset.db.

Pemakaian:
  python bangun_generator_config.py --db dataset.db

Urutan menjalankan: bangun_fondasi.py -> parse_xml.py -> bangun_generator_config.py
Aman dijalankan berulang (empat tabel dibuat ulang penuh dalam satu transaksi; gagal = batal).

Prinsip: arah dan jenis sinyal yang bergerak berasal dari riset (tingkat bukti B/C/D mengikuti kelompok penyebab).
Bentuk perubahan, lama, dan besar efek adalah rancangan (tingkat bukti E) dan harus divalidasi tim maintenance.
Nilai yang berasal dari XML asli (posisi dasar) diberi tingkat bukti A.
"""
import argparse
import json
import re
import sqlite3
import sys

SCHEMA = """
DROP TABLE IF EXISTS cause_mix;
DROP TABLE IF EXISTS scenario_templates;
DROP TABLE IF EXISTS generator_config;
DROP TABLE IF EXISTS signal_catalog;
CREATE TABLE signal_catalog (
    signal_id INTEGER PRIMARY KEY,
    machine_type TEXT NOT NULL CHECK (machine_type IN ('CMM','Contour')),
    signal_name TEXT NOT NULL,
    origin TEXT NOT NULL CHECK (origin IN ('mirip_xml','turunan_xml','sensor_tambahan')),
    unit TEXT,
    value_kind TEXT NOT NULL CHECK (value_kind IN ('number','text')),
    normal_mean REAL, normal_sd REAL, valid_min REAL, valid_max REAL,
    allowed_values TEXT,
    xml_data_item_id TEXT,
    evidence_level TEXT NOT NULL REFERENCES evidence_levels(evidence_level),
    source TEXT, notes TEXT,
    UNIQUE (machine_type, signal_name)
);
CREATE TABLE scenario_templates (
    template_id INTEGER PRIMARY KEY,
    cause_group_id INTEGER NOT NULL REFERENCES cause_groups(cause_group_id),
    variant TEXT NOT NULL,
    machine_type TEXT NOT NULL CHECK (machine_type IN ('CMM','Contour')),
    shape TEXT NOT NULL CHECK (shape IN ('bertahap','berkala','mendadak','bertahap_pulih_sendiri','bukit')),
    lead_days_min REAL NOT NULL, lead_days_max REAL NOT NULL,
    abrupt_share REAL NOT NULL CHECK (abrupt_share BETWEEN 0 AND 1),
    has_stop_phase INTEGER NOT NULL CHECK (has_stop_phase IN (0,1)),
    downtime_hours_min REAL, downtime_hours_max REAL,
    recovery_hours_min REAL NOT NULL, recovery_hours_max REAL NOT NULL,
    counts_as_failure INTEGER NOT NULL CHECK (counts_as_failure IN (0,1)),
    label_condition TEXT NOT NULL CHECK (label_condition IN ('menurun_berhenti','menurun_pulih','non_mekanis','alarm_palsu')),
    schedule_linked INTEGER NOT NULL DEFAULT 0 CHECK (schedule_linked IN (0,1)),
    peak_fraction_min REAL NOT NULL DEFAULT 1.0,
    peak_fraction_max REAL NOT NULL DEFAULT 1.0,
    at_stop_error_text TEXT,
    effects_json TEXT NOT NULL,
    assumption_ref TEXT,
    signals_evidence TEXT NOT NULL REFERENCES evidence_levels(evidence_level),
    shape_evidence TEXT NOT NULL REFERENCES evidence_levels(evidence_level),
    notes TEXT,
    UNIQUE (cause_group_id, variant, machine_type)
);
CREATE TABLE cause_mix (
    mix_id INTEGER PRIMARY KEY,
    machine_type TEXT NOT NULL CHECK (machine_type IN ('CMM','Contour')),
    cause_group_id INTEGER NOT NULL REFERENCES cause_groups(cause_group_id),
    variant TEXT NOT NULL,
    weight REAL NOT NULL CHECK (weight >= 0 AND weight <= 1),
    evidence_level TEXT NOT NULL REFERENCES evidence_levels(evidence_level),
    source TEXT
);
CREATE TABLE generator_config (
    config_id INTEGER PRIMARY KEY,
    machine_id TEXT,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    unit TEXT,
    evidence_level TEXT NOT NULL REFERENCES evidence_levels(evidence_level),
    source TEXT, notes TEXT
);
"""

# machine_type, name, origin, unit, kind, mean, sd, vmin, vmax, allowed, xml_id, level, source, notes
S = []
def sig(mt, name, origin, unit, kind, mean=None, sd=None, vmin=None, vmax=None, allowed=None, xml=None, lvl="E", src="rancangan", note=""):
    S.append((mt, name, origin, unit, kind, mean, sd, vmin, vmax, allowed, xml, lvl, src, note))

# ---- sinyal bersama (CMM dan Contour)
for mt in ("CMM", "Contour"):
    sig(mt, "characteristics_all", "mirip_xml", "hitungan", "number", 20, 8, 0, None, xml="CharacteristicsAll",
        note="Jumlah karakteristik diukur per interval 10 menit (arti angka di XML belum pasti; nilai di file = 0)")
    sig(mt, "characteristics_good", "mirip_xml", "hitungan", "number", None, None, 0, None, xml="CharacteristicsInTolerance",
        note="= characteristics_all - characteristics_bad")
    sig(mt, "characteristics_bad", "mirip_xml", "hitungan", "number", None, None, 0, None, xml="CharacteristicsOutOfTolerance",
        note="Binomial(characteristics_all, ng_rate); ng_rate normal ada di generator_config")
    sig(mt, "controller_mode", "mirip_xml", "", "text", allowed="AUTOMATIC,MANUAL", xml="ControllerMode",
        note="XML asli bernilai MANUAL; AUTOMATIC ditambahkan (nilai standar MTConnect)")
    sig(mt, "execution", "mirip_xml", "", "text", allowed="READY,ACTIVE,STOPPED,UNAVAILABLE", xml="MachineState",
        note="XML asli bernilai READY; nilai lain subset standar MTConnect")
    sig(mt, "vibration_rms", "sensor_tambahan", "satuan relatif", "number", 0.30, 0.045, 0, None,
        note="Tidak ada di XML asli; satuan relatif")
    sig(mt, "room_temp_c", "sensor_tambahan", "C", "number", 23.0, 0.4, None, None, lvl="C", src="brosur Crysta-Apex V (rentang 16-26)",
        note="Rentang kerja 16-26; pola harian dan musiman dibuat generator")
    sig(mt, "room_humidity_pct", "sensor_tambahan", "persen", "number", 49.0, 3.0, 0, 100, lvl="D", src="VDI 2627 (30-60 umum)",
        note="Rentang normal dummy 40-58")
    if mt == "CMM":
        sig(mt, "error_text", "mirip_xml", "", "text", allowed=",FATAL ERROR,COLLISION DETECT,CONNECTION LOST", xml="ErrorText", lvl="B",
            src="catatan perbaikan CMM1", note="Di XML asli bernilai UNAVAILABLE; teks pesan diambil dari catatan (fatal error, collision detect, office logout)")
    else:
        sig(mt, "error_text", "sensor_tambahan", "", "text", allowed=",FATAL ERROR,COLLISION DETECT,CONNECTION LOST",
            note="XML Contour tidak punya data item ErrorText; pesan ditambahkan mengikuti pola catatan perbaikan CMM1")
# jarak tempuh stylus (flowchart C1: "Sinyal baru: tekanan udara, jarak tempuh stylus"): kumulatif sejak ganti stylus atau kalibrasi stylus
for mt in ("CMM", "Contour"):
    sig(mt, "stylus_travel_m", "sensor_tambahan", "m", "number", None, None, 0, None,
        note="Kumulatif jarak tempuh ujung stylus; bertambah sebanding characteristics_all; kembali 0 saat ganti stylus atau kalibrasi stylus. "
             "Dasar: keausan stylus bergantung jumlah ukur (paten Mitutoyo)")
# ---- khusus CMM
sig("CMM", "path_position", "mirip_xml", "mm", "number", 428.81, 50.0, None, None, xml="WORKOFFSET_XYZ_AXIS", lvl="E", src="CMM1.xml (satu sampel)",
    note="Nilai teramati 428.81 adalah bukti A (lihat assumptions), tapi sebaran normalnya (mean dan sd) hanya digeneralisasi dari satu angka, jadi tingkat E. "
         "sd tebakan; nilai bergantung program ukur dan bukan indikator kesehatan")
sig("CMM", "pos_jitter_um", "sensor_tambahan", "um", "number", 0.9, 0.15, 0, None,
    note="Sintetis. Tidak bisa dihitung dari PathPosition (selisih posisi berurutan mencerminkan gerakan probe, bukan noise sumbu); butuh uji repeatabilitas atau sensor khusus")
# titik pusat diambil dari satu sampel nyata (CMM1.xml): 4.38. Nilai di bawah ini hanya cadangan; main() menimpanya dari assumptions
sig("CMM", "cycle_time_ratio", "turunan_xml", "rasio", "number", 4.38, 1.5, 1.0, None, lvl="E", src="CMM1.xml (satu sampel)",
    note="Durasi ukur aktual dibanding perkiraan (End-Start vs ExpectedEnd-Start). Nilai teramati 4.38 adalah bukti A (lihat assumptions), "
         "tapi sebagai nilai normal hanya satu sampel dan bisa mengandung jeda operator, jadi tingkat E. sd tebakan lebar")
sig("CMM", "air_pressure_mpa", "sensor_tambahan", "MPa", "number", 0.400, 0.004, 0, None, lvl="D",
    src="spesifikasi Crysta-Apex S (seri saudara)", note="Nominal dari seri saudara; noise tebakan")
sig("CMM", "dew_point_c", "sensor_tambahan", "C", "number", 1.0, 0.5, None, None, lvl="D",
    src="pengering udara CMM dan kelas ISO 8573-1", note="Batas normal <= 3")
sig("CMM", "probe_qual_error_um", "sensor_tambahan", "um", "number", 0.40, 0.04, 0, None,
    note="Error bentuk saat kualifikasi probe")
# ---- khusus Contour
for ax, mean in (("x", 8.43), ("y", 29.50), ("z", 140.26)):
    sig("Contour", f"path_position_{ax}", "mirip_xml", "mm", "number", mean, 20.0, None, None, xml="WORKOFFSET_XYZ_AXIS", lvl="E",
        src="Contour.xml (satu sampel)", note="Nilai teramati dari XML adalah bukti A, tapi sebaran normalnya digeneralisasi dari satu sampel (tiga angka X Y Z), jadi tingkat E; sd tebakan")
sig("Contour", "pos_jitter_x_um", "sensor_tambahan", "um", "number", 0.9, 0.15, 0, None,
    note="Sintetis, sumbu X. Tidak bisa dihitung dari PathPosition (lihat catatan CMM)")
sig("Contour", "pos_jitter_z_um", "sensor_tambahan", "um", "number", 0.9, 0.15, 0, None,
    note="Sintetis, sumbu Z. Tidak bisa dihitung dari PathPosition (lihat catatan CMM)")
sig("Contour", "hole_spacing_err_um", "sensor_tambahan", "um", "number", 1.5, 0.2, 0, None, lvl="C",
    src="toleransi X1 katalog SV-C4500 (2.8 um pada L=100 mm)", note="Normal sekitar separuh toleransi")
sig("Contour", "radius_err_um", "sensor_tambahan", "um", "number", 0.8, 0.1, 0, None, note="Error radius hasil ukur")
sig("Contour", "angle_err_arcmin", "sensor_tambahan", "menit busur", "number", 0.5, 0.08, 0, None, note="Error sudut hasil ukur")

# ---- cetakan skenario
# effect: ramp (naik pelan), burst (lonjakan acak makin sering), spike (lonjakan mendadak), drift (bergeser, tanda acak),
#         ramp_rate (menambah peluang NG), ramp_share (menambah porsi MANUAL), set_text (mengisi teks)
def E(signal, effect, lo=None, hi=None, **kw):
    d = {"signal": signal, "effect": effect}
    if lo is not None: d["min"], d["max"] = lo, hi
    d.update(kw)
    return d

T = []
def tpl(gid, variant, mt, shape, lead, abrupt, stop, down, rec, fail, cond, err, effects, ref, sig_lvl, note, linked=0, peak=(1.0, 1.0)):
    T.append(dict(gid=gid, variant=variant, mt=mt, shape=shape, lead=lead, abrupt=abrupt, stop=stop, down=down, rec=rec,
                  fail=fail, cond=cond, err=err, effects=effects, ref=ref, sig_lvl=sig_lvl, note=note, linked=linked, peak=peak))

MD = "menurun_berhenti"
tpl(1, "utama", "CMM", "berkala", (7, 14), 0.10, 1, (4, 24), (1, 2), 1, MD, "",
    [E("pos_jitter_um", "burst", 1.0, 3.0), E("vibration_rms", "burst", 0.15, 0.40), E("cycle_time_ratio", "ramp", 0.05, 0.10, relative=True)],
    "lead_axis_noise", "D", "Bantalan udara/rel kotor: gesekan tak merata. Dasar: literatur bantalan udara; catatan #9 (oli di sumbu Y)")
tpl(2, "utama", "CMM", "bertahap", (14, 30), 0.10, 1, (4, 24), (1, 2), 1, MD, "",
    [E("pos_jitter_um", "ramp", 0.5, 1.5), E("characteristics_bad", "ramp_rate", 0.02, 0.05)],
    None, "E", "Skala posisi kotor: pembacaan posisi memburuk pelan. Belum ada kejadian atau sumber langsung")
tpl(3, "utama", "CMM", "berkala", (2, 6), 0.35, 1, (2, 10), (1, 2), 1, MD, "FATAL ERROR",
    [E("air_pressure_mpa", "burst", -0.030, -0.010), E("dew_point_c", "ramp", 2.0, 5.0), E("vibration_rms", "burst", 0.2, 0.6)],
    "lead_fatal_error", "D", "Suplai udara bermasalah: tekanan jatuh dan embun naik sebelum berhenti")
tpl(4, "utama", "CMM", "bertahap", (3, 8), 0.15, 1, (1, 6), (1, 2), 1, MD, "",
    [E("vibration_rms", "ramp", 0.10, 0.20), E("controller_mode", "ramp_share", 0.15, 0.30)],
    None, "B", "Cover longgar atau screw lepas, tombol panel noise (catatan #2, #3, #4); kebanyakan berkembang pelan")
tpl(5, "utama", "CMM", "bertahap", (10, 21), 0.10, 1, (3, 8), (1, 2), 1, MD, "",
    [E("probe_qual_error_um", "ramp", 0.5, 1.1), E("characteristics_bad", "ramp_rate", 0.03, 0.07)],
    "lead_probe_stylus", "B", "Stylus aus atau modul probe lemah (catatan #9, #11)")
tpl(6, "utama", "CMM", "mendadak", (0, 0), 1.00, 1, (8, 48), (1, 2), 1, MD, "COLLISION DETECT",
    [E("vibration_rms", "spike", 1.5, 3.0), E("pos_jitter_um", "spike", 3.0, 6.0)],
    None, "B", "Tabrakan probe (catatan #12): lonjakan 10-30 menit sebelum berhenti")
tpl(7, "utama", "CMM", "bertahap_pulih_sendiri", (1, 3), 0.0, 0, None, (24, 48), 0, "menurun_pulih", "",
    [E("room_temp_c", "ramp", 3.0, 5.0), E("room_humidity_pct", "ramp", 10.0, 20.0), E("probe_qual_error_um", "ramp", 0.1, 0.3)],
    None, "C", "Suhu dan kelembapan keluar rentang lalu pulih sendiri; tanpa berhenti")
tpl(8, "utama", "CMM", "mendadak", (0, 0), 1.00, 1, (0.5, 4), (1, 2), 0, "non_mekanis", "CONNECTION LOST",
    [E("execution", "set_text", value="STOPPED")],
    None, "B", "Komputer atau koneksi (catatan #13): bukan kerusakan komponen")
tpl(9, "utama", "CMM", "bertahap", (20, 40), 0.05, 1, (4, 10), (1, 2), 1, MD, "",
    [E("probe_qual_error_um", "drift", 0.3, 0.8, sign="positif"), E("characteristics_bad", "ramp_rate", 0.01, 0.03)],
    None, "D", "Penuaan sejak kalibrasi terakhir; terikat jadwal kalibrasi (bukan undian acak); kembali normal setelah kalibrasi", linked=1)
tpl(5, "utama", "Contour", "bertahap", (5, 14), 0.05, 1, (2, 6), (1, 2), 1, MD, "",
    [E("radius_err_um", "ramp", 1.0, 1.4), E("hole_spacing_err_um", "ramp", 1.2, 1.8), E("characteristics_bad", "ramp_rate", 0.03, 0.05)],
    "lead_contour_stylus_wear", "D", "Stylus aus menurut jumlah ukur dan hari sejak kalibrasi (paten Mitutoyo)")
tpl(6, "utama", "Contour", "mendadak", (0, 0), 1.00, 1, (8, 24), (1, 2), 1, MD, "COLLISION DETECT",
    [E("pos_jitter_z_um", "spike", 4.0, 7.0), E("vibration_rms", "spike", 1.0, 2.5)],
    None, "C", "Tabrakan detektor (pengaman tabrakan seri SV-C4500CNC)")
tpl(7, "utama", "Contour", "bertahap_pulih_sendiri", (1, 3), 0.0, 0, None, (24, 48), 0, "menurun_pulih", "",
    [E("room_temp_c", "ramp", 3.0, 5.0), E("room_humidity_pct", "ramp", 10.0, 20.0), E("hole_spacing_err_um", "ramp", 0.3, 0.8),
     E("radius_err_um", "ramp", 0.1, 0.3)],
    None, "C", "Suhu dan kelembapan keluar rentang lalu pulih sendiri; tanpa berhenti")
tpl(8, "utama", "Contour", "mendadak", (0, 0), 1.00, 1, (0.5, 4), (1, 2), 0, "non_mekanis", "CONNECTION LOST",
    [E("execution", "set_text", value="STOPPED")],
    None, "B", "Komputer atau koneksi: bukan kerusakan komponen")
tpl(9, "drift_kalibrasi", "Contour", "bertahap", (20, 40), 0.05, 1, (6, 10), (0, 1), 1, MD, "",
    [E("hole_spacing_err_um", "drift", 1.6, 2.4, sign="positif"), E("angle_err_arcmin", "drift", 0.8, 1.2, sign="positif"),
     E("radius_err_um", "drift", 0.5, 0.7, sign="positif"), E("characteristics_bad", "ramp_rate", 0.01, 0.03)],
    "lead_contour_calibration_drift", "B", "Kalibrasi 3 bulanan (catatan); terikat jadwal kalibrasi; kembali normal tepat setelah kalibrasi. "
    "Sinyalnya adalah besar error (tidak pernah negatif), jadi drift selalu menaikkan nilai; besar puncak diskalakan dari rasio |error_before|/toleransi di calibration_results", linked=1)
tpl(9, "penuaan_sumbu", "Contour", "berkala", (5, 12), 0.10, 1, (8, 40), (1, 2), 1, MD, "",
    [E("pos_jitter_x_um", "burst", 0.8, 2.5), E("pos_jitter_z_um", "burst", 0.8, 2.5), E("vibration_rms", "burst", 0.1, 0.3)],
    None, "D", "Penuaan penggerak sumbu X-Z; pemandu keramik membuatnya jarang")

# varian grup 7: lingkungan yang berujung fatal error (kejadian berhenti); dipakai bila kejadian bertanda berhenti diundi ke grup 7
tpl(7, "memicu_berhenti", "CMM", "bertahap", (1, 3), 0.20, 1, (1, 4), (1, 2), 0, "non_mekanis", "FATAL ERROR",
    [E("room_temp_c", "ramp", 3.0, 5.0), E("room_humidity_pct", "ramp", 10.0, 20.0), E("probe_qual_error_um", "ramp", 0.1, 0.3)],
    None, "C", "Suhu atau kelembapan keluar rentang hingga mesin berhenti (fatal error); bukan kerusakan komponen")
tpl(7, "memicu_berhenti", "Contour", "bertahap", (1, 3), 0.20, 1, (1, 4), (1, 2), 0, "non_mekanis", "FATAL ERROR",
    [E("room_temp_c", "ramp", 3.0, 5.0), E("room_humidity_pct", "ramp", 10.0, 20.0), E("hole_spacing_err_um", "ramp", 0.3, 0.8)],
    None, "C", "Suhu atau kelembapan keluar rentang hingga mesin berhenti; bukan kerusakan komponen")
# alarm palsu: sinyal naik lalu turun tanpa berhenti ('bukit'); puncak 30-60% dari efek; lama 3-8 hari
AL = "alarm_palsu"
tpl(1, AL, "CMM", "bukit", (3, 8), 0.0, 0, None, (0, 0), 0, "alarm_palsu", "",
    [E("pos_jitter_um", "burst", 1.0, 3.0), E("vibration_rms", "burst", 0.15, 0.40)], None, "E",
    "Meniru tanda kotoran rel tanpa kerusakan", peak=(0.3, 0.6))
tpl(3, AL, "CMM", "bukit", (3, 8), 0.0, 0, None, (0, 0), 0, "alarm_palsu", "",
    [E("air_pressure_mpa", "burst", -0.030, -0.010), E("dew_point_c", "ramp", 2.0, 5.0)], None, "E",
    "Meniru tanda suplai udara tanpa kerusakan", peak=(0.3, 0.6))
tpl(5, AL, "Contour", "bukit", (3, 8), 0.0, 0, None, (0, 0), 0, "alarm_palsu", "",
    [E("radius_err_um", "ramp", 1.0, 1.4), E("hole_spacing_err_um", "ramp", 1.2, 1.8)], None, "E",
    "Meniru tanda stylus aus tanpa kerusakan", peak=(0.3, 0.6))
tpl(9, AL, "Contour", "bukit", (3, 8), 0.0, 0, None, (0, 0), 0, "alarm_palsu", "",
    [E("pos_jitter_x_um", "burst", 0.8, 2.5), E("pos_jitter_z_um", "burst", 0.8, 2.5), E("vibration_rms", "burst", 0.1, 0.3)], None, "E",
    "Meniru tanda penuaan sumbu tanpa kerusakan", peak=(0.3, 0.6))

# campuran penyebab Contour (belum ada riwayat kerusakan Contour). Drift kalibrasi TIDAK ada di sini (terikat jadwal).
# Hanya cetakan kegagalan yang tidak terikat jadwal yang diundi; bobot mentah dinormalkan ke jumlah 1.
CONTOUR_MIX = [(5, "utama", 0.45), (6, "utama", 0.10), (9, "penuaan_sumbu", 0.08)]


def rng_of(text):
    m = re.match(r"^\s*([\d.]+)\s*-\s*([\d.]+)\s*$", str(text))
    return (float(m.group(1)), float(m.group(2))) if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="dataset.db")
    a = ap.parse_args()
    con = sqlite3.connect(a.db)
    need = ["machines", "cause_groups", "evidence_levels", "assumptions", "repair_events", "cause_priors", "calibration_results"]
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if [t for t in need if t not in have]:
        sys.exit(f"Tabel belum lengkap: {[t for t in need if t not in have]}. Jalankan bangun_fondasi.py dan muat_catatan_perbaikan.py dulu.")

    asm = {p: v for p, v in con.execute("SELECT parameter, value FROM assumptions")}
    mtype = {m: t for m, t in con.execute("SELECT machine_id, machine_type FROM machines")}
    problems = []
    peringatan = []

    # pemeriksaan awal: gagal = berhenti sebelum database diubah
    semua = {e: (m, g) for e, m, g in con.execute("SELECT event_id, machine_id, cause_group_id FROM repair_events")}
    for eid, (mid, _g) in semua.items():
        if mid not in mtype:
            problems.append(f"kejadian {eid} memakai mesin \'{mid}\' yang tidak ada di tabel machines (tambahkan di bangun_fondasi.py)")
    for eid, in con.execute("SELECT DISTINCT event_id FROM cause_priors"):
        if eid not in semua:
            problems.append(f"cause_priors menunjuk kejadian {eid} yang tidak ada di repair_events (jalankan ulang bangun_fondasi.py)")
    if problems:
        print("GAGAL, tidak ada yang diubah:", "; ".join(problems))
        con.close()
        sys.exit(1)

    # titik pusat cycle_time_ratio CMM dari satu sampel nyata (assumptions), bukan angka tebakan
    try:
        obs = float(asm["cmm_cycle_time_ratio_observed"])
        for i, row in enumerate(S):
            if row[0] == "CMM" and row[1] == "cycle_time_ratio":
                S[i] = row[:5] + (obs,) + row[6:]
    except (KeyError, ValueError):
        pass

    # --- campuran penyebab: hanya KEGAGALAN (cetakan counts_as_failure=1).
    #     Penurunan pulih sendiri (kelompok 7) dan gangguan non-mekanis (kelompok 8) adalah proses terpisah
    #     dengan laju sendiri (assumptions: false_alarm_rate dan non_mechanical_rate), bukan bagian campuran ini.
    NON_FAILURE_EVENT_TYPES = ("kalibrasi", "gangguan non-mekanis")
    fail_groups = {mt: {t["gid"] for t in T if t["mt"] == mt and t["fail"] and not t["linked"]} for mt in ("CMM", "Contour")}
    counts = {g: 0.0 for g in fail_groups["CMM"]}
    ev_info = {}
    for eid, mid, g, typ in con.execute("SELECT event_id, machine_id, cause_group_id, event_type FROM repair_events"):
        ev_info[eid] = (mid, typ, g)
        if mtype.get(mid) == "CMM" and g in counts and typ not in NON_FAILURE_EVENT_TYPES:
            counts[g] += 1
    priors = {}
    for eid, g, p in con.execute("SELECT event_id, cause_group_id, probability FROM cause_priors"):
        priors.setdefault(eid, []).append((g, p))
    for eid, lst in priors.items():            # peluang dibatasi ke kelompok kegagalan, lalu dinormalkan per kejadian
        mid, typ, cg = ev_info[eid]
        if mtype.get(mid) != "CMM" or typ in NON_FAILURE_EVENT_TYPES:
            continue
        if cg is not None:                       # penyebab sudah diisi di Excel: sudah dihitung di atas, prior diabaikan (tidak dihitung dua kali)
            peringatan.append(f"prior kejadian {eid} diabaikan karena penyebabnya sudah diisi (kelompok {cg})")
            continue
        ok = [(g, p) for g, p in lst if g in counts]
        s = sum(p for _, p in ok)
        if s <= 0:
            peringatan.append(f"prior kejadian {eid} tidak memuat kelompok kegagalan; kejadian tidak ikut campuran")
            continue
        for g, p in ok:
            counts[g] += p / s
    for eid, (mid, typ, cg) in ev_info.items():   # kejadian CMM tanpa penyebab dan tanpa prior tidak boleh hilang diam-diam
        if mtype.get(mid) == "CMM" and typ not in NON_FAILURE_EVENT_TYPES and cg is None and eid not in priors:
            peringatan.append(f"kejadian CMM {eid} penyebabnya belum diketahui dan belum punya prior; tidak ikut campuran penyebab")
    for w in peringatan:
        print("  peringatan:", w)
    total = sum(counts.values())
    FLOOR = 0.03                                     # kelompok kegagalan tanpa kejadian CMM nyata tetapi didukung riset (mis. 5 dan 9)
    nol = [g for g, c in counts.items() if c == 0]
    cmm_mix = {g: (FLOOR if g in nol else (c / total) * (1 - FLOOR * len(nol))) for g, c in counts.items()}

    # campuran Contour: bobot rancangan, hanya cetakan kegagalan, dinormalkan ke jumlah 1
    fail_tpl = {(t["gid"], t["variant"], t["mt"]) for t in T if t["fail"] and not t["linked"]}
    c_keep = [(g, v, w) for g, v, w in CONTOUR_MIX if (g, v, "Contour") in fail_tpl]
    c_tot = sum(w for _, _, w in c_keep)
    contour_mix = [(g, v, w / c_tot) for g, v, w in c_keep]

    # porsi kegagalan mendadak yang dihasilkan campuran (menggantikan tebakan 0.2)
    abrupt = {(t["gid"], t["variant"], t["mt"]): t["abrupt"] for t in T}
    eff_abrupt = {"CMM": sum(w * abrupt[(g, "utama", "CMM")] for g, w in cmm_mix.items()),
                  "Contour": sum(w * abrupt[(g, v, "Contour")] for g, v, w in contour_mix)}

    n_cal, n_oot = con.execute("""SELECT COUNT(DISTINCT event_id), COUNT(DISTINCT CASE WHEN within_tolerance_before = 0 THEN event_id END)
                                  FROM calibration_results""").fetchone()
    oot_share = (n_oot / n_cal) if n_cal else 0.0

    def per_day(text, default):
        m_ = re.search(r"1 episode per (\d+) hari", text or "")
        return round(1 / int(m_.group(1)), 6) if m_ else default
    cmm_anchor = con.execute("""SELECT MAX(event_time) FROM repair_events r JOIN machines m USING(machine_id)
                                WHERE m.machine_type='CMM' AND r.event_type='kalibrasi'""").fetchone()[0]
    ctr_anchor = con.execute("""SELECT MAX(event_time) FROM repair_events r JOIN machines m USING(machine_id)
                                WHERE m.machine_type='Contour' AND r.event_type='kalibrasi'""").fetchone()[0]

    try:
        with con:
            con.executescript(SCHEMA)
            con.executemany("""INSERT INTO signal_catalog (machine_type, signal_name, origin, unit, value_kind, normal_mean, normal_sd,
                valid_min, valid_max, allowed_values, xml_data_item_id, evidence_level, source, notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", S)
            for t in T:
                con.execute("""INSERT INTO scenario_templates (cause_group_id, variant, machine_type, shape, lead_days_min, lead_days_max,
                    abrupt_share, has_stop_phase, downtime_hours_min, downtime_hours_max, recovery_hours_min, recovery_hours_max,
                    counts_as_failure, label_condition, at_stop_error_text, effects_json, assumption_ref, signals_evidence, shape_evidence, notes,
                    schedule_linked, peak_fraction_min, peak_fraction_max)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (t["gid"], t["variant"], t["mt"], t["shape"], t["lead"][0], t["lead"][1], t["abrupt"], t["stop"],
                             t["down"][0] if t["down"] else None, t["down"][1] if t["down"] else None, t["rec"][0], t["rec"][1],
                             t["fail"], t["cond"], t["err"], json.dumps(t["effects"], ensure_ascii=False), t["ref"], t["sig_lvl"], "E", t["note"],
                             t["linked"], t["peak"][0], t["peak"][1]))
            for g, w in cmm_mix.items():
                con.execute("INSERT INTO cause_mix (machine_type, cause_group_id, variant, weight, evidence_level, source) VALUES (?,?,?,?,?,?)",
                            ("CMM", g, "utama", round(w, 6), "E",
                             "dihitung: kejadian kegagalan CMM1 + peluang kejadian tanpa penyebab (dibatasi ke kelompok kegagalan), lalu kelompok tanpa kejadian nyata diberi lantai 3%"))
            for g, v, w in contour_mix:
                con.execute("INSERT INTO cause_mix (machine_type, cause_group_id, variant, weight, evidence_level, source) VALUES (?,?,?,?,?,?)",
                            ("Contour", g, v, round(w, 6), "E", "rancangan dari riset, hanya kegagalan tidak terikat jadwal, dinormalkan (belum ada riwayat kerusakan Contour; drift kalibrasi terikat jadwal)"))
            con.execute("UPDATE assumptions SET value=?, notes=? WHERE parameter='abrupt_failure_share'",
                        (f"CMM {eff_abrupt['CMM']:.2f}; Contour {eff_abrupt['Contour']:.2f}",
                         "Dihitung otomatis dari cause_mix x abrupt_share tiap cetakan. Menggantikan tebakan awal 0.2"))

            cfg = []
            def add(mid, key, value, unit="", lvl="E", src="", note=""):
                cfg.append((mid, key, str(value), unit, lvl, src, note))
            for key, unit in (("window_start", ""), ("window_end", ""), ("sampling_interval", "menit"), ("operating_days", ""),
                              ("operating_hours", "WIB"), ("failure_interval_distribution", "hari"), ("failure_processes", ""),
                              ("false_alarm_rate", ""), ("non_mechanical_rate", ""), ("lead_cap_rule", "")):
                add(None, key, asm.get(key, ""), unit, "E", f"assumptions:{key}")
            add(None, "false_alarm_rate_per_day", per_day(asm.get("false_alarm_rate"), 0.04), "per hari per mesin", "E", "assumptions:false_alarm_rate",
                "Episode alarm palsu memakai cetakan variant 'alarm_palsu'")
            add(None, "environment_episode_rate_per_day", per_day(asm.get("environment_episode_rate"), 0.01), "per hari per mesin", "E",
                "assumptions:environment_episode_rate", "Episode lingkungan pulih sendiri (kelompok 7, varian 'utama')")
            add(None, "non_mechanical_rate_per_day", per_day(asm.get("non_mechanical_rate"), 1 / 180), "per hari per mesin", "E",
                "assumptions:non_mechanical_rate", "Gangguan non-mekanis (kelompok 8)")
            add(None, "drift_out_of_tolerance_share", round(oot_share, 4), "proporsi", "B", "calibration_results",
                f"{n_oot} dari {n_cal} kejadian kalibrasi menemukan nilai di luar toleransi (hasil kalibrasi masih dummy)")
            add(None, "calibration_schedule_weekdays", "Senin-Jumat", "", "E", "keputusan (selaras jangkar Excel)", "Menggantikan 'Sabtu'; tanggal Excel masih placeholder", )
            add(None, "calibration_start_time", "08:00", "WIB", "E", "keputusan desain")
            add(None, "cmm_calibration_anchor", cmm_anchor, "tanggal", "E", "repair_events (kalibrasi stylus)", "Jadwal kalibrasi CMM berpatokan di sini")
            add(None, "contour_calibration_anchor", ctr_anchor, "tanggal", "B", "repair_events (kalibrasi Contour)", "Jadwal kalibrasi Contour berpatokan di sini")
            add(None, "horizon_extra_days", 70, "hari", "E", "rancangan", "Skenario dijadwalkan melewati window_end agar Live Mode bisa melanjutkan")
            add(None, "stylus_travel_per_characteristic", 0.05, "m", "E", "rancangan", "Tambahan stylus_travel_m untuk tiap karakteristik yang diukur")
            add(None, "data_source_map", "mirip_xml dan turunan_xml -> xml_like; sensor_tambahan -> sensor_tambahan", "", "E", "flowchart (SYNTHETIC_SIGNALS.data_source)",
                "Flowchart hanya memuat dua nilai data_source")
            add(None, "label_condition_map", "alarm_palsu -> normal (dengan penanda); menurun_pulih -> menurun; non_mekanis -> non_mekanis; menurun_berhenti -> menurun lalu berhenti", "",
                "E", "flowchart (EXPERIMENT_LABELS.condition)", "Dipakai pada tahap label; flowchart hanya memuat normal, menurun, berhenti, non_mekanis")
            add(None, "program_count", 5, "program", "E", "rancangan", "Jumlah program ukur berbeda; posisi dasar tiap program tetap")
            add(None, "activity_open_factor", 0.7, "faktor", "E", "rancangan", "Aktivitas ukur jam pertama (07.00-08.00)")
            add(None, "activity_lunch_factor", 0.4, "faktor", "E", "rancangan", "Aktivitas ukur jam makan siang (12.00-13.00)")
            add(None, "probe_qualification_time", "interval pertama tiap hari operasi", "", "D", "praktik metrologi (harian sampai mingguan)",
                "probe_qual_error_um hanya terisi pada interval itu")
            add(None, "timezone_store", "UTC", "", "E", "keputusan desain", "Semua timestamp disimpan UTC; WIB = UTC+7")
            add(None, "base_seed", 42, "", "E", "keputusan desain", "Seed mesin ke-n = base_seed + n")
            add(None, "recovery_after_repair", "1-2", "jam", "E", "rancangan", "Sinyal kembali normal dalam 1-2 jam operasi pertama setelah perbaikan")
            add(None, "downtime_behavior",
                "execution=STOPPED; sinyal ukur (posisi, karakteristik, jitter, error ukur, kualifikasi) kosong; getaran 10% dari normal; tekanan udara, titik embun, suhu dan kelembapan tetap jalan",
                "", "E", "rancangan", "Berlaku selama fase 'berhenti'")
            add(None, "characteristics_semantics", "per interval 10 menit", "", "E", "rancangan",
                "Arti angka PartCount di XML asli belum pasti (semua 0 pada file contoh)")
            for i, (mid, mt) in enumerate(sorted(mtype.items())):
                add(mid, "seed", 42 + i, "", "E", "keputusan desain")
                add(mid, "abrupt_failure_share", round(eff_abrupt[mt], 3), "proporsi", "E", "dihitung",
                    "cause_mix x abrupt_share cetakan; menggantikan tebakan 0.2")
                add(mid, "ng_rate_normal", 0.03, "proporsi", "E", "rancangan", "Peluang karakteristik di luar toleransi pada kondisi normal")
                add(mid, "manual_mode_share_normal", 0.08, "proporsi", "E", "rancangan", "Porsi waktu controller_mode = MANUAL pada kondisi normal")
                add(mid, "calibration_interval", asm.get("cmm_calibration_interval" if mt == "CMM" else "contour_calibration_interval", ""), "hari",
                    "E" if mt == "CMM" else "B", "assumptions")
                add(mid, "scheduled_calibration_downtime", "4-8", "jam", "E", "rancangan", "Kalibrasi berkala pada hari kerja pagi 08.00 (lihat calibration_schedule_weekdays)")
            con.executemany("INSERT INTO generator_config (machine_id, key, value, unit, evidence_level, source, notes) VALUES (?,?,?,?,?,?,?)", cfg)

            # ---- pemeriksaan konsistensi (gagal = seluruh transaksi dibatalkan)
            sigset = {(m, n) for m, n in con.execute("SELECT machine_type, signal_name FROM signal_catalog")}
            for tid, mt, gid, var, eff, lo, hi, ref in con.execute(
                    "SELECT template_id, machine_type, cause_group_id, variant, effects_json, lead_days_min, lead_days_max, assumption_ref FROM scenario_templates"):
                for e in json.loads(eff):
                    if (mt, e["signal"]) not in sigset:
                        problems.append(f"template {gid}/{var}/{mt}: sinyal {e['signal']} tidak ada di signal_catalog")
                if ref:
                    r = rng_of(asm.get(ref))
                    if r is None or (lo, hi) != r:
                        problems.append(f"template {gid}/{var}/{mt}: lead {lo}-{hi} tidak sama dengan asumsi {ref} = {asm.get(ref)}")
            if "data_item_definitions" in have:                       # sinyal berasal-XML harus ada di kamus XML mesin itu
                for mt, name, xid in con.execute("SELECT machine_type, signal_name, xml_data_item_id FROM signal_catalog WHERE xml_data_item_id IS NOT NULL"):
                    mid = "CMM1" if mt == "CMM" else "CONTOUR1"
                    if con.execute("SELECT COUNT(*) FROM data_item_definitions WHERE machine_id=? AND data_item_id=?", (mid, xid)).fetchone()[0] == 0:
                        problems.append(f"sinyal {mt}/{name} menunjuk data item XML {xid} yang tidak ada di {mid}")
            for gid, applies in con.execute("SELECT cause_group_id, applies_to FROM cause_groups"):
                for mt in [x.strip() for x in applies.split(",")]:
                    if con.execute("SELECT COUNT(*) FROM scenario_templates WHERE cause_group_id=? AND machine_type=?", (gid, mt)).fetchone()[0] == 0:
                        problems.append(f"kelompok {gid} berlaku untuk {mt} tetapi tidak punya cetakan skenario")
            for tid, mt, gid, var, stop, dmin in con.execute("SELECT template_id, machine_type, cause_group_id, variant, has_stop_phase, downtime_hours_min FROM scenario_templates"):
                if bool(stop) != (dmin is not None):
                    problems.append(f"template {gid}/{var}/{mt}: fase berhenti dan durasi downtime tidak konsisten")
            for mt, gid, var in con.execute("""SELECT c.machine_type, c.cause_group_id, c.variant FROM cause_mix c
                    JOIN scenario_templates s ON s.machine_type=c.machine_type AND s.cause_group_id=c.cause_group_id AND s.variant=c.variant
                    WHERE s.schedule_linked=1 OR s.label_condition='alarm_palsu'"""):
                problems.append(f"campuran memuat cetakan terikat-jadwal atau alarm palsu {mt}/{gid}/{var} (tidak boleh diundi acak)")
            for mt in ("CMM", "Contour"):
                if con.execute("SELECT COUNT(*) FROM scenario_templates WHERE machine_type=? AND label_condition='alarm_palsu'", (mt,)).fetchone()[0] == 0:
                    problems.append(f"{mt} tidak punya cetakan alarm palsu")
                if con.execute("SELECT COUNT(*) FROM scenario_templates WHERE machine_type=? AND schedule_linked=1", (mt,)).fetchone()[0] == 0:
                    problems.append(f"{mt} tidak punya cetakan yang terikat jadwal kalibrasi")
            if not cmm_anchor or not ctr_anchor:
                problems.append("jangkar kalibrasi CMM atau Contour tidak ditemukan di repair_events")
            for mt, gid, var in con.execute("""SELECT c.machine_type, c.cause_group_id, c.variant FROM cause_mix c
                    JOIN scenario_templates s ON s.machine_type=c.machine_type AND s.cause_group_id=c.cause_group_id AND s.variant=c.variant
                    WHERE s.counts_as_failure=0"""):
                problems.append(f"campuran penyebab memuat cetakan non-kegagalan {mt}/{gid}/{var} (harus proses terpisah)")
            for mt, s in con.execute("SELECT machine_type, ROUND(SUM(weight),6) FROM cause_mix GROUP BY machine_type"):
                if abs(s - 1.0) > 1e-4:
                    problems.append(f"campuran penyebab {mt} berjumlah {s}, bukan 1")
            for mt, gid, var in con.execute("SELECT machine_type, cause_group_id, variant FROM cause_mix"):
                if con.execute("SELECT COUNT(*) FROM scenario_templates WHERE machine_type=? AND cause_group_id=? AND variant=?", (mt, gid, var)).fetchone()[0] != 1:
                    problems.append(f"campuran {mt}/{gid}/{var} tidak punya cetakan tepat satu")
            if problems:
                raise ValueError("; ".join(problems))
    except ValueError as ex:
        print("GAGAL, tidak ada yang diubah:", ex)
        sys.exit(1)
    finally:
        con.close()

    con = sqlite3.connect(a.db)
    print("OK:", {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("signal_catalog", "scenario_templates", "cause_mix", "generator_config")})
    con.close()


if __name__ == "__main__":
    main()
