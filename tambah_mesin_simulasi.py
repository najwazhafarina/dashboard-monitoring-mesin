"""Menambah 2 mesin SIMULASI ke dataset.db supaya dashboard punya 4 mesin: CMM2 dan CONTOUR2 (LENGKAP dengan skenario).
Cara kerja: seluruh data CMM1 dan CONTOUR1 disalin lalu waktunya digeser (CMM2 +14 hari, CONTOUR2 +21 hari, kelipatan 7 supaya pola hari kerja tetap).
Jadi kejadian (mesin menurun, berhenti, kalibrasi) jatuh di tanggal yang berbeda dari mesin asalnya. Model yang dipakai adalah model mesin asal (jenis mesin sama).

Yang disalin (versi 2, semua tabel per-mesin, sehingga cek_generator, cek_fitur, dan cek_label lolos untuk keempat mesin):
  * synthetic_signals    SEMUA sinyal (status, kualitas, getaran, jitter, suhu, dst.), timestamp_raw dihitung ulang (= waktu UTC baru + 7 jam, hanya di sinyal yang asalnya punya)
  * scenario_log         jadwal skenario (kegagalan, kalibrasi, drift, dst.) dengan id baru (CMM1-0001 -> CMM2-0001) dan semua waktu digeser
  * data_quality_events  catatan data hilang, nilai basi, counter reset, zona waktu adaptor (waktu digeser; hitungan baris dihitung ulang bila terpotong batas data)
  * synthetic_features, feature_baselines, experiment_labels, experiment_window_labels, dan catatan run (generator_run, feature_run, label_run)
Batas data: sinyal dipotong tepat di akhir jendela fitur 4 jam terakhir yang lengkap, supaya jumlah jendela sinyal = jumlah jendela fitur.
Kelanjutan live mesin turunan = kelanjutan mesin asal yang digeser sama (lihat generator_live.py), jadi skenario di data live ikut nyambung.
Catatan jujur: ini DATA TURUNAN, bukan mesin baru yang nyata. Model sudah pernah melihat pola ini, jadi prediksinya cenderung lebih bagus dari kenyataan.
Pemakaian dari folder magang_ahm:
    python tambah_mesin_simulasi.py
    python -m backend.seed          (daftarkan mesin baru ke backend.db)
    python muat_demo.py             (isi sinyal dan prediksi untuk semua mesin)
Aman dijalankan berulang: data turunan lama (termasuk versi 1 yang tidak lengkap) dihapus dulu, lalu dibangun ulang dari mesin asal.
Kalau jalankan_semua.py --bersih dijalankan lagi, mesin turunan ikut hilang; jalankan skrip ini lagi sesudahnya."""
import argparse
import json
import os
import shutil
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
ap.add_argument("--db", default=os.path.join(HERE, "dataset.db"))
ap.add_argument("--models", default=os.path.join(HERE, "models"))
a = ap.parse_args()

BARU = [("CMM2", "CMM1", 14, "CMM 2"), ("CONTOUR2", "CONTOUR1", 21, "Contour 2")]
FMT = "'%Y-%m-%dT%H:%M:%SZ'"
EVENT_HILANG = ("adapter_putus", "sensor_putus", "unavailable_acak")


def geser(kolom, hari):
    return f"strftime({FMT}, {kolom}, '+{hari} days')"


def geser_boleh_null(kolom, hari):
    return f"CASE WHEN {kolom} IS NULL THEN NULL ELSE {geser(kolom, hari)} END"


con = sqlite3.connect(a.db)
con.execute("PRAGMA foreign_keys=ON")
asal_semua = tuple(b[1] for b in BARU)
akhir = con.execute(f"SELECT MAX(timestamp_utc) FROM synthetic_signals WHERE machine_id IN ({','.join('?' * len(asal_semua))})", asal_semua).fetchone()[0]
if not akhir:
    sys.exit("synthetic_signals kosong untuk mesin asal. Jalankan jalankan_semua.py dulu.")
print("Data terakhir di dataset:", akhir)

for kode, asal, hari, nama in BARU:
    if not con.execute("SELECT 1 FROM machines WHERE machine_id=?", (asal,)).fetchone():
        sys.exit(f"Mesin asal {asal} tidak ada di dataset.db")
    tipe, unit = con.execute("SELECT machine_type, unit_name FROM machines WHERE machine_id=?", (asal,)).fetchone()
    meta = json.dumps({"simulasi_turunan": True, "asal": asal, "geser_hari": hari,
                       "catatan": f"SIMULASI: salinan data {asal} yang digeser {hari} hari. Bukan mesin nyata."}, ensure_ascii=False)

    # ---- bersihkan data turunan lama (anak dulu, supaya kunci asing aman), lalu daftarkan mesinnya
    for t in ("experiment_window_labels", "experiment_labels", "synthetic_features", "feature_baselines", "synthetic_signals", "data_quality_events",
              "scenario_log", "generator_run", "feature_run", "label_run", "generator_state"):
        con.execute(f"DELETE FROM {t} WHERE machine_id=?", (kode,))
    con.execute("INSERT OR IGNORE INTO machines(machine_id, machine_type, unit_name, metadata) VALUES (?,?,?,?)", (kode, tipe, f"{nama} (simulasi, turunan {asal})", meta))

    # ---- batas data: akhir jendela fitur lengkap yang terakhir (waktu sudah digeser)
    batas = con.execute(f"SELECT MAX({geser('window_end_utc', hari)}) FROM synthetic_features WHERE machine_id=? AND {geser('window_end_utc', hari)}<=?", (asal, akhir)).fetchone()[0]
    if not batas:
        sys.exit(f"{asal}: tidak ada jendela fitur. Jalankan bangun_fitur.py dulu.")

    # ---- 1. jadwal skenario (id baru: CMM1-0001 -> CMM2-0001)
    nid = f"? || substr(scenario_id, length('{asal}') + 1)"
    n_sk = con.execute(
        f"INSERT INTO scenario_log(scenario_id, machine_id, type, cause_group_id, variant, template_id, ref_event_id, cause_source, start_time_utc, peak_time_utc, stop_start_utc, stop_end_utc, "
        f"end_time_utc, lead_days, abrupt, label_condition, severity, seed, status, params_json) "
        f"SELECT {nid}, ?, type, cause_group_id, variant, template_id, ref_event_id, cause_source, {geser('start_time_utc', hari)}, {geser_boleh_null('peak_time_utc', hari)}, "
        f"{geser_boleh_null('stop_start_utc', hari)}, {geser_boleh_null('stop_end_utc', hari)}, {geser('end_time_utc', hari)}, lead_days, abrupt, label_condition, severity, seed, "
        f"CASE WHEN {geser('end_time_utc', hari)} < ? THEN 'selesai' ELSE 'terjadwal' END, params_json "
        f"FROM scenario_log WHERE machine_id=?", (kode, kode, batas, asal)).rowcount
    sid_baru = f"? || substr(scenario_id, length('{asal}') + 1)"

    # ---- 2. sinyal: semua sinyal, dipotong di `batas`; timestamp_raw dihitung ulang
    n_s = con.execute(
        f"INSERT INTO synthetic_signals(machine_id, timestamp_utc, signal_name, value_num, value_text, unit, scenario_id, data_source, timestamp_raw) "
        f"SELECT ?, {geser('timestamp_utc', hari)}, signal_name, value_num, value_text, unit, CASE WHEN scenario_id IS NULL THEN NULL ELSE {sid_baru} END, data_source, "
        f"CASE WHEN timestamp_raw IS NULL THEN NULL ELSE strftime({FMT}, timestamp_utc, '+{hari} days', '+7 hours') END "
        f"FROM synthetic_signals WHERE machine_id=? AND {geser('timestamp_utc', hari)}<?", (kode, kode, asal, batas)).rowcount

    # ---- 3. catatan kualitas data (data hilang, basi, counter reset, zona waktu)
    awal = con.execute("SELECT MIN(timestamp_utc) FROM synthetic_signals WHERE machine_id=?", (kode,)).fetchone()[0]
    terakhir = con.execute("SELECT MAX(timestamp_utc) FROM synthetic_signals WHERE machine_id=?", (kode,)).fetchone()[0]
    daftar, n_potong = [], 0
    UNAV = "machine_id=? AND signal_name=? AND value_text='UNAVAILABLE' AND timestamp_utc BETWEEN ? AND ?"
    for e in con.execute("SELECT type, scope, signal_name, start_time_utc, end_time_utc, n_rows, params_json FROM data_quality_events WHERE machine_id=? ORDER BY quality_event_id", (asal,)).fetchall():
        tipe_e, scope, sinyal, st, en, n_rows, pj = e
        st2, en2 = con.execute(f"SELECT {geser('?', hari)}, {geser('?', hari)}", (st, en)).fetchone()
        if st2 >= terakhir or st2 < awal:
            continue
        terpotong = en2 > terakhir
        if terpotong:                          # terpotong batas data: akhir diratakan ke titik data terakhir, hitungan baris dihitung ulang dari sinyal yang benar-benar ada
            en2 = terakhir
            n_potong += 1
            if tipe_e == "zona_waktu_adaptor":
                n_rows = con.execute("SELECT COUNT(*) FROM synthetic_signals WHERE machine_id=? AND timestamp_raw IS NOT NULL AND timestamp_utc BETWEEN ? AND ?", (kode, st2, en2)).fetchone()[0]
            elif tipe_e in ("adapter_putus", "sensor_putus"):      # putus = semua baris sinyal yang terkena hilang sepanjang jendela
                nama_hilang = [sinyal] if sinyal else [r[0] for r in con.execute("SELECT DISTINCT signal_name FROM synthetic_signals WHERE machine_id=? AND value_text='UNAVAILABLE' AND timestamp_utc BETWEEN ? AND ?", (asal, st, en))]
                n_rows = sum(con.execute(f"SELECT COUNT(*) FROM synthetic_signals WHERE {UNAV}", (kode, n, st2, en2)).fetchone()[0] for n in nama_hilang)
            elif tipe_e == "nilai_basi" and sinyal:
                n_rows = con.execute("SELECT COUNT(*) FROM synthetic_signals WHERE machine_id=? AND signal_name=? AND timestamp_utc BETWEEN ? AND ?", (kode, sinyal, st2, en2)).fetchone()[0]
            # unavailable_acak: dihitung di bawah, sesudah semua kejadian putus selesai (jendelanya biasa selebar seluruh data dan tumpang tindih dengan kejadian putus)
        daftar.append([tipe_e, scope, sinyal, st2, en2, n_rows, pj, terpotong])
    # unavailable_acak: baris hilang acak pada satu sinyal = seluruh baris UNAVAILABLE sinyal itu dikurangi yang dimiliki kejadian putus (adaptor atau sensor) pada sinyal yang sama
    putus = [d for d in daftar if d[0] in ("adapter_putus", "sensor_putus")]
    for d in daftar:
        if d[0] == "unavailable_acak" and d[7] and d[2]:
            total = con.execute(f"SELECT COUNT(*) FROM synthetic_signals WHERE {UNAV}", (kode, d[2], d[3], d[4])).fetchone()[0]
            milik = 0
            for p_ in putus:
                if p_[2] and p_[2] != d[2]:
                    continue
                if not p_[2] and not con.execute("SELECT 1 FROM synthetic_signals WHERE machine_id=? AND signal_name=? AND timestamp_utc=? AND value_text='UNAVAILABLE'", (kode, d[2], p_[3])).fetchone():
                    continue                    # kejadian kelompok yang tidak mencakup sinyal ini
                milik += con.execute(f"SELECT COUNT(*) FROM synthetic_signals WHERE {UNAV}", (kode, d[2], max(p_[3], d[3]), min(p_[4], d[4]))).fetchone()[0]
            d[5] = max(0, total - milik)
    n_unav = con.execute("SELECT COUNT(*) FROM synthetic_signals WHERE machine_id=? AND value_text='UNAVAILABLE'", (kode,)).fetchone()[0]
    sisa = n_unav - sum(d[5] for d in daftar if d[0] in EVENT_HILANG)
    if sisa:                                    # seharusnya 0; bila tidak, laporkan apa adanya (jangan disembunyikan)
        print(f"  PERINGATAN: total baris UNAVAILABLE ({n_unav}) berbeda {sisa:+d} dari jumlah n_rows kejadian")
    for d in daftar:
        con.execute("INSERT INTO data_quality_events(machine_id, type, scope, signal_name, start_time_utc, end_time_utc, n_rows, params_json) VALUES (?,?,?,?,?,?,?,?)", (kode, *d[:7]))
    n_dq = len(daftar)

    # ---- 4. fitur jendela 4 jam dan baseline-nya
    n_f = con.execute(
        f"INSERT INTO synthetic_features(machine_id, window_start_utc, window_end_utc, feature_name, feature_value, scenario_id, source_provenance) "
        f"SELECT ?, {geser('window_start_utc', hari)}, {geser('window_end_utc', hari)}, feature_name, feature_value, CASE WHEN scenario_id IS NULL THEN NULL ELSE {sid_baru} END, source_provenance "
        f"FROM synthetic_features WHERE machine_id=? AND {geser('window_end_utc', hari)}<=?", (kode, kode, asal, batas)).rowcount
    con.execute(
        f"INSERT INTO feature_baselines(machine_id, epoch_start_utc, mode, signal_name, n, mean, sd, status) "
        f"SELECT ?, {geser('epoch_start_utc', hari)}, mode, signal_name, n, mean, sd, status FROM feature_baselines WHERE machine_id=?", (kode, asal))

    # ---- 5. label: segmen (id baru dipetakan) lalu label jendela
    peta = {}
    for r in con.execute(f"SELECT label_id, scenario_id, calibration_id, {geser('segment_start_utc', hari)}, {geser('segment_end_utc', hari)}, condition, target_value, target_unit, label_source, label_scope "
                         f"FROM experiment_labels WHERE machine_id=? ORDER BY label_id", (asal,)).fetchall():
        sid = None if r[1] is None else kode + r[1][len(asal):]
        cur = con.execute("INSERT INTO experiment_labels(scenario_id, calibration_id, machine_id, segment_start_utc, segment_end_utc, condition, target_value, target_unit, label_source, label_scope) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?)", (sid, r[2], kode, r[3], r[4], r[5], r[6], r[7], r[8], r[9]))
        peta[r[0]] = cur.lastrowid
    n_l = 0
    for r in con.execute(f"SELECT {geser('window_start_utc', hari)}, {geser('window_end_utc', hari)}, condition, label_id, scenario_id, label_scope, target_value, target_unit, is_failure_path "
                         f"FROM experiment_window_labels WHERE machine_id=? AND {geser('window_end_utc', hari)}<=?", (asal, batas)).fetchall():
        con.execute("INSERT INTO experiment_window_labels(machine_id, window_start_utc, window_end_utc, condition, label_id, scenario_id, label_scope, target_value, target_unit, is_failure_path) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)", (kode, r[0], r[1], r[2], peta.get(r[3]), None if r[4] is None else kode + r[4][len(asal):], r[5], r[6], r[7], r[8]))
        n_l += 1

    # ---- 6. catatan run (supaya pemeriksaan "tidak basi" membandingkan hal yang sama dengan mesin asal)
    for t, kol in (("generator_run", "started_at, version, seed, window_start, window_end, n_rows, n_scenarios, notes"),
                   ("feature_run", "started_at, version, n_windows, n_features, generator_version, generator_seed, notes"),
                   ("label_run", "started_at, version, n_segments, n_windows, generator_version, generator_seed")):
        con.execute(f"INSERT INTO {t}(machine_id, {kol}) SELECT ?, {kol} FROM {t} WHERE machine_id=?", (kode, asal))
    con.commit()
    print(f"{kode} (dari {asal}, +{hari} hari): +{n_s} sinyal, +{n_sk} skenario, +{n_dq} kejadian kualitas data ({n_potong} terpotong batas), +{n_f} fitur, +{len(peta)} segmen, +{n_l} label jendela")
    print(f"  data {awal} .. {terakhir}")
    for awalan in ("final_", "rul_"):
        src, dst = os.path.join(a.models, f"{awalan}{asal}.joblib"), os.path.join(a.models, f"{awalan}{kode}.joblib")
        if os.path.exists(src) and not os.path.exists(dst):
            shutil.copyfile(src, dst)
            print(f"  model disalin: {os.path.basename(dst)}")
con.execute("PRAGMA foreign_key_check")
bad = con.execute("PRAGMA foreign_key_check").fetchall()
con.close()
if bad:
    print(f"PERINGATAN: {len(bad)} pelanggaran kunci asing, mis. {bad[0]}")
print("Selesai. Lanjut:  python -m backend.seed   lalu   python muat_demo.py")