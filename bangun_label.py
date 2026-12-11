"""
Label eksperimen (kotak G di flowchart): EXPERIMENT_LABELS, plus label per jendela fitur.

Pemakaian (setelah generator_historis.py dan bangun_fitur.py):
  python bangun_label.py
  python bangun_label.py --mesin CMM1

Yang DIBACA (tidak diubah): scenario_log, scenario_templates, calibration_results, synthetic_features (hanya daftar jendela), generator_config, machines.
Yang DITULIS (dibuat ulang tiap dijalankan untuk mesin yang dipilih):
  experiment_labels         : segmen label per skenario (label_id, scenario_id, calibration_id, segment_start/end, condition, target_value, label_source, label_scope)
  experiment_window_labels  : label per jendela fitur (siap digabung dengan synthetic_features lewat machine_id + window_start_utc)
  label_run                 : catatan tiap dijalankan

LABEL INI LABEL SIMULASI, bukan bukti kerusakan nyata. repair_events hanya konteks dan tidak dipakai untuk menghitung label.

Aturan segmen (condition: normal / menurun / berhenti / non_mekanis, memakai label_condition_map di generator_config):
  kegagalan (menurun_berhenti)  menurun  [awal tanda, awal henti)  target = hari dari awal segmen sampai henti
                                berhenti [awal henti, akhir henti)
                                normal   [akhir henti, akhir pemulihan)   scope 'pemulihan'
  drift_kalibrasi               menurun  [awal drift, kalibrasi)          target = hari sampai kalibrasi; calibration_id terisi bila ada hasil kalibrasi
  alarm_palsu                   normal   [awal, akhir)                    scope 'alarm_palsu' (sinyal naik lalu turun tanpa kerusakan)
  lingkungan_pulih              menurun  [awal, akhir)                    scope 'lingkungan_pulih_sendiri' (menurun_pulih -> menurun)
  non_mekanis / lingkungan_berhenti  non_mekanis [awal, akhir)
  kalibrasi_terjadwal           berhenti [awal henti, akhir henti)        scope 'kalibrasi_terjadwal' (henti terencana, BUKAN kerusakan)
  celah tanpa skenario          normal                                    scenario_id kosong, scope 'tanpa_skenario'
Label per jendela fitur (4 jam): segmen yang tumpang tindih dengan jendela; kalau lebih dari satu, prioritas
  berhenti > menurun > non_mekanis > normal. target_value jendela = hari dari AKHIR jendela sampai henti (kegagalan) atau
  sampai kalibrasi (drift); 0 kalau jendela memuat awal henti; kosong untuk label lain.
  Kolom is_failure_path = 1 hanya untuk jalur kegagalan mekanis (scope kegagalan_*), jadi kalibrasi terjadwal dan gangguan
  non-mekanis tidak tercampur saat melatih model kerusakan.
Catatan jujur: target_value dan batas segmen berasal dari rencana generator, jadi tidak ada ketidakpastian seperti label nyata.
Di data nyata, awal 'menurun' tidak pernah diketahui pasti.
"""
import argparse
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

VERSION = "label-1.0"
FMT = "%Y-%m-%dT%H:%M:%SZ"
PRIO = {"berhenti": 4, "menurun": 3, "non_mekanis": 2, "normal": 1}

SCHEMA = """
CREATE TABLE IF NOT EXISTS experiment_labels (
    label_id INTEGER PRIMARY KEY AUTOINCREMENT,
    scenario_id TEXT REFERENCES scenario_log(scenario_id),
    calibration_id INTEGER REFERENCES calibration_results(calibration_id),
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    segment_start_utc TEXT NOT NULL,
    segment_end_utc TEXT NOT NULL,
    condition TEXT NOT NULL CHECK (condition IN ('normal','menurun','berhenti','non_mekanis')),
    target_value REAL,
    target_unit TEXT,
    label_source TEXT NOT NULL,
    label_scope TEXT NOT NULL,
    CHECK (segment_end_utc > segment_start_utc)
);
CREATE INDEX IF NOT EXISTS ix_labels_machine_time ON experiment_labels (machine_id, segment_start_utc);
CREATE TABLE IF NOT EXISTS experiment_window_labels (
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    window_start_utc TEXT NOT NULL,
    window_end_utc TEXT NOT NULL,
    condition TEXT NOT NULL CHECK (condition IN ('normal','menurun','berhenti','non_mekanis')),
    label_id INTEGER REFERENCES experiment_labels(label_id),
    scenario_id TEXT REFERENCES scenario_log(scenario_id),
    label_scope TEXT NOT NULL,
    target_value REAL,
    target_unit TEXT,
    is_failure_path INTEGER NOT NULL CHECK (is_failure_path IN (0,1)),
    PRIMARY KEY (machine_id, window_start_utc)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS label_run (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, version TEXT, machine_id TEXT,
    n_segments INTEGER, n_windows INTEGER, generator_version TEXT, generator_seed INTEGER
);
"""


def pt(s):
    return datetime.strptime(s, FMT)


def fs(t):
    return t.strftime(FMT)


def days(a, b):
    return (b - a).total_seconds() / 86400


def build(con, mid):
    cond_map = {"menurun_pulih": "menurun", "non_mekanis": "non_mekanis"}   # sesuai label_condition_map di generator_config
    scs = con.execute("""SELECT scenario_id, type, ref_event_id, start_time_utc, peak_time_utc, stop_start_utc, stop_end_utc, end_time_utc
                         FROM scenario_log WHERE machine_id=? ORDER BY start_time_utc""", (mid,)).fetchall()
    cal_of = {}
    for cid, eid in con.execute("SELECT calibration_id, event_id FROM calibration_results WHERE machine_id=? ORDER BY calibration_id", (mid,)):
        cal_of.setdefault(eid, cid)
    segs = []        # (scenario_id, calibration_id, start, end, condition, target, unit, scope)

    def add(sid, cid, a, b, cond, tgt, unit, scope):
        if b > a:
            segs.append((sid, cid, a, b, cond, tgt, unit, scope))
    for sid, typ, eid, st, pk, ss, se, en in scs:
        st, pk, en = pt(st), pt(pk), pt(en)
        ss, se = (pt(ss) if ss else None), (pt(se) if se else None)
        if typ == "kegagalan":
            add(sid, None, st, ss, "menurun", days(st, ss), "hari_sampai_henti", "kegagalan_mekanis")
            add(sid, None, ss, se, "berhenti", 0.0, "hari_sampai_henti", "kegagalan_mekanis")
            add(sid, None, se, en, "normal", None, None, "pemulihan")
        elif typ == "drift_kalibrasi":
            add(sid, cal_of.get(eid), st, en, "menurun", days(st, en), "hari_sampai_kalibrasi", "drift_kalibrasi")
        elif typ == "alarm_palsu":
            add(sid, None, st, en, "normal", None, None, "alarm_palsu")
        elif typ == "lingkungan_pulih":
            add(sid, None, st, en, "menurun", None, None, "lingkungan_pulih_sendiri")
        elif typ in ("non_mekanis", "lingkungan_berhenti"):
            add(sid, None, st, en, "non_mekanis", None, None, "gangguan_non_mekanis" if typ == "non_mekanis" else "lingkungan_berhenti")
        elif typ == "kalibrasi_terjadwal":
            add(sid, cal_of.get(eid), ss, se, "berhenti", None, None, "kalibrasi_terjadwal")
    # celah tanpa skenario -> normal
    rng = con.execute("SELECT MIN(window_start_utc), MAX(window_end_utc) FROM synthetic_features WHERE machine_id=?", (mid,)).fetchone()
    if rng[0]:
        lo, hi = pt(rng[0]), pt(rng[1])
        cover = sorted((a, b) for _, _, a, b, _, _, _, _ in segs)
        cur = lo
        for a, b in cover:
            if a > cur:
                add(None, None, cur, min(a, hi), "normal", None, None, "tanpa_skenario")
            cur = max(cur, b)
        if cur < hi:
            add(None, None, cur, hi, "normal", None, None, "tanpa_skenario")
    segs.sort(key=lambda x: (x[2], x[3]))
    return segs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    ap.add_argument("--mesin", nargs="*")
    a = ap.parse_args()
    con = sqlite3.connect(a.db)
    con.execute("PRAGMA foreign_keys=ON")
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    miss = [t for t in ("machines", "scenario_log", "synthetic_features", "calibration_results", "generator_run") if t not in have]
    if miss or con.execute("SELECT COUNT(*) FROM synthetic_features").fetchone()[0] == 0:
        sys.exit(f"Tabel belum ada atau kosong ({miss or 'synthetic_features'}). Jalankan generator_historis.py dan bangun_fitur.py dulu.")
    machines = [r[0] for r in con.execute("SELECT machine_id FROM machines ORDER BY machine_id")]
    if a.mesin:
        unk = set(a.mesin) - set(machines)
        if unk:
            sys.exit(f"Mesin tidak ada: {sorted(unk)}")
        machines = [m for m in machines if m in set(a.mesin)]
    con.executescript(SCHEMA)
    for mid in machines:
        segs = build(con, mid)
        con.execute("DELETE FROM experiment_window_labels WHERE machine_id=?", (mid,))
        con.execute("DELETE FROM experiment_labels WHERE machine_id=?", (mid,))
        ids = []
        for sid, cid, s0, s1, cond, tgt, unit, scope in segs:
            cur = con.execute("""INSERT INTO experiment_labels (scenario_id, calibration_id, machine_id, segment_start_utc, segment_end_utc,
                                 condition, target_value, target_unit, label_source, label_scope) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                              (sid, cid, mid, fs(s0), fs(s1), cond, None if tgt is None else round(tgt, 4), unit,
                               "simulasi_skenario" if sid else "simulasi_tanpa_skenario", scope))
            ids.append(cur.lastrowid)
        # label per jendela
        wins = [(pt(w0), pt(w1)) for w0, w1 in con.execute(
            "SELECT DISTINCT window_start_utc, window_end_utc FROM synthetic_features WHERE machine_id=? ORDER BY 1", (mid,))]
        rows = []
        for w0, w1 in wins:
            best, best_key = None, None
            for k in range(len(segs)):
                sid, cid, s0, s1, cond, tgt, unit, scope = segs[k]
                if s1 <= w0 or s0 >= w1:
                    continue
                key = (PRIO[cond], min(s1, w1) - max(s0, w0), -k)
                if best_key is None or key > best_key:
                    best_key, best = key, k
            if best is None:
                continue
            sid, cid, s0, s1, cond, tgt, unit, scope = segs[best]
            target = None
            if scope == "kegagalan_mekanis":
                # hari dari akhir jendela sampai awal henti; 0 kalau jendela memuat awal henti
                stop = next((x[3] for x in segs if x[0] == sid and x[4] == "menurun"), None) if cond == "menurun" else s0
                target = max(0.0, days(w1, stop)) if stop and stop > w1 else 0.0
            elif scope == "drift_kalibrasi":
                target = max(0.0, days(w1, s1))
            rows.append((mid, fs(w0), fs(w1), cond, ids[best], sid, scope, None if target is None else round(target, 4),
                         "hari_sampai_henti" if scope == "kegagalan_mekanis" else ("hari_sampai_kalibrasi" if scope == "drift_kalibrasi" else None),
                         1 if scope == "kegagalan_mekanis" else 0))
        con.executemany("INSERT INTO experiment_window_labels VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
        run = con.execute("SELECT version, seed FROM generator_run WHERE machine_id=? ORDER BY run_id DESC LIMIT 1", (mid,)).fetchone() or (None, None)
        con.execute("INSERT INTO label_run (started_at, version, machine_id, n_segments, n_windows, generator_version, generator_seed) VALUES (?,?,?,?,?,?,?)",
                    (datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), VERSION, mid, len(segs), len(rows), run[0], run[1]))
        con.commit()
        dist = dict(con.execute("SELECT condition, COUNT(*) FROM experiment_window_labels WHERE machine_id=? GROUP BY 1", (mid,)).fetchall())
        print(f"{mid}: {len(segs)} segmen, {len(rows)} jendela berlabel {dist}")
    con.close()


if __name__ == "__main__":
    main()
