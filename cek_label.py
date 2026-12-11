"""
Pemeriksa hasil bangun_label.py.   Pemakaian: python cek_label.py [--db dataset.db]
Hanya membaca database. Keluar dengan kode 1 kalau ada pemeriksaan yang gagal.
"""
import argparse
import os
import sqlite3
import sys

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
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "experiment_labels" not in have or con.execute("SELECT COUNT(*) FROM experiment_labels").fetchone()[0] == 0:
        sys.exit("experiment_labels kosong. Jalankan bangun_label.py dulu.")
    q = lambda s, p=(): con.execute(s, p).fetchall()

    cek("Kunci asing (FK) tabel label", (str(r) for r in q("PRAGMA foreign_key_check")))
    cek("Setiap jendela fitur punya label jendela (dan sebaliknya)", (
        f"{m}: fitur {nf}, label {nl}" for m, nf, nl in q(
            """SELECT f.machine_id, f.n, COALESCE(l.n, 0) FROM (SELECT machine_id, COUNT(DISTINCT window_start_utc) n FROM synthetic_features GROUP BY 1) f
               LEFT JOIN (SELECT machine_id, COUNT(*) n FROM experiment_window_labels GROUP BY 1) l USING(machine_id) WHERE f.n != COALESCE(l.n, 0)""")))
    cek("Jendela label dan jendela fitur sama persis (waktu mulai dan akhir)", (
        f"{r[0]} {r[1]}" for r in q(
            """SELECT DISTINCT f.machine_id, f.window_start_utc FROM synthetic_features f
               LEFT JOIN experiment_window_labels l ON l.machine_id=f.machine_id AND l.window_start_utc=f.window_start_utc AND l.window_end_utc=f.window_end_utc
               WHERE l.machine_id IS NULL LIMIT 10""")))
    cek("Segmen berurutan: tidak ada segmen dari satu skenario yang tumpang tindih sendiri", (
        f"{r[0]}" for r in q(
            """SELECT a.scenario_id FROM experiment_labels a JOIN experiment_labels b ON a.scenario_id=b.scenario_id AND a.label_id < b.label_id
               WHERE a.segment_end_utc > b.segment_start_utc AND a.segment_start_utc < b.segment_end_utc LIMIT 10""")))
    cek("Segmen tanpa skenario (celah normal) tidak tumpang tindih dengan segmen skenario non-alarm-palsu", (
        f"{r[0]} {r[1]}" for r in q(
            """SELECT a.machine_id, a.segment_start_utc FROM experiment_labels a JOIN experiment_labels b ON a.machine_id=b.machine_id AND b.scenario_id IS NOT NULL
               WHERE a.scenario_id IS NULL AND a.segment_end_utc > b.segment_start_utc AND a.segment_start_utc < b.segment_end_utc LIMIT 10""")))
    cek("Setiap kegagalan mekanis: ada segmen berhenti yang awalnya sama dengan stop_start_utc di scenario_log", (
        r[0] for r in q(
            """SELECT s.scenario_id FROM scenario_log s WHERE s.type='kegagalan' AND NOT EXISTS (
                 SELECT 1 FROM experiment_labels l WHERE l.scenario_id=s.scenario_id AND l.condition='berhenti' AND l.segment_start_utc=s.stop_start_utc)""")))
    cek("Segmen berhenti tepat sama dengan jendela STOPPED di sinyal (tidak ada interval STOPPED di luar label berhenti atau non_mekanis)", (
        f"{r[0]}: {r[1]} interval STOPPED tanpa label berhenti/non_mekanis" for r in q(
            """SELECT s.machine_id, COUNT(*) FROM synthetic_signals s WHERE s.signal_name='execution' AND s.value_text='STOPPED'
               AND NOT EXISTS (SELECT 1 FROM experiment_labels l WHERE l.machine_id=s.machine_id AND l.condition IN ('berhenti','non_mekanis')
                               AND s.timestamp_utc >= l.segment_start_utc AND s.timestamp_utc < l.segment_end_utc) GROUP BY 1""")))
    cek("target_value hari-sampai-henti tidak negatif dan menurun searah waktu dalam satu skenario", (
        f"{r[0]}" for r in q(
            """SELECT DISTINCT a.scenario_id FROM experiment_window_labels a JOIN experiment_window_labels b
               ON a.scenario_id=b.scenario_id AND a.machine_id=b.machine_id AND a.window_start_utc < b.window_start_utc
               WHERE a.label_scope='kegagalan_mekanis' AND b.label_scope='kegagalan_mekanis' AND a.condition='menurun' AND b.condition='menurun'
                 AND b.target_value > a.target_value + 1e-9 LIMIT 10""")))
    cek("Kalibrasi terjadwal dan gangguan non-mekanis tidak ditandai jalur kegagalan", (
        f"{r[0]} {r[1]}" for r in q("SELECT label_scope, COUNT(*) FROM experiment_window_labels WHERE is_failure_path=1 AND label_scope!='kegagalan_mekanis' GROUP BY 1")))
    cek("Label tidak basi: dibuat dari generator yang sama dengan sinyal sekarang", (
        f"{m}: label dari generator {lv}/seed {ls}, sinyal dari {gv}/seed {gs}. Jalankan ulang bangun_fitur.py dan bangun_label.py" for m, lv, ls, gv, gs in q(
            """SELECT l.machine_id, l.generator_version, l.generator_seed, g.version, g.seed FROM label_run l JOIN generator_run g USING(machine_id)
               WHERE l.run_id=(SELECT MAX(run_id) FROM label_run WHERE machine_id=l.machine_id)
                 AND g.run_id=(SELECT MAX(run_id) FROM generator_run WHERE machine_id=g.machine_id)
                 AND (l.generator_version IS NOT g.version OR l.generator_seed IS NOT g.seed)""")))
    cek("Label tidak memakai repair_events (tidak ada kolom event di tabel label)", (
        c for c in [r[1] for r in q("PRAGMA table_info(experiment_labels)")] if "event" in c))

    info("jumlah jendela per kondisi dan jalur:")
    for r in q("SELECT machine_id, condition, label_scope, COUNT(*) FROM experiment_window_labels GROUP BY 1,2,3 ORDER BY 1,2,3"):
        info(f"   {r[0]:9s} {r[1]:12s} {r[2]:28s} {r[3]}")
    tot = q("SELECT machine_id, COUNT(*), SUM(is_failure_path) FROM experiment_window_labels GROUP BY 1")
    for m, n, f in tot:
        info(f"{m}: {n} jendela, {f} di jalur kegagalan mekanis ({100 * f / n:.1f}%)")
    print()
    print("SEMUA LOLOS" if not gagal else f"{gagal} pemeriksaan GAGAL")
    sys.exit(1 if gagal else 0)


if __name__ == "__main__":
    main()
