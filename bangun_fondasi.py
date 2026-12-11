"""
Membangun tabel FONDASI dataset (Tahap 1 alur): MACHINES, CAUSE_GROUPS, EVIDENCE_LEVELS,
ASSUMPTIONS (tabel asumsi C0), dan CAUSE_PRIORS (peluang penyebab untuk kejadian yang penyebabnya belum diketahui).

Pemakaian:
  python bangun_fondasi.py --db dataset.db --cmm CMM1.xml --contour Contour.xml

Aturan:
  - Aman dijalankan berulang: kelima tabel ini dibuat ulang penuh tiap kali (satu transaksi, gagal = batal).
  - Tidak menyentuh repair_events, calibration_results, dan import_log (itu milik muat_catatan_perbaikan.py).
  - Fakta XML (versi, buffer, urutan) dibaca langsung dari file XML bila ada.
Tingkat bukti: A data nyata terukur, B catatan nyata, C spesifikasi/standar, D literatur/riset umum, E tebakan atau keputusan desain.
"""
import argparse
import json
import os
import sqlite3
import sys
import xml.etree.ElementTree as ET
from datetime import datetime

VERSION = "v2"

SCHEMA = """
DROP TABLE IF EXISTS cause_priors;
DROP TABLE IF EXISTS assumptions;
DROP TABLE IF EXISTS cause_groups;
DROP TABLE IF EXISTS evidence_levels;
DROP TABLE IF EXISTS machines;
CREATE TABLE machines (
    machine_id TEXT PRIMARY KEY,
    machine_type TEXT NOT NULL CHECK (machine_type IN ('CMM','Contour')),
    unit_name TEXT NOT NULL,
    metadata TEXT
);
CREATE TABLE evidence_levels (
    evidence_level TEXT PRIMARY KEY CHECK (evidence_level IN ('A','B','C','D','E')),
    meaning TEXT NOT NULL,
    example TEXT
);
CREATE TABLE cause_groups (
    cause_group_id INTEGER PRIMARY KEY,
    group_name TEXT NOT NULL,
    applies_to TEXT NOT NULL,
    typical_level TEXT NOT NULL CHECK (typical_level IN ('rendah','sedang','tinggi')),
    evidence_level TEXT NOT NULL REFERENCES evidence_levels(evidence_level),
    basis TEXT
);
CREATE TABLE assumptions (
    assumption_id INTEGER PRIMARY KEY,
    category TEXT NOT NULL,
    parameter TEXT NOT NULL,
    value TEXT NOT NULL,
    unit TEXT,
    applies_to TEXT NOT NULL,
    evidence_level TEXT NOT NULL REFERENCES evidence_levels(evidence_level),
    source TEXT,
    notes TEXT,
    status TEXT NOT NULL CHECK (status IN ('aktif','perlu verifikasi')),
    version TEXT NOT NULL
);
CREATE TABLE cause_priors (
    prior_id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES repair_events(event_id),
    cause_group_id INTEGER NOT NULL REFERENCES cause_groups(cause_group_id),
    probability REAL NOT NULL CHECK (probability > 0 AND probability <= 1),
    evidence_level TEXT NOT NULL REFERENCES evidence_levels(evidence_level),
    basis TEXT
);
"""

EVIDENCE = [
    ("A", "Terukur langsung pada data nyata (XML asli)", "Format PathPosition CMM satu angka"),
    ("B", "Tercatat pada catatan perbaikan atau kalibrasi nyata", "Collision detect pada CMM1 (tanggal di Excel masih dummy)"),
    ("C", "Spesifikasi produsen atau standar", "Rentang suhu brosur Crysta-Apex V; batas kelembapan VDI 2627"),
    ("D", "Literatur atau riset umum (paten, jurnal, artikel teknis)", "Kontaminasi udara merusak bantalan udara CMM"),
    ("E", "Tebakan rancangan atau keputusan desain, belum ada sumber", "Lama tanda sebelum rusak"),
]

# id, nama, berlaku untuk, tingkat dampak khas, tingkat bukti, dasar
CAUSE_GROUPS = [
    (1, "kotoran rel udara dan guideway", "CMM", "sedang", "D", "Literatur bantalan udara; catatan #9 (noda oli di sumbu Y) sebagai dugaan"),
    (2, "skala posisi kotor", "CMM", "sedang", "E", "Belum ada kejadian atau sumber langsung; masuk daftar kelompok hasil riset"),
    (3, "suplai udara bermasalah", "CMM", "tinggi", "D", "Literatur kualitas udara (oli, air, partikel) dan kesehatan bantalan udara"),
    (4, "mekanik dan cover", "CMM", "rendah", "B", "Catatan #2 (cover menempel ke rel), #3 (screw lepas), #9 (karet terjepit)"),
    (5, "probe dan stylus", "CMM, Contour", "sedang", "B", "Catatan #11 (kalibrasi stylus), #9 (SM25-2 lemah); riset Renishaw dan paten stylus Mitutoyo"),
    (6, "tabrakan", "CMM, Contour", "tinggi", "B", "Catatan #12 (collision detect); pengaman tabrakan detektor Contour"),
    (7, "lingkungan", "CMM, Contour", "rendah", "C", "Rentang suhu brosur Apex V; VDI 2627 untuk suhu dan kelembapan"),
    (8, "komputer dan koneksi", "CMM, Contour", "rendah", "B", "Catatan #13 (office logout, connect internet)"),
    (9, "kalibrasi dan penuaan", "CMM, Contour", "sedang", "B", "Kalibrasi 3 bulanan Contour (catatan #14-#17); paten stylus: umur menurut jumlah ukur dan hari sejak kalibrasi"),
]

# kejadian dengan penyebab 'belum diketahui' -> peluang kelompok (tingkat bukti E)
# (event_id, [(kelompok, peluang)], dasar, kata yang HARUS ada di gejala kejadian itu)
# Kata terakhir dipakai periksa_prior(): kalau nomor kejadian di Excel bergeser, prior tidak diam-diam menempel ke kejadian yang salah.
PRIORS = [
    (1, [(1, 0.40), (4, 0.40), (2, 0.20)], "Axis noise sumbu X, penyebab tidak tercatat; kejadian #9 kemudian menemukan karet terjepit dan oli", "axis noise"),
    (8, [(1, 0.40), (4, 0.40), (2, 0.20)], "X axis noise ditangani TPM, penyebab tidak tercatat; pola sama dengan #1 dan #9", "axis noise"),
    (4, [(4, 0.60), (8, 0.40)], "Tombol panel kontrol noise; kemungkinan mekanik/cover atau elektronik/komputer", "tombol"),
    (5, [(3, 0.35), (8, 0.25), (6, 0.20), (7, 0.20)], "Fatal error 07.30; dugaan awal shift (suplai udara atau komputer)", "fatal error"),
    (6, [(3, 0.35), (8, 0.25), (6, 0.20), (7, 0.20)], "Fatal error 08.32", "fatal error"),
    (7, [(3, 0.35), (8, 0.25), (6, 0.20), (7, 0.20)], "Fatal error 14.58", "fatal error"),
    (10, [(3, 0.35), (8, 0.25), (6, 0.20), (7, 0.20)], "Fatal error 23.00", "fatal error"),
]


def periksa_prior(con):
    """Kembalikan (catatan, salah). Kalau repair_events sudah ada, pastikan tiap nomor kejadian di PRIORS masih
    kejadian yang dimaksud (gejalanya memuat kata kuncinya). Salah = berhenti sebelum tabel diubah."""
    if not con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='repair_events'").fetchone():
        return ["repair_events belum ada: kecocokan nomor kejadian untuk cause_priors belum diperiksa "
                "(jalankan muat_catatan_perbaikan.py dulu bila ingin diperiksa)"], []
    gejala = {e: (s or "") for e, s in con.execute("SELECT event_id, symptom FROM repair_events")}
    salah = []
    for eid, _plist, _dasar, kata in PRIORS:
        if eid not in gejala:
            salah.append(f"prior untuk kejadian {eid}, tetapi kejadian itu tidak ada di repair_events")
        elif kata not in gejala[eid].lower():
            salah.append(f"prior untuk kejadian {eid} mengharapkan gejala memuat '{kata}', tetapi gejalanya '{gejala[eid]}'")
    return [], salah


def baca_xml(path):
    """Ambil fakta header dari XML MTConnect (versi, buffer, urutan, nama device)."""
    if not path or not os.path.exists(path):
        return None
    root = ET.parse(path).getroot()
    out = {"namespace": root.tag.split("}")[0].strip("{")}
    for e in root.iter():
        t = e.tag.split("}")[-1]
        if t == "Header":
            out.update({k: e.attrib.get(k) for k in ("version", "bufferSize", "firstSequence", "lastSequence", "sender", "creationTime")})
        if t == "DeviceStream" and e.attrib.get("name") != "Agent":
            out["device"] = e.attrib.get("name")
        pid = e.attrib.get("dataItemId")
        if pid in ("StartMeasurementTime", "EndMeasurementTime", "ExpectedEndMeasurementTime"):
            out[pid] = (e.text or "").strip()
    out["cycle_ratio"] = _cycle_ratio(out)
    return out


def _cycle_ratio(info):
    """Durasi ukur aktual dibanding perkiraan: (End - Start) / (ExpectedEnd - Start). None kalau datanya tidak ada."""
    try:
        f = lambda k: datetime.strptime(info[k][:19], "%Y-%m-%dT%H:%M:%S")
        s, e, x = f("StartMeasurementTime"), f("EndMeasurementTime"), f("ExpectedEndMeasurementTime")
        if x > s and e > s:
            return round((e - s) / (x - s), 2)
    except (KeyError, ValueError):
        pass
    return None


def daftar_asumsi(cmm, ctr):
    A = []
    def add(cat, par, val, unit, app, lvl, src, note="", status="aktif"):
        A.append((cat, par, str(val), unit, app, lvl, src, note, status, VERSION))

    # --- waktu dan operasional (keputusan desain yang disetujui)
    add("waktu", "window_start", "2024-11-01", "tanggal", "semua", "E", "keputusan desain (disetujui)", "Mencakup kejadian jangkar paling awal (2024-11-28)")
    add("waktu", "window_end", "2026-10-28", "tanggal", "semua", "E", "keputusan desain (disetujui)", "Mode live lanjut dari tanggal ini")
    add("waktu", "sampling_interval", 10, "menit", "semua", "E", "keputusan desain (disetujui)", "Pada jam operasi; jendela fitur 1 jam dan 24 jam dihitung darinya")
    add("waktu", "operating_days", "Senin-Sabtu", "", "semua", "E", "tebakan beralasan", "Mengikuti pola jam fatal error di catatan; belum dikonfirmasi", "perlu verifikasi")
    add("waktu", "operating_hours", "07:00-23:00", "WIB", "semua", "E", "tebakan beralasan", "Jam fatal error di catatan: 07.30, 08.32, 14.58, 23.00", "perlu verifikasi")
    add("waktu", "fatal_error_time_meaning", "jam kejadian", "", "CMM", "E", "keputusan sementara", "Jam di kurung pada catatan dianggap jam kejadian, belum dipastikan", "perlu verifikasi")
    add("waktu", "fatal_error_start_of_shift_share", 0.5, "proporsi", "CMM", "E", "hipotesis", "Proporsi fatal error di jam 07-08; hipotesis dari 2 dari 4 catatan", "perlu verifikasi")

    # --- jumlah unit dan jangkar kejadian
    add("armada", "units_in_scope", "CMM1, CONTOUR1", "", "semua", "B", "database catatan perbaikan", "Unit lain ditambahkan setelah jumlahnya dikonfirmasi (perkiraan: 2 CMM, 3-4 Contour)", "perlu verifikasi")
    add("kejadian", "repair_interval_range", "14-60", "hari", "CMM", "B", "pengamatan pada riwayat perbaikan", "Paling cepat sekitar 2 kali sebulan, paling lama sekitar 2 bulan; tanggal di Excel masih placeholder")
    add("kejadian", "repair_interval_from_excel_dates", "min 12, median 26.5, max 63", "hari", "CMM", "E", "dihitung dari tanggal placeholder di repair_events", "Hanya jangkar, bukan fakta (date_source = dummy)")
    add("kejadian", "failure_interval_distribution", "lognormal median 30, sigma 0.45, dipotong 14-62", "hari", "CMM, Contour", "E", "keputusan desain", "Dipilih agar sejalan dengan rentang 14-60 hari")
    add("kejadian", "contour_failure_history", "tidak ada", "", "Contour", "B", "catatan Contour", "Hanya kalibrasi berkala; mode kerusakan Contour berasal dari riset", )
    add("kejadian", "failure_processes", "lima proses terpisah: kegagalan, drift terikat jadwal kalibrasi, alarm palsu, episode lingkungan pulih sendiri, gangguan non-mekanis", "", "CMM, Contour", "E", "keputusan desain",
        "Kegagalan (counts_as_failure=1, tidak terikat jadwal) dipilih lewat cause_mix dan interval kegagalan. Drift (kelompok 9) terikat jadwal kalibrasi dan puncaknya mengacu calibration_results. "
        "Alarm palsu memakai cetakan variant 'alarm_palsu' (false_alarm_rate). Episode lingkungan pulih sendiri (kelompok 7, varian 'utama') memakai environment_episode_rate. "
        "Gangguan non-mekanis (kelompok 8) memakai non_mechanical_rate. Kelimanya tidak saling mengisi.")
    add("kejadian", "abrupt_failure_share", "dihitung", "proporsi", "CMM, Contour", "E", "dihitung dari cause_mix x abrupt_share cetakan",
        "Nilai diisi oleh bangun_generator_config.py. Tebakan awal 0.2 diganti karena tabrakan selalu mendadak, sehingga 0.2 tidak mungkin tercapai")
    add("kejadian", "false_alarm_rate", "1 episode per 45 hari", "per mesin", "CMM, Contour", "E", "keputusan desain",
        "Proses terpisah: sinyal mekanisme naik lalu turun tanpa kerusakan (cetakan variant 'alarm_palsu', puncak 30-60%, 3-8 hari)")
    add("kejadian", "environment_episode_rate", "1 episode per 100 hari", "per mesin", "CMM, Contour", "E", "rancangan (v1: AC bermasalah beberapa hari)",
        "Proses terpisah: suhu dan kelembapan keluar rentang lalu pulih sendiri tanpa berhenti (kelompok 7, varian 'utama')")
    add("kejadian", "non_mechanical_rate", "1 episode per 180 hari", "per mesin", "CMM, Contour", "E", "tebakan beralasan",
        "Proses terpisah (cetakan kelompok 8). Dasar: 1 dari 13 catatan CMM nyata berjenis non-mekanis (office logout)", "perlu verifikasi")
    add("kejadian", "lead_cap_rule", "lead efektif = min(lead cetakan, interval kegagalan - pemulihan maks dalam hari - 1 hari)", "", "CMM, Contour", "E", "keputusan desain",
        "Mencegah tanda awal dimulai sebelum perbaikan sebelumnya selesai (beberapa lead cetakan 20-40 hari, interval minimal 14 hari)")

    # --- kalibrasi dan probe
    add("kalibrasi", "contour_calibration_interval", 90, "hari", "Contour", "B", "catatan Contour (3 bulanan)", "Pada Excel terukur 91-92 hari (tanggal placeholder)")
    add("kalibrasi", "cmm_calibration_interval", 180, "hari", "CMM", "E", "tebakan", "Belum ada data jadwal kalibrasi CMM", "perlu verifikasi")
    add("kalibrasi", "probe_qualification_frequency", "harian sampai mingguan", "", "CMM", "D", "forum praktik metrologi (Zeiss)", "Frekuensi bergantung risiko; dipakai untuk indikator hari sejak kualifikasi probe")
    add("kalibrasi", "contour_tolerance_X1", "±(0.8+4L/200)", "um", "Contour", "C", "katalog Mitutoyo SV-C4500", "Dipakai di calibration_results; 2.8 um pada L=100 mm")
    add("kalibrasi", "contour_tolerance_Z1", "±(0.8+|2H|/100)", "um", "Contour", "C", "katalog Mitutoyo SV-C4500", "1.0 um pada H=10 mm")
    add("kalibrasi", "calibration_result_values", "dummy", "", "Contour", "E", "keputusan desain", "Error sebelum/sesudah kalibrasi pada Excel bertanda dummy")

    # --- lingkungan dan udara
    add("lingkungan", "temperature_envelope", "16-26", "C", "CMM", "C", "brosur Mitutoyo Crysta-Apex V", "Di luar rentang = risiko drift")
    add("lingkungan", "temperature_rate_limit_example", "0.5 per jam; 1 per hari", "K", "CMM", "D", "whitepaper Zeiss (contoh batas)", "Dipakai untuk indikator laju perubahan suhu")
    add("lingkungan", "humidity_general_limit", "30-60", "persen", "semua", "C", "VDI 2627 (batas umum)", "Rentang normal dummy dipersempit ke 40-58")
    add("lingkungan", "humidity_normal_dummy", "40-58", "persen", "semua", "E", "keputusan desain", "Menggantikan rentang v1 yang terlalu lembap")
    add("lingkungan", "air_pressure_nominal", 0.40, "MPa", "CMM", "D", "spesifikasi seri Crysta-Apex S (seri saudara)", "Bukan angka resmi seri V", "perlu verifikasi")
    add("lingkungan", "air_dew_point_normal", "<= 3", "C", "CMM", "D", "pengering udara CMM dan kelas ISO 8573-1", "Titik embun naik = risiko air masuk bantalan", "perlu verifikasi")

    # --- degradasi (lama tanda sebelum rusak)
    add("degradasi", "lead_axis_noise", "7-14", "hari", "CMM", "E", "tebakan beralasan", "Bentuk berkala (burst makin sering)", "perlu verifikasi")
    add("degradasi", "lead_probe_stylus", "10-21", "hari", "CMM", "E", "tebakan beralasan", "Bentuk bertahap", "perlu verifikasi")
    add("degradasi", "lead_fatal_error", "2-6", "hari", "CMM", "E", "tebakan beralasan", "Tekanan udara dan getaran bergejolak", "perlu verifikasi")
    add("degradasi", "lead_contour_stylus_wear", "5-14", "hari", "Contour", "E", "tebakan beralasan", "Terkait jumlah ukur sejak ganti stylus. Dipendekkan dari 10-30 hari: dengan 10-30 hari mesin Contour berlabel menurun sekitar 55% waktu", "perlu verifikasi")
    add("degradasi", "lead_contour_calibration_drift", "20-40", "hari", "Contour", "E", "tebakan beralasan", "Terkait hari sejak kalibrasi", "perlu verifikasi")
    add("degradasi", "degradation_shapes", "bertahap; berkala; mendadak", "", "semua", "E", "keputusan desain", "Sesuai jenis penyebab fisik")

    # --- fakta XML asli
    add("xml", "cmm_pathposition_format", "satu angka", "", "CMM", "A", "CMM1.xml", "Berbeda dengan Contour (tiga angka)")
    add("xml", "contour_pathposition_format", "tiga angka X Y Z dalam satu string", "", "Contour", "A", "Contour.xml")
    add("xml", "cmm_part_temperature", "nilai 0, tidak terbarui sejak 2025-10-26; tidak dipakai", "", "CMM", "A", "CMM1.xml", "Suhu ruang pada dataset berasal dari sensor dummy")
    add("xml", "cmm_timestamp_offset", "-7 jam hanya untuk timestamp adaptor (presisi milidetik); timestamp Agent (presisi mikrodetik) sudah UTC", "", "CMM", "A",
        "CMM1.xml: selisih timestamp vs creationTime header, dan vs nilai ProcessTime (22:16:03 vs 05:16:03)", "Didukung dua pemeriksaan silang; tetap konfirmasi bila ada akses Agent", "perlu verifikasi")
    if cmm and cmm.get("cycle_ratio"):
        add("xml", "cmm_cycle_time_ratio_observed", cmm["cycle_ratio"], "rasio", "CMM", "A", "CMM1.xml: (End-Start)/(ExpectedEnd-Start)",
            "Satu sampel. Operator mungkin menjeda; sebaran sebenarnya butuh /sample dari agent. Dipakai sebagai titik pusat sinyal cycle_time_ratio", "perlu verifikasi")
    for tag, info, mesin in (("cmm", cmm, "CMM"), ("contour", ctr, "Contour")):
        if info:
            add("xml", f"{tag}_mtconnect_namespace", info["namespace"], "", mesin, "A", f"{mesin} XML")
            add("xml", f"{tag}_agent_version", info["version"], "", mesin, "A", f"{mesin} XML", f"device: {info.get('device')}")
            add("xml", f"{tag}_buffer", f"bufferSize {info['bufferSize']}, sequence {info['firstSequence']}-{info['lastSequence']}", "", mesin, "A", f"{mesin} XML", "Buffer Agent melingkar: riwayat panjang tidak bisa diambil dari Agent")
    return A


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="dataset.db")
    ap.add_argument("--cmm", default="CMM1.xml")
    ap.add_argument("--contour", default="Contour.xml")
    a = ap.parse_args()
    cmm, ctr = baca_xml(a.cmm), baca_xml(a.contour)

    machines = [
        ("CMM1", "CMM", "CMM 1 (Mitutoyo Crysta-Apex V)", json.dumps({
            "merek": "Mitutoyo", "seri": "Crysta-Apex V", "seri_lengkap": "belum dipastikan (catatan tulisan tangan: 'V 9?')",
            "probe": "Renishaw SP25M, modul SM25-2 (dari catatan; SM25-2 adalah modul scanning SP25M)",
            "xml_device": (cmm or {}).get("device"), "mtconnect": (cmm or {}).get("namespace"),
            "agent_version": (cmm or {}).get("version"), "sender": (cmm or {}).get("sender"),
            "kalibrasi_interval_hari": 180, "kalibrasi_interval_status": "asumsi (tingkat bukti E)",
            "xml_asli": True, "jumlah_unit_cmm_nyata": "belum dipastikan (ingatan: 2 unit); hanya CMM1 yang punya XML dan catatan perbaikan"}, ensure_ascii=False)),
        ("CONTOUR1", "Contour", "Contour 1 (Mitutoyo Formtracer SV-C4500)", json.dumps({
            "merek": "Mitutoyo", "seri": "Formtracer SV-C4500", "varian_cnc": "belum dipastikan",
            "xml_device": (ctr or {}).get("device"), "mtconnect": (ctr or {}).get("namespace"),
            "agent_version": (ctr or {}).get("version"), "sender": (ctr or {}).get("sender"),
            "kalibrasi_interval_hari": 90, "kalibrasi_interval_status": "dari catatan (tingkat bukti B)",
            "xml_asli": True, "jumlah_unit_contour_nyata": "belum dipastikan (ingatan: 3 atau 4 unit); hanya CONTOUR1 yang punya XML; belum ada riwayat perbaikan Contour"}, ensure_ascii=False)),
    ]

    con = sqlite3.connect(a.db)
    catatan, salah = periksa_prior(con)
    for c in catatan:
        print("  catatan:", c)
    if salah:
        print("GAGAL, tidak ada yang diubah. Nomor kejadian untuk cause_priors tidak cocok dengan repair_events:")
        for x in salah:
            print("  -", x)
        print("  Perbaiki daftar PRIORS di bangun_fondasi.py (atau urutan nomor di Excel), lalu jalankan ulang.")
        con.close()
        sys.exit(1)
    try:
        with con:
            con.executescript(SCHEMA)
            con.executemany("INSERT INTO machines VALUES (?,?,?,?)", machines)
            con.executemany("INSERT INTO evidence_levels VALUES (?,?,?)", EVIDENCE)
            con.executemany("INSERT INTO cause_groups VALUES (?,?,?,?,?,?)", CAUSE_GROUPS)
            con.executemany("""INSERT INTO assumptions (category, parameter, value, unit, applies_to, evidence_level,
                source, notes, status, version) VALUES (?,?,?,?,?,?,?,?,?,?)""", daftar_asumsi(cmm, ctr))
            for eid, plist, dasar, _kata in PRIORS:
                assert abs(sum(p for _, p in plist) - 1.0) < 1e-9, f"peluang kejadian {eid} tidak berjumlah 1"
                for g, p in plist:
                    con.execute("INSERT INTO cause_priors (event_id, cause_group_id, probability, evidence_level, basis) "
                                "VALUES (?,?,?,?,?)", (eid, g, p, "E", dasar))
        n = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
             for t in ("machines", "evidence_levels", "cause_groups", "assumptions", "cause_priors")}
        print("OK:", n)
    finally:
        con.close()


if __name__ == "__main__":
    main()
