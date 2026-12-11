"""
Error Analysis (kotak I, tahap 'Error Analysis Report').   Pemakaian: python analisis_error.py [--db dataset.db] [--model random_forest]
Menganalisis kesalahan model kandidat pada split TEST: alarm palsu (FP), kejadian terlewat (FN), dan episode kegagalan yang tidak terdeteksi.
Model yang dianalisis per mesin = kandidat dengan PR-AUC validation tertinggi (rata-rata seed), kecuali dipaksa dengan --model.
Isi: matriks kebingungan; kesalahan menurut jenis skenario, kelompok penyebab, dan jarak ke kegagalan (hari sampai henti);
alarm palsu menurut jenis jendela dan hari sejak kalibrasi; hasil per episode kegagalan; fitur paling berpengaruh (permutation importance di validation).
Menyimpan: tabel error_analysis (satu baris per jendela uji yang salah), laporan_error_analysis.md.
Prasyarat: bangun_model_kandidat.py sudah dijalankan. Data adalah simulasi: temuan menjelaskan perilaku model pada pola yang ditanam generator.
"""
import argparse
import os
import sqlite3
import warnings

import joblib
import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance

import model_umum as mu

warnings.filterwarnings("ignore")


def f(x, nd=3):
    return "n/a" if x is None or x != x else f"{x:.{nd}f}"


def tabel(kepala, baris):
    lebar = [max(len(str(r[i])) for r in [kepala] + baris) for i in range(len(kepala))]
    g = "+-" + "-+-".join("-" * w for w in lebar) + "-+"
    out = [g, "| " + " | ".join(str(c).ljust(w) for c, w in zip(kepala, lebar)) + " |", g]
    out += ["| " + " | ".join(str(c).ljust(w) for c, w in zip(r, lebar)) + " |" for r in baris] + [g]
    return "\n".join(out)


def md(kepala, baris):
    return "\n".join(["| " + " | ".join(kepala) + " |", "| " + " | ".join("---" for _ in kepala) + " |"] + ["| " + " | ".join(str(c) for c in r) + " |" for r in baris])


def bin_hari(x):
    if x != x or x is None:
        return "n/a"
    return "0-3 hari" if x < 3 else "3-7 hari" if x < 7 else "7-14 hari" if x < 14 else ">14 hari"


def bin_kal(x):
    if x != x or x is None:
        return "n/a"
    return "0-14 hari" if x < 14 else "14-45 hari" if x < 45 else "45-75 hari" if x < 75 else ">75 hari"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    ap.add_argument("--model", default=None, help="paksa satu keluarga model (random_forest, hist_gradient_boosting, xgboost, lightgbm)")
    ap.add_argument("--keluar", default=os.path.dirname(os.path.abspath(__file__)))
    a = ap.parse_args()
    task, feat_all, time_all, gen = mu.muat_tugas(a.db)
    con = sqlite3.connect(a.db)
    if not con.execute("SELECT name FROM sqlite_master WHERE name='model_run'").fetchone() or not con.execute("SELECT 1 FROM model_run WHERE stage='candidate'").fetchone():
        raise SystemExit("Belum ada model kandidat. Jalankan bangun_model_kandidat.py dulu.")
    sc = pd.read_sql_query("SELECT scenario_id, type, cause_group_id, variant, lead_days, start_time_utc, stop_start_utc, end_time_utc FROM scenario_log", con)
    grp = dict(con.execute("SELECT cause_group_id, group_name FROM cause_groups").fetchall())
    con.execute("""CREATE TABLE IF NOT EXISTS error_analysis (machine_id TEXT, model_name TEXT, window_start_utc TEXT, error_type TEXT, y INTEGER, prob REAL, ambang REAL,
                   label_scope TEXT, scenario_id TEXT, cause_group_id INTEGER, target_value REAL, days_since_calibration REAL,
                   PRIMARY KEY (machine_id, model_name, window_start_utc))""")
    con.execute("DELETE FROM error_analysis")
    lap = ["# Laporan Analisis Kesalahan", "", "Dihitung pada split test. Data adalah simulasi: temuan menjelaskan perilaku model pada pola yang ditanam generator.", ""]
    for mid in sorted(task.machine_id.unique()):
        d = task[task.machine_id == mid].sort_values("ws")
        va, te = d[d.split == "validation"], d[d.split == "test"].copy()
        runs = con.execute("""SELECT r.model_name, r.model_path, r.ambang, m.value FROM model_run r JOIN model_metrics m USING(run_id)
                              WHERE r.stage='candidate' AND r.machine_id=? AND m.split='validation' AND m.metric='pr_auc_rata2_seed'""", (mid,)).fetchall()
        if a.model:
            runs = [r for r in runs if r[0] == a.model]
        if not runs:
            print(f"{mid}: tidak ada model kandidat yang cocok, dilewati")
            continue
        nama, path, amb, valpr = max(runs, key=lambda r: r[3])
        obj = joblib.load(os.path.join(a.keluar, path))
        cols, model = obj["features"], obj["model"]
        te["p"] = model.predict_proba(te[cols].values.astype(float))[:, 1]
        te["pred"] = (te.p >= amb).astype(int)
        te["err"] = np.where((te.y == 1) & (te.pred == 1), "TP", np.where((te.y == 0) & (te.pred == 1), "FP", np.where((te.y == 1) & (te.pred == 0), "FN", "TN")))
        te = te.merge(sc.rename(columns={"cause_group_id": "cg", "variant": "variant_sk"}), on="scenario_id", how="left")
        te["grup"] = te.cg.map(lambda g: f"{int(g)} {grp.get(int(g), '?')}" if g == g and g is not None else "tanpa skenario")
        for r in te[te.err.isin(["FP", "FN"])].itertuples():
            con.execute("INSERT OR REPLACE INTO error_analysis VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (mid, nama, r.ws, r.err, int(r.y), float(r.p), float(amb), r.label_scope, r.scenario_id, None if r.cg != r.cg else int(r.cg),
                         None if r.target_value != r.target_value else float(r.target_value), None if r.days_since_calibration != r.days_since_calibration else float(r.days_since_calibration)))
        n = te.err.value_counts().to_dict()
        tp, fp, fn, tn = (n.get(k, 0) for k in ("TP", "FP", "FN", "TN"))
        judul = f"{mid}: model {nama} (PR-AUC validation {valpr:.3f}), ambang {amb:.3f}"
        print("\n" + "=" * 100 + f"\n{judul}\n" + "=" * 100)
        lap += [f"## {mid}", "", f"Model: **{nama}** (dipilih dari PR-AUC validation tertinggi, {valpr:.3f}). Ambang {amb:.3f} (dipilih di validation).", ""]
        ringk = f"Test {len(te)} jendela: TP {tp}, FP {fp}, FN {fn}, TN {tn}. Precision {f(tp / (tp + fp) if tp + fp else None)}, recall {f(tp / (tp + fn) if tp + fn else None)}."
        print(ringk)
        lap += [ringk, ""]

        # --- kejadian terlewat (FN) dan terdeteksi menurut jenis skenario dan kelompok penyebab
        pos = te[te.y == 1]
        b1 = [(g, len(x), int((x.err == "FN").sum()), f(float((x.err == "FN").mean()))) for g, x in pos.groupby(["label_scope", "grup"])]
        b1 = [(s, g, n_, fn_, r) for (s, g), n_, fn_, r in b1]
        kb1 = ["Jenis skenario", "Kelompok penyebab", "Jendela menurun", "Terlewat (FN)", "Tingkat terlewat"]
        print("\nKejadian terlewat menurut jenis skenario dan kelompok penyebab:\n" + tabel(kb1, b1))
        lap += ["### Kejadian terlewat (FN) menurut jenis skenario dan kelompok penyebab", "", md(kb1, b1), ""]
        # menurut jarak ke kegagalan
        fm = pos[pos.label_scope == "kegagalan_mekanis"].copy()
        fm["bin"] = fm.target_value.map(bin_hari)
        b2 = [(k, len(x), int((x.err == "FN").sum()), f(float((x.err == "FN").mean()))) for k, x in fm.groupby("bin") if k != "n/a"]
        b2.sort(key=lambda r: ["0-3 hari", "3-7 hari", "7-14 hari", ">14 hari"].index(r[0]))
        kb2 = ["Hari sampai henti", "Jendela menurun", "Terlewat (FN)", "Tingkat terlewat"]
        print("\nKegagalan mekanis: tingkat terlewat menurut jarak ke henti:\n" + tabel(kb2, b2))
        lap += ["### Kegagalan mekanis: tingkat terlewat menurut jarak ke henti", "", md(kb2, b2), ""]

        # --- alarm palsu (FP)
        neg = te[te.y == 0].copy()
        b3 = [(k, len(x), int((x.err == "FP").sum()), f(float((x.err == "FP").mean()))) for k, x in neg.groupby("label_scope")]
        kb3 = ["Jenis jendela normal", "Jendela", "Alarm palsu (FP)", "Tingkat alarm palsu"]
        print("\nAlarm palsu menurut jenis jendela normal:\n" + tabel(kb3, b3))
        lap += ["### Alarm palsu (FP) menurut jenis jendela normal", "", md(kb3, b3), ""]
        neg["bin"] = neg.days_since_calibration.map(bin_kal)
        b4 = [(k, len(x), int((x.err == "FP").sum()), f(float((x.err == "FP").mean()))) for k, x in neg.groupby("bin") if k != "n/a"]
        b4.sort(key=lambda r: ["0-14 hari", "14-45 hari", "45-75 hari", ">75 hari"].index(r[0]))
        kb4 = ["Hari sejak kalibrasi", "Jendela normal", "Alarm palsu (FP)", "Tingkat alarm palsu"]
        print("\nAlarm palsu menurut hari sejak kalibrasi:\n" + tabel(kb4, b4))
        lap += ["### Alarm palsu menurut hari sejak kalibrasi", "", md(kb4, b4), ""]
        # jarak ke akhir skenario terakhir (sisa pengaruh pasca-kejadian)
        ends = sc[sc.scenario_id.isin(d.scenario_id.dropna().unique()) & sc.type.isin(["kegagalan", "drift_kalibrasi"])].end_time_utc.dropna().sort_values().tolist() if len(sc) else []
        fpw = neg[neg.err == "FP"]
        dekat = 0
        for w in fpw.ws:
            tw = pd.Timestamp(w)
            prev = [pd.Timestamp(e) for e in ends if pd.Timestamp(e) <= tw]
            if prev and (tw - max(prev)).days <= 7:
                dekat += 1
        pk = f"Dari {len(fpw)} alarm palsu, {dekat} jatuh dalam 7 hari setelah akhir sebuah skenario kegagalan atau drift (sisa pengaruh pasca-kejadian)."
        print("\n" + pk)
        lap += [pk, ""]

        # --- per episode kegagalan mekanis
        eps = []
        for sid, g in te[(te.label_scope == "kegagalan_mekanis") & (te.y == 1)].groupby("scenario_id"):
            g = g.sort_values("ws")
            hit = g[g.pred == 1]
            r0 = g.iloc[0]
            eps.append((sid, grp.get(int(r0.cg), "?") if r0.cg == r0.cg else "?", r0.variant_sk, f(r0.lead_days, 1), len(g), len(hit),
                        f(float(hit.iloc[0].target_value), 1) if len(hit) else "tidak terdeteksi"))
        ke = ["Skenario", "Kelompok penyebab", "Varian", "Lead sebenarnya (hari)", "Jendela menurun", "Jendela terdeteksi", "Deteksi pertama (hari sebelum henti)"]
        print("\nPer episode kegagalan mekanis di test:\n" + tabel(ke, eps))
        lap += ["### Per episode kegagalan mekanis di test", "", md(ke, eps), ""]

        # --- fitur paling berpengaruh (validation)
        Xv, yv = va[cols].values.astype(float), va.y.values
        pi = permutation_importance(model, Xv, yv, scoring="average_precision", n_repeats=5, random_state=0, n_jobs=1)
        imp = sorted(zip(cols, pi.importances_mean), key=lambda t: -t[1])
        top = [(c, f(v)) for c, v in imp[:10]]
        kg = ["Fitur", "Turun PR-AUC jika diacak"]
        print("\n10 fitur paling berpengaruh (permutation importance di validation):\n" + tabel(kg, top))
        lap += ["### 10 fitur paling berpengaruh (permutation importance di validation)", "", md(kg, top), ""]
        grup_imp = {}
        for c, v in imp:
            grup_imp[c.split("__")[0]] = grup_imp.get(c.split("__")[0], 0) + max(v, 0)
        tg = sorted(grup_imp.items(), key=lambda t: -t[1])[:6]
        kg2 = ["Sinyal dasar", "Jumlah pengaruh fitur"]
        print("\nSinyal dasar paling berpengaruh:\n" + tabel(kg2, [(k, f(v)) for k, v in tg]))
        lap += ["### Sinyal dasar paling berpengaruh", "", md(kg2, [(k, f(v)) for k, v in tg]), ""]
    con.commit()
    con.close()
    out = os.path.join(a.keluar, "laporan_error_analysis.md")
    open(out, "w", encoding="utf-8").write("\n".join(lap))
    print(f"\nLaporan: {out}. Jendela yang salah tersimpan di tabel error_analysis.")


if __name__ == "__main__":
    main()
