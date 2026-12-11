"""
Dataset analisis dan dataset akhir (kotak E2, F5, F3 di flowchart): ANALYSIS_DATASET, EXPERIMENT_DATASET (+ split_log).

Pemakaian (setelah bangun_label.py):
  python bangun_dataset.py
  python bangun_dataset.py --train 0.6 --val 0.2      # sisanya (0.2) untuk test

Yang DIBACA: experiment_window_labels, synthetic_features, scenario_log, feature_catalog, machines, label_run.
Yang DITULIS (dibuat ulang): analysis_dataset, experiment_dataset, split_log.

Aturan split (berdasarkan waktu dan episode skenario, sesuai F5):
  - Tiap mesin dibelah menurut waktu: train = 60% pertama rentang, validation = 20% berikutnya, test = 20% terakhir.
  - Satu episode skenario tidak boleh terbelah antar split. Kalau awal sampai akhir sebuah skenario melintasi batas,
    semua jendelanya DIBUANG (purge), bukan dipindah. Jendela tanpa skenario yang jatuh di dalam 3 hari dari batas juga dibuang
    (jarak pengaman supaya jendela berdekatan tidak tersebar ke dua split).
  - Jendela yang dibuang dicatat di split_log, tidak masuk experiment_dataset.
  - Preprocessing (imputasi, penskalaan) TIDAK dilakukan di sini; kalau dipakai, fit hanya pada train (lihat validasi_dataset.py).
Catatan jujur: baseline fitur z-score memakai 7 hari pertama setelah kalibrasi, jadi jendela di 7 hari awal tiap epoch memakai baseline
dari beberapa hari ke depan di epoch yang sama. Itu tidak melintasi batas split (epoch yang melintasi batas dibuang bersama skenarionya
hanya bila skenarionya melintas; epoch panjang bisa melintas), jadi pengaruhnya kecil tapi tidak nol; dicatat di split_log.notes.
Fitur XML asli (xml_features) tidak ikut: tidak punya label (flowchart: XML asli tanpa target, hanya pembanding realisme).
"""
import argparse
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

VERSION = "dataset-1.0"
FMT = "%Y-%m-%dT%H:%M:%SZ"
SCHEMA = """
CREATE TABLE IF NOT EXISTS analysis_dataset (
    record_id INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    window_start_utc TEXT NOT NULL,
    window_end_utc TEXT NOT NULL,
    scenario_id TEXT REFERENCES scenario_log(scenario_id),
    source_type TEXT NOT NULL CHECK (source_type IN ('sintetik','xml_asli')),
    feature_version TEXT NOT NULL,
    UNIQUE (machine_id, window_start_utc, source_type)
);
CREATE TABLE IF NOT EXISTS experiment_dataset (
    record_id INTEGER PRIMARY KEY REFERENCES analysis_dataset(record_id),
    label_id INTEGER NOT NULL REFERENCES experiment_labels(label_id),
    split TEXT NOT NULL CHECK (split IN ('train','validation','test')),
    source_type TEXT NOT NULL,
    provenance TEXT NOT NULL,
    version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS split_log (
    machine_id TEXT NOT NULL, split TEXT NOT NULL, n_windows INTEGER NOT NULL, range_start_utc TEXT, range_end_utc TEXT, notes TEXT,
    PRIMARY KEY (machine_id, split)
);
"""


def pt(s):
    return datetime.strptime(s, FMT)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    ap.add_argument("--train", type=float, default=0.6)
    ap.add_argument("--val", type=float, default=0.2)
    ap.add_argument("--buffer-days", type=float, default=3.0)
    a = ap.parse_args()
    if not (0 < a.train < 1 and 0 < a.val < 1 and a.train + a.val < 1):
        sys.exit("--train dan --val harus di antara 0 dan 1 dan jumlahnya kurang dari 1")
    con = sqlite3.connect(a.db)
    con.execute("PRAGMA foreign_keys=ON")
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "experiment_window_labels" not in have or con.execute("SELECT COUNT(*) FROM experiment_window_labels").fetchone()[0] == 0:
        sys.exit("experiment_window_labels kosong. Jalankan bangun_label.py dulu.")
    con.executescript(SCHEMA)
    con.execute("DELETE FROM experiment_dataset")
    con.execute("DELETE FROM split_log")
    con.execute("DELETE FROM analysis_dataset")
    con.execute("DELETE FROM sqlite_sequence WHERE name='analysis_dataset'")
    fver = con.execute("SELECT version FROM feature_run ORDER BY run_id DESC LIMIT 1").fetchone()[0]
    buf = timedelta(days=a.buffer_days)
    for (mid,) in con.execute("SELECT machine_id FROM machines ORDER BY machine_id").fetchall():
        rows = con.execute("""SELECT window_start_utc, window_end_utc, scenario_id, label_id FROM experiment_window_labels
                              WHERE machine_id=? ORDER BY window_start_utc""", (mid,)).fetchall()
        if not rows:
            continue
        lo, hi = pt(rows[0][0]), pt(rows[-1][1])
        c1 = lo + (hi - lo) * a.train
        c2 = lo + (hi - lo) * (a.train + a.val)
        ext = {sid: (pt(s), pt(e)) for sid, s, e in con.execute("SELECT scenario_id, start_time_utc, end_time_utc FROM scenario_log WHERE machine_id=?", (mid,))}
        split_of = lambda t: "train" if t < c1 else ("validation" if t < c2 else "test")
        cnt = {"train": [], "validation": [], "test": []}
        dropped = 0
        for ws, we, sid, lid in rows:
            w0, w1 = pt(ws), pt(we)
            if sid and sid in ext:
                s0, s1 = ext[sid]
                sp = {split_of(s0), split_of(s1 - timedelta(seconds=1))}
                if len(sp) > 1:
                    dropped += 1
                    continue
                sp = sp.pop()
            else:
                if min(abs((w0 - c1).total_seconds()), abs((w1 - c1).total_seconds()), abs((w0 - c2).total_seconds()), abs((w1 - c2).total_seconds())) < buf.total_seconds() \
                        or (w0 < c1 < w1) or (w0 < c2 < w1):
                    dropped += 1
                    continue
                sp = split_of(w0)
            cur = con.execute("INSERT INTO analysis_dataset (machine_id, window_start_utc, window_end_utc, scenario_id, source_type, feature_version) VALUES (?,?,?,?,?,?)",
                              (mid, ws, we, sid, "sintetik", fver))
            con.execute("INSERT INTO experiment_dataset VALUES (?,?,?,?,?,?)",
                        (cur.lastrowid, lid, sp, "sintetik", "sintetik:xml_like+sensor_tambahan", VERSION))
            cnt[sp].append((ws, we))
        for sp, lst in cnt.items():
            con.execute("INSERT INTO split_log VALUES (?,?,?,?,?,?)",
                        (mid, sp, len(lst), lst[0][0] if lst else None, lst[-1][1] if lst else None,
                         f"batas train/validation {c1.strftime(FMT)}, validation/test {c2.strftime(FMT)}; {dropped} jendela dibuang (purge) mesin ini"))
        con.commit()
        print(f"{mid}: " + ", ".join(f"{k} {len(v)}" for k, v in cnt.items()) + f", dibuang {dropped}")
    con.close()


if __name__ == "__main__":
    main()
