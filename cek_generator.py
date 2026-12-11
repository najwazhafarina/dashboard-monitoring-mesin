"""
Pemeriksa hasil generator_historis.py.   Pemakaian: python cek_generator.py [--db dataset.db]
Hanya membaca database. Keluar dengan kode 1 kalau ada pemeriksaan yang gagal.
"""
import argparse
import os
import sqlite3
import sys
from datetime import datetime, timedelta

WIB = timedelta(hours=7)
FMT = "%Y-%m-%dT%H:%M:%SZ"
gagal = 0


def cek(judul, masalah):
    global gagal
    m = list(masalah)
    if m:
        gagal += 1
        print(f"[GAGAL] {judul}")
        for x in m[:6]:
            print("        -", x)
        if len(m) > 6:
            print(f"        ... dan {len(m) - 6} lainnya")
    else:
        print(f"[ OK  ] {judul}")


def info(t):
    print(f"[ info] {t}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    a = ap.parse_args()
    con = sqlite3.connect(a.db)
    n = con.execute("SELECT COUNT(*) FROM synthetic_signals").fetchone()[0]
    if n == 0:
        sys.exit("synthetic_signals kosong. Jalankan generator_historis.py dulu.")
    cfg = {k: v for k, v in con.execute("SELECT key, value FROM generator_config WHERE machine_id IS NULL")}
    h0, h1 = (int(x.split(":")[0]) for x in cfg["operating_hours"].split("-"))
    mtype = dict(con.execute("SELECT machine_id, machine_type FROM machines"))

    cek("Kunci asing (FK) tabel hasil generator", (str(r) for r in con.execute("PRAGMA foreign_key_check")))
    cek("Semua timestamp jatuh di hari dan jam operasi (WIB, Senin-Sabtu, kelipatan 10 menit)",
        (f"{r[0]} {r[1]}" for r in con.execute(
            """SELECT machine_id, timestamp_utc FROM synthetic_signals
               WHERE CAST(strftime('%H', datetime(timestamp_utc, '+7 hours')) AS INTEGER) NOT BETWEEN ? AND ?
                  OR strftime('%w', datetime(timestamp_utc, '+7 hours')) = '0'
                  OR CAST(strftime('%M', timestamp_utc) AS INTEGER) % 10 != 0 LIMIT 20""", (h0, h1 - 1))))
    cek("Nama sinyal ada di signal_catalog untuk jenis mesinnya", (
        f"{r[0]}/{r[1]}" for r in con.execute(
            """SELECT DISTINCT s.machine_id, s.signal_name FROM synthetic_signals s JOIN machines m USING(machine_id)
               LEFT JOIN signal_catalog k ON k.machine_type=m.machine_type AND k.signal_name=s.signal_name WHERE k.signal_id IS NULL""")))
    cek("data_source cocok dengan origin (mirip_xml/turunan_xml -> xml_like, sensor_tambahan -> sensor_tambahan)", (
        f"{r[0]}/{r[1]}: {r[2]} vs {r[3]}" for r in con.execute(
            """SELECT DISTINCT s.machine_id, s.signal_name, s.data_source, k.origin FROM synthetic_signals s
               JOIN machines m USING(machine_id) JOIN signal_catalog k ON k.machine_type=m.machine_type AND k.signal_name=s.signal_name
               WHERE (k.origin='sensor_tambahan') != (s.data_source='sensor_tambahan')""")))
    cek("Nilai angka di dalam valid_min dan valid_max", (
        f"{r[0]}/{r[1]}: {r[2]} baris di luar batas" for r in con.execute(
            """SELECT s.machine_id, s.signal_name, COUNT(*) FROM synthetic_signals s JOIN machines m USING(machine_id)
               JOIN signal_catalog k ON k.machine_type=m.machine_type AND k.signal_name=s.signal_name
               WHERE s.value_num IS NOT NULL AND ((k.valid_min IS NOT NULL AND s.value_num < k.valid_min - 1e-9)
                  OR (k.valid_max IS NOT NULL AND s.value_num > k.valid_max + 1e-9)) GROUP BY 1,2""")))
    cek("Nilai teks termasuk allowed_values", (
        f"{r[0]}/{r[1]}: '{r[2]}'" for r in con.execute(
            """SELECT DISTINCT s.machine_id, s.signal_name, s.value_text FROM synthetic_signals s JOIN machines m USING(machine_id)
               JOIN signal_catalog k ON k.machine_type=m.machine_type AND k.signal_name=s.signal_name
               WHERE s.value_text IS NOT NULL AND s.value_text != 'UNAVAILABLE' AND k.allowed_values IS NOT NULL
                 AND instr(',' || k.allowed_values || ',', ',' || s.value_text || ',') = 0""")))
    cek("characteristics_good + characteristics_bad = characteristics_all", (
        f"{r[0]} {r[1]}" for r in con.execute(
            """SELECT a.machine_id, a.timestamp_utc FROM synthetic_signals a
               JOIN synthetic_signals g ON g.machine_id=a.machine_id AND g.timestamp_utc=a.timestamp_utc AND g.signal_name='characteristics_good'
               JOIN synthetic_signals b ON b.machine_id=a.machine_id AND b.timestamp_utc=a.timestamp_utc AND b.signal_name='characteristics_bad'
               WHERE a.signal_name='characteristics_all' AND g.value_num + b.value_num != a.value_num LIMIT 10""")))
    cek("scenario_id di sinyal ada di scenario_log", (
        r[0] for r in con.execute("""SELECT DISTINCT s.scenario_id FROM synthetic_signals s LEFT JOIN scenario_log l ON l.scenario_id=s.scenario_id
                                     WHERE s.scenario_id IS NOT NULL AND l.scenario_id IS NULL""")))

    sc = con.execute("""SELECT scenario_id, machine_id, type, start_time_utc, peak_time_utc, stop_start_utc, stop_end_utc, end_time_utc,
                               lead_days, ref_event_id, cause_source, status FROM scenario_log ORDER BY machine_id, start_time_utc""").fetchall()
    P = lambda s: None if s is None else datetime.strptime(s, FMT)
    cek("Awal henti tiap skenario berhenti tepat di kelipatan 10 menit (sejajar interval sinyal) dan sama dengan puncaknya", (
        f"{r[0]}: puncak {r[4]}, henti {r[5]}" for r in sc
        if r[5] is not None and (P(r[5]).second != 0 or P(r[5]).minute % 10 != 0 or r[4] != r[5])))
    cek("Urutan waktu skenario: mulai <= puncak <= akhir, henti di dalam rentang", (
        r[0] for r in sc if not (P(r[3]) <= P(r[4]) <= P(r[7]) and (r[5] is None or P(r[4]) <= P(r[5]) <= P(r[6]) <= P(r[7])))))

    # jumlah interval operasi yang seharusnya STOPPED = gabungan jendela henti
    bad = []
    for mid in mtype:
        wins = sorted((P(r[5]), P(r[6])) for r in sc if r[1] == mid and r[5])
        last = con.execute("SELECT MAX(timestamp_utc) FROM synthetic_signals WHERE machine_id=?", (mid,)).fetchone()[0]
        first = con.execute("SELECT MIN(timestamp_utc) FROM synthetic_signals WHERE machine_id=?", (mid,)).fetchone()[0]
        lo, hi = P(first), P(last)
        expected = set()
        for a_, b_ in wins:
            t = a_.replace(minute=(a_.minute // 10) * 10, second=0)
            if t < a_:
                t += timedelta(minutes=10)
            while t < b_:
                w = t + WIB
                if lo <= t <= hi and h0 <= w.hour < h1 and w.weekday() != 6:
                    expected.add(t)
                t += timedelta(minutes=10)
        got = {P(r[0]) for r in con.execute("SELECT timestamp_utc FROM synthetic_signals WHERE machine_id=? AND signal_name='execution' AND value_text='STOPPED'", (mid,))}
        hilang = {P(r[0]) for r in con.execute("SELECT timestamp_utc FROM synthetic_signals WHERE machine_id=? AND signal_name='execution' AND value_text='UNAVAILABLE'", (mid,))}
        if not got <= expected or not (expected - got) <= hilang:
            bad.append(f"{mid}: STOPPED di sinyal {len(got)} interval, dari jendela henti di scenario_log {len(expected)} interval, execution UNAVAILABLE {len(hilang)}")
    cek("execution=STOPPED sama dengan jendela henti di scenario_log (selisihnya hanya interval saat adaptor terputus / UNAVAILABLE)", bad)
    cek("Saat STOPPED tidak ada sinyal ukur (karakteristik, posisi, jitter, error ukur)", (
        f"{r[0]} {r[1]}" for r in con.execute(
            """SELECT s.machine_id, s.signal_name FROM synthetic_signals s JOIN synthetic_signals e ON e.machine_id=s.machine_id AND e.timestamp_utc=s.timestamp_utc
               AND e.signal_name='execution' AND e.value_text='STOPPED'
               WHERE s.signal_name LIKE 'characteristics%' OR s.signal_name LIKE 'path_position%' OR s.signal_name LIKE 'pos_jitter%'
                  OR s.signal_name LIKE '%_err_%' OR s.signal_name='cycle_time_ratio' LIMIT 5""")))

    # lead_cap_rule: tanda kegagalan tidak boleh mulai sebelum kegagalan sebelumnya selesai
    bad = []
    for mid in mtype:
        rows = [r for r in sc if r[1] == mid and r[2] in ("kegagalan", "non_mekanis", "lingkungan_berhenti")]
        for prev, cur in zip(rows, rows[1:]):
            if P(cur[3]) < P(prev[7]) and cur[8] and cur[8] > 0.0:
                bad.append(f"{cur[0]} mulai {cur[3]} sebelum {prev[0]} selesai {prev[7]}")
    cek("lead_cap_rule: tanda kegagalan tidak tumpang tindih dengan kegagalan sebelumnya", bad)
    cek("Kalibrasi berkala jatuh Senin-Jumat", (
        r[0] for r in sc if r[2] == "kalibrasi_terjadwal" and r[10] == "jadwal_berkala" and (P(r[3]) + WIB).weekday() > 4))
    real_cal = {r[0] for r in con.execute("SELECT event_id FROM repair_events WHERE event_type='kalibrasi'")}
    cek("Setiap kalibrasi di Excel punya skenario kalibrasi", (
        f"kejadian {e}" for e in real_cal if not any(r[9] == e and r[2] == "kalibrasi_terjadwal" for r in sc)))
    cek("Setiap kalibrasi nyata yang punya hasil (calibration_results) punya drift kalibrasi", (
        f"kejadian {e}" for (e,) in con.execute("SELECT DISTINCT event_id FROM calibration_results WHERE tolerance > 0")
        if not any(r[9] == e and r[2] == "drift_kalibrasi" for r in sc)))
    import json
    neg = []
    for sid_, pj in con.execute("SELECT scenario_id, params_json FROM scenario_log WHERE type='drift_kalibrasi'"):
        for e in json.loads(pj).get("effects", []):
            if e.get("effect") == "drift" and e.get("mag", 0) < 0 and con.execute(
                    "SELECT 1 FROM signal_catalog WHERE signal_name=? AND valid_min IS NOT NULL LIMIT 1", (e["signal"],)).fetchone():
                neg.append(f"{sid_}: {e['signal']} drift {e['mag']:.3g}")
    cek("Drift pada sinyal yang tidak boleh negatif (besar error) tidak pernah menurunkan nilai", neg)
    short = []
    for r in sc:
        if r[2] == "drift_kalibrasi" and r[8] is not None:
            prev = [x for x in sc if x[1] == r[1] and x[2] == "kalibrasi_terjadwal" and x[3] < r[3]]
            if prev and r[8] < 14 and (P(r[3]) - P(prev[-1][7])).days > 25:
                short.append(f"{r[0]}: lead {r[8]:.1f} hari padahal jarak ke kalibrasi sebelumnya cukup")
    cek("Drift tidak terpotong pendek tanpa alasan (lead >= 14 hari kalau jarak ke kalibrasi sebelumnya > 25 hari)", short)
    anch = {r[0] for r in con.execute("SELECT event_id FROM repair_events WHERE event_type NOT IN ('kalibrasi')")}
    cek("Setiap kejadian non-kalibrasi di Excel punya skenario (kecuali yang dicatat dilewati)", (
        f"kejadian {e}" for e in anch if not any(r[9] == e and r[2] in ("kegagalan", "non_mekanis", "lingkungan_berhenti") for r in sc)))

    # --- kekacauan data (generator versi 3.1)
    ada_dq = con.execute("SELECT 1 FROM sqlite_master WHERE name='data_quality_events'").fetchone()
    cek("Tabel data_quality_events ada (jalankan generator_historis.py versi 3.1)", [] if ada_dq else ["tabel tidak ada"])
    if ada_dq:
        sal = []
        for mid in mtype:
            n_un = con.execute("SELECT COUNT(*) FROM synthetic_signals WHERE machine_id=? AND value_text='UNAVAILABLE'", (mid,)).fetchone()[0]
            n_log = con.execute("SELECT COALESCE(SUM(n_rows),0) FROM data_quality_events WHERE machine_id=? AND type IN ('adapter_putus','sensor_putus','unavailable_acak')", (mid,)).fetchone()[0]
            if n_un != n_log:
                sal.append(f"{mid}: {n_un} baris UNAVAILABLE di sinyal, {n_log} di data_quality_events")
        cek("Setiap baris UNAVAILABLE tercatat di data_quality_events (jumlahnya sama)", sal)
        cek("UNAVAILABLE tidak punya angka, dan tidak ada baris kosong", (
            f"{r[0]} {r[1]} {r[2]}" for r in con.execute(
                "SELECT machine_id, timestamp_utc, signal_name FROM synthetic_signals WHERE (value_text='UNAVAILABLE' AND value_num IS NOT NULL) LIMIT 5")))
        cek("timestamp_raw hanya ada di sinyal mirip XML CMM dan selalu = timestamp_utc + 7 jam", (
            f"{r[0]} {r[1]} {r[2]}: raw {r[3]}" for r in con.execute(
                """SELECT s.machine_id, s.timestamp_utc, s.signal_name, s.timestamp_raw FROM synthetic_signals s
                   JOIN machines m USING(machine_id) JOIN signal_catalog k ON k.machine_type=m.machine_type AND k.signal_name=s.signal_name
                   WHERE (s.timestamp_raw IS NOT NULL) != (m.machine_type='CMM' AND k.origin='mirip_xml')
                      OR (s.timestamp_raw IS NOT NULL AND s.timestamp_raw != strftime('%Y-%m-%dT%H:%M:%SZ', datetime(s.timestamp_utc, '+7 hours'))) LIMIT 5""")))
        cek("Nilai basi: tiap kejadian nilai_basi membeku pada satu nilai", (
            f"{r[0]} {r[1]} {r[2]}: {r[3]} nilai berbeda" for r in con.execute(
                """SELECT e.machine_id, e.signal_name, e.start_time_utc,
                          (SELECT COUNT(DISTINCT s.value_num) FROM synthetic_signals s WHERE s.machine_id=e.machine_id AND s.signal_name=e.signal_name
                             AND s.timestamp_utc BETWEEN e.start_time_utc AND e.end_time_utc AND s.value_num IS NOT NULL) AS n
                   FROM data_quality_events e WHERE e.type='nilai_basi' AND n > 1 LIMIT 5""")))
        cek("Counter reset: stylus_travel_m bernilai 0 tepat di saat reset", (
            f"{r[0]} {r[1]}: {r[2]}" for r in con.execute(
                """SELECT e.machine_id, e.start_time_utc, s.value_num FROM data_quality_events e
                   JOIN synthetic_signals s ON s.machine_id=e.machine_id AND s.timestamp_utc=e.start_time_utc AND s.signal_name='stylus_travel_m'
                   WHERE e.type='counter_reset' AND ABS(s.value_num) > 1e-6 LIMIT 5""")))
        cek("Counter reset tidak membuat jarak tempuh negatif", (
            f"{r[0]} {r[1]}" for r in con.execute(
                "SELECT machine_id, timestamp_utc FROM synthetic_signals WHERE signal_name='stylus_travel_m' AND value_num < 0 LIMIT 5")))
        for r in con.execute("SELECT machine_id, type, COUNT(*), SUM(n_rows) FROM data_quality_events GROUP BY 1,2 ORDER BY 1,2"):
            info(f"kekacauan {r[0]}: {r[1]} = {r[2]} kejadian, {r[3]} baris")
        for r in con.execute(
                """SELECT s.machine_id, ROUND(100.0*SUM(s.value_text='UNAVAILABLE')/COUNT(*), 2) FROM synthetic_signals s GROUP BY 1"""):
            info(f"{r[0]}: {r[1]} persen baris sinyal berstatus UNAVAILABLE")

    # interval kegagalan acak
    ds = []
    for mid in mtype:
        rows = [P(r[5]) for r in sc if r[1] == mid and r[2] in ("kegagalan", "lingkungan_berhenti") and r[10] == "campuran_diundi"]
        ds += [(b - a).days for a, b in zip(rows, rows[1:])]
    if ds:
        info(f"Jarak antar kegagalan acak (hari): min {min(ds)}, median {sorted(ds)[len(ds)//2]}, maks {max(ds)} (konfigurasi: median 30, dipotong 14-62; jarak diukur henti ke henti dan geser karena jam operasi)")
    for r in con.execute("SELECT machine_id, type, COUNT(*) FROM scenario_log GROUP BY 1,2 ORDER BY 1,2"):
        info(f"{r[0]}: {r[1]} = {r[2]}")
    for r in con.execute("SELECT machine_id, notes FROM generator_run WHERE notes != '' ORDER BY run_id DESC LIMIT 2"):
        info(f"catatan generator {r[0]}: {r[1]}")
    print()
    print("SEMUA LOLOS" if not gagal else f"{gagal} pemeriksaan GAGAL")
    sys.exit(1 if gagal else 0)


if __name__ == "__main__":
    main()
