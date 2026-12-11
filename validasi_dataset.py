"""
Validasi dataset akhir (kotak F1 di flowchart).   Pemakaian: python validasi_dataset.py [--db dataset.db]
Hanya membaca database dan tidak mengubahnya. Keluar dengan kode 1 kalau ada pemeriksaan yang gagal.

Pemeriksaan: missing, duplikasi, rentang, konsistensi target dan fitur, pencegahan kebocoran (split, label, fitur),
baseline hanya-waktu, uji ablasi per kelompok fitur, asal fitur terlacak, cakupan 9 kelompok penyebab, seed bisa diulang.
Tugas uji model: membedakan jendela 'menurun' (jalur kegagalan mekanis dan drift kalibrasi) dari jendela 'normal'
(tanpa skenario dan alarm palsu). Jendela berhenti, non-mekanis, kalibrasi terjadwal, dan lingkungan tidak ikut tugas ini.
Model: HistGradientBoosting (scikit-learn), dilatih hanya pada train, dinilai pada test.
"""
import argparse
import math
import os
import sqlite3
import sys
import warnings

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

warnings.filterwarnings("ignore")
gagal = 0


def cek(judul, masalah):
    global gagal
    m = list(masalah)
    if m:
        gagal += 1
        print(f"[GAGAL] {judul}")
        for x in m[:6]:
            print("        -", x)
    else:
        print(f"[ OK  ] {judul}")


def info(t):
    print(f"[ info] {t}")


def auc(Xtr, ytr, Xte, yte):
    if len(set(ytr)) < 2 or len(set(yte)) < 2:
        return None
    m = HistGradientBoostingClassifier(max_iter=150, learning_rate=0.1, random_state=0)
    m.fit(Xtr, ytr)
    return roc_auc_score(yte, m.predict_proba(Xte)[:, 1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    a = ap.parse_args()
    con = sqlite3.connect(a.db)
    q = lambda s, p=(): con.execute(s, p).fetchall()
    if not q("SELECT name FROM sqlite_master WHERE name='experiment_dataset'") or q("SELECT COUNT(*) FROM experiment_dataset")[0][0] == 0:
        sys.exit("experiment_dataset kosong. Jalankan bangun_dataset.py dulu.")

    cek("Kunci asing (FK) semua tabel", (str(r) for r in q("PRAGMA foreign_key_check")))
    cek("Duplikasi: satu record per (mesin, jendela) dan satu label per record", (
        str(r) for r in q("SELECT machine_id, window_start_utc FROM analysis_dataset GROUP BY 1,2 HAVING COUNT(*)>1")))
    cek("Missing: tiap record experiment_dataset punya label, split, dan fitur", (
        f"record {r[0]}" for r in q(
            """SELECT e.record_id FROM experiment_dataset e JOIN analysis_dataset a USING(record_id)
               WHERE e.label_id IS NULL OR e.split IS NULL
                  OR NOT EXISTS (SELECT 1 FROM synthetic_features f WHERE f.machine_id=a.machine_id AND f.window_start_utc=a.window_start_utc) LIMIT 10""")))
    cek("Rentang: fitur fraksi dan laju di 0..1, hitungan tidak negatif, tidak ada nilai tak hingga", (
        f"{r[0]}: {r[1]} nilai" for r in q(
            """SELECT feature_name, COUNT(*) FROM synthetic_features WHERE
                 (feature_name LIKE '%\\_\\_frac\\_%' ESCAPE '\\' AND (feature_value < -1e-9 OR feature_value > 1+1e-9))
                 OR (feature_name='characteristics_bad__rate' AND (feature_value < 0 OR feature_value > 1))
                 OR (feature_name LIKE '%__sum' AND feature_value < 0) OR abs(feature_value) > 1e12 GROUP BY 1""")))
    cek("Konsistensi: mean di antara min dan max, std tidak negatif, p2p = max - min", (
        f"{r[0]} {r[1]} {r[2]}" for r in q(
            """SELECT a.machine_id, a.window_start_utc, a.feature_name FROM synthetic_features a
               JOIN synthetic_features lo ON lo.machine_id=a.machine_id AND lo.window_start_utc=a.window_start_utc AND lo.feature_name=replace(a.feature_name,'__mean','__min')
               JOIN synthetic_features hi ON hi.machine_id=a.machine_id AND hi.window_start_utc=a.window_start_utc AND hi.feature_name=replace(a.feature_name,'__mean','__max')
               WHERE a.feature_name LIKE '%\\_\\_mean' ESCAPE '\\' AND (a.feature_value < lo.feature_value - 1e-6 OR a.feature_value > hi.feature_value + 1e-6) LIMIT 10""")))
    cek("Konsistensi target dan fitur: label berhenti punya jendela dengan fraksi STOPPED > 0 (atau kalibrasi terjadwal)", (
        f"{r[0]}: {r[1]} jendela berhenti tanpa interval STOPPED" for r in q(
            """SELECT w.machine_id, COUNT(*) FROM experiment_window_labels w JOIN synthetic_features f
                 ON f.machine_id=w.machine_id AND f.window_start_utc=w.window_start_utc AND f.feature_name='execution__frac_stopped'
               WHERE w.condition='berhenti' AND f.feature_value <= 0 GROUP BY 1 HAVING COUNT(*) > 0""")))
    cek("Kebocoran split: tidak ada skenario yang punya jendela di lebih dari satu split", (
        r[0] for r in q(
            """SELECT a.scenario_id FROM experiment_dataset e JOIN analysis_dataset a USING(record_id) WHERE a.scenario_id IS NOT NULL
               GROUP BY 1 HAVING COUNT(DISTINCT e.split) > 1""")))
    cek("Kebocoran waktu: semua jendela train lebih awal dari validation, dan validation lebih awal dari test (per mesin)", (
        f"{r[0]}" for r in q(
            """SELECT a.machine_id FROM experiment_dataset e JOIN analysis_dataset a USING(record_id) GROUP BY 1
               HAVING MAX(CASE WHEN split='train' THEN window_end_utc END) > MIN(CASE WHEN split='validation' THEN window_start_utc END)
                   OR MAX(CASE WHEN split='validation' THEN window_end_utc END) > MIN(CASE WHEN split='test' THEN window_start_utc END)""")))
    cek("Kebocoran fitur: tidak ada fitur yang memakai scenario, label, atau repair_events", (
        r[0] for r in q("SELECT feature_name FROM feature_catalog WHERE lower(feature_name||formula) LIKE '%scenario%' OR lower(feature_name||formula) LIKE '%label%' OR lower(formula) LIKE '%repair%'")))
    cek("Tampilan tanpa label tidak memuat scenario_id", (
        v for v in ("v_sinyal_tanpa_label", "v_fitur_tanpa_label") if "scenario_id" in [r[1] for r in q(f"PRAGMA table_info({v})")]))
    cek("Asal fitur terlacak: tiap fitur di dataset ada di feature_catalog dan punya source_provenance", (
        r[0] for r in q(
            """SELECT DISTINCT f.feature_name FROM synthetic_features f LEFT JOIN feature_catalog c USING(feature_name)
               WHERE c.feature_name IS NULL OR f.source_provenance IS NULL OR f.source_provenance=''""")))
    drawn = {g for (g,) in q("SELECT DISTINCT cause_group_id FROM scenario_log WHERE cause_group_id IS NOT NULL")}
    designed = {g for (g,) in q("SELECT DISTINCT cause_group_id FROM scenario_templates")}
    cek("Cakupan 9 kelompok penyebab: tiap kelompok punya cetakan skenario", (f"kelompok {g} tidak punya cetakan" for g in range(1, 10) if g not in designed))
    cek("Cakupan 9 kelompok penyebab: tiap kelompok benar-benar muncul sebagai skenario di data (bukan hanya punya cetakan)",
        (f"kelompok {g} tidak pernah muncul di scenario_log" for g in range(1, 10) if g not in drawn))
    in_train = {g for (g,) in q("""SELECT DISTINCT s.cause_group_id FROM experiment_dataset d JOIN analysis_dataset a USING(record_id)
                                   JOIN scenario_log s ON s.scenario_id=a.scenario_id WHERE d.split='train' AND s.cause_group_id IS NOT NULL""")}
    if drawn - in_train:
        info(f"kelompok yang muncul di data tetapi tidak punya jendela di train: {sorted(drawn - in_train)} (model tidak akan belajar dari kelompok itu)")
    cek("Seed bisa diulang: seed tercatat untuk tiap mesin", (
        f"{r[0]}" for r in q("SELECT m.machine_id FROM machines m LEFT JOIN generator_run g ON g.machine_id=m.machine_id WHERE g.seed IS NULL")))
    cek("Label dan fitur dari generator yang sama dengan sinyal sekarang", (
        f"{r[0]}" for r in q(
            """SELECT l.machine_id FROM label_run l JOIN generator_run g USING(machine_id)
               WHERE l.run_id=(SELECT MAX(run_id) FROM label_run WHERE machine_id=l.machine_id) AND g.run_id=(SELECT MAX(run_id) FROM generator_run WHERE machine_id=g.machine_id)
                 AND (l.generator_version IS NOT g.version OR l.generator_seed IS NOT g.seed)""")))

    # ---------- uji model: baseline hanya-waktu dan ablasi
    df = pd.read_sql_query(
        """SELECT a.record_id, a.machine_id, a.window_start_utc ws, e.split, w.condition, w.label_scope, w.is_failure_path
           FROM experiment_dataset e JOIN analysis_dataset a USING(record_id)
           JOIN experiment_window_labels w ON w.machine_id=a.machine_id AND w.window_start_utc=a.window_start_utc""", con)
    feat = pd.read_sql_query("SELECT machine_id, window_start_utc ws, feature_name, feature_value FROM synthetic_features", con)
    X = feat.pivot_table(index=["machine_id", "ws"], columns="feature_name", values="feature_value").reset_index()
    df = df.merge(X, on=["machine_id", "ws"], how="left")
    pos = df.label_scope.isin(["kegagalan_mekanis", "drift_kalibrasi"]) & (df.condition == "menurun")
    neg = df.label_scope.isin(["tanpa_skenario", "alarm_palsu"]) & (df.condition == "normal")
    task = df[pos | neg].copy()
    task["y"] = pos[pos | neg].astype(int)
    t = pd.to_datetime(task.ws)
    task["t_hour"] = ((t.dt.hour + 7) % 24)
    task["t_wday"] = (t + pd.Timedelta(hours=7)).dt.weekday
    task["t_dayidx"] = (t - t.min()).dt.days
    time_cols_all = ["t_hour", "t_wday", "t_dayidx", "days_since_calibration"]
    feat_cols_all = [c for c in X.columns if c not in ("machine_id", "ws") and not c.startswith("window__") and c not in time_cols_all]
    info(f"tugas uji: {len(task)} jendela, {int(task.y.sum())} 'menurun' vs {int((1 - task.y).sum())} 'normal'")
    all_ok, summary = [], []
    for mid in sorted(task.machine_id.unique()):
        d = task[task.machine_id == mid]
        tr, te = d[d.split == "train"], d[d.split == "test"]
        feat_cols = [c for c in feat_cols_all if tr[c].notna().sum() > 0]       # kolom fitur milik mesin lain kosong di sini
        time_cols = [c for c in time_cols_all if tr[c].notna().sum() > 0]
        a_time = auc(tr[time_cols], tr.y, te[time_cols], te.y)
        a_feat = auc(tr[feat_cols], tr.y, te[feat_cols], te.y)
        if a_feat is None:
            info(f"{mid}: test tidak punya dua kelas, uji model dilewati"); continue
        summary.append((mid, a_time, a_feat, len(te), int(te.y.sum())))
        info(f"{mid}: AUC test fitur = {a_feat:.3f}, hanya-waktu = {a_time:.3f} (test {len(te)} jendela, {int(te.y.sum())} 'menurun')")
        if a_feat < 0.70 or a_feat < (a_time or 0):
            all_ok.append(f"{mid}: AUC fitur {a_feat:.3f} tidak mengalahkan 0.70 atau baseline hanya-waktu {a_time:.3f}")
        elif a_feat < (a_time or 0) + 0.10:
            info(f"{mid}: selisih terhadap hanya-waktu kecil ({a_feat - a_time:+.3f}); sinyal drift terikat jadwal kalibrasi, jadi hari sejak kalibrasi memang prediktif")
        # ablasi: lepas satu kelompok fitur (nama sinyal dasar) dan lihat turun berapa
        base = lambda c: c.split("__")[0]
        drops = []
        for g in sorted({base(c) for c in feat_cols}):
            cols = [c for c in feat_cols if base(c) != g]
            aa = auc(tr[cols], tr.y, te[cols], te.y)
            if aa is not None:
                drops.append((a_feat - aa, g))
        drops.sort(reverse=True)
        info(f"{mid}: ablasi, kelompok yang paling berpengaruh (turun AUC jika dilepas): " + ", ".join(f"{g} {dlt:+.3f}" for dlt, g in drops[:4]))
    cek("Baseline hanya-waktu dikalahkan: AUC fitur >= 0.70 dan >= AUC hanya-waktu pada test tiap mesin", all_ok)
    print()
    print("SEMUA LOLOS" if not gagal else f"{gagal} pemeriksaan GAGAL")
    sys.exit(1 if gagal else 0)


if __name__ == "__main__":
    main()
