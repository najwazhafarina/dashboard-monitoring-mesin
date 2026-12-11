"""
Baseline Model (kotak I, tahap 'Baseline Model Development').   Pemakaian: python bangun_model_baseline.py [--db dataset.db] [--presisi 0.8]
Melatih tiga model PER MESIN pada split train, memilih ambang pada split validation, lalu menilai pada split test (test tidak dipakai untuk memilih apa pun):
  1. time_only_baseline        HistGradientBoosting dengan fitur waktu saja (jam, hari, hari sejak kalibrasi). Pembanding: apakah fitur sinyal memang menambah informasi.
  2. logistic_regression       Standarisasi + regresi logistik (class_weight seimbang). Pembanding linear.
  3. hist_gradient_boosting    Histogram-Based Gradient Boosting, pengaturan bawaan sama dengan validasi_dataset.py. Calon baseline utama.
Menyimpan: models/baseline_<MESIN>_<model>.joblib, tabel model_run dan model_metrics di database, dan laporan_baseline.md.
Metrik: PR-AUC (utama), ROC-AUC, precision/recall/F1 dan matriks kebingungan pada ambang yang dipilih di validation, recall pada precision 70/80/90%,
dan lead time deteksi (hari sebelum henti) per episode kegagalan mekanis di test.
Catatan: data adalah simulasi. Angka ini menunjukkan model menangkap pola yang ditanam generator, bukan akurasi di mesin sungguhan.
"""
import argparse
import json
import os
import sqlite3
import sys
import warnings
from datetime import datetime, timezone

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import model_umum as mu

warnings.filterwarnings("ignore")
VERSI = "baseline-1.0"
SEED = 0
PRESISI_LAPORAN = (0.7, 0.8, 0.9)

DDL = """
CREATE TABLE IF NOT EXISTS model_run (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, stage TEXT, version TEXT, machine_id TEXT, model_name TEXT,
    n_features INTEGER, n_train INTEGER, n_val INTEGER, n_test INTEGER, presisi_target REAL, ambang REAL, ambang_catatan TEXT,
    generator_version TEXT, generator_seed INTEGER, model_path TEXT
);
CREATE TABLE IF NOT EXISTS model_metrics (
    run_id INTEGER NOT NULL REFERENCES model_run(run_id), split TEXT NOT NULL, metric TEXT NOT NULL, value REAL,
    PRIMARY KEY (run_id, split, metric)
);
"""


def buat_model(nama):
    if nama == "logistic_regression":
        return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced", random_state=SEED))
    return HistGradientBoostingClassifier(max_iter=150, learning_rate=0.1, random_state=SEED)


def f(x, nd=3):
    return "n/a" if x is None or x != x else f"{x:.{nd}f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    ap.add_argument("--presisi", type=float, default=0.8, help="precision target untuk memilih ambang (usulan awal 0.8, tunggu keputusan Pak Edwin)")
    ap.add_argument("--keluar", default=os.path.dirname(os.path.abspath(__file__)))
    a = ap.parse_args()
    task, feat_all, time_all, gen = mu.muat_tugas(a.db)
    os.makedirs(os.path.join(a.keluar, "models"), exist_ok=True)
    con = sqlite3.connect(a.db)
    con.executescript(DDL)
    # jalankan ulang aman: buang hasil baseline sebelumnya (tabel dan berkas model lama dengan nama berbeda ikut dibersihkan)
    con.execute("DELETE FROM model_metrics WHERE run_id IN (SELECT run_id FROM model_run WHERE stage='baseline')")
    con.execute("DELETE FROM model_run WHERE stage='baseline'")
    md = os.path.join(a.keluar, "models")
    for fn in os.listdir(md):
        if fn.startswith("baseline_") and fn.endswith(".joblib"):
            os.remove(os.path.join(md, fn))
    ringkas = []
    mulai = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    lap = [f"# Laporan Baseline Model ({VERSI})", "",
           f"Dibuat {mulai} UTC. Tugas: membedakan jendela 4 jam 'menurun' dari 'normal', satu model per mesin. Precision target untuk ambang: {a.presisi:.0%} (dipilih di validation).",
           "Data adalah simulasi: angka di bawah menunjukkan model menangkap pola yang ditanam generator, bukan akurasi di mesin sungguhan.", ""]
    for mid in sorted(task.machine_id.unique()):
        d = task[task.machine_id == mid].sort_values("ws")
        tr, va, te = (d[d.split == s] for s in ("train", "validation", "test"))
        feat_cols, time_cols = mu.kolom_mesin(tr, feat_all, time_all)
        gv, gs = gen.get(mid, (None, None))
        lap += [f"## {mid}", "",
                f"Jendela: train {len(tr)} ({int(tr.y.sum())} menurun), validation {len(va)} ({int(va.y.sum())}), test {len(te)} ({int(te.y.sum())}). Fitur: {len(feat_cols)} (sinyal), {len(time_cols)} (waktu). Generator {gv}, seed {gs}.", ""]
        if min(len(set(x.y)) for x in (tr, va, te)) < 2:
            lap += ["Salah satu split hanya punya satu kelas; model dilewati.", ""]
            print(f"{mid}: salah satu split hanya punya satu kelas, dilewati")
            continue
        baris = []
        for nama, cols in (("time_only_baseline", time_cols), ("logistic_regression", feat_cols), ("hist_gradient_boosting", feat_cols)):
            m = buat_model(nama)
            m.fit(tr[cols], tr.y)
            p_va, p_te = m.predict_proba(va[cols])[:, 1], m.predict_proba(te[cols])[:, 1]
            sk_va, sk_te = mu.skor_tanpa_ambang(va.y, p_va), mu.skor_tanpa_ambang(te.y, p_te)
            amb = mu.pilih_ambang(va.y, p_va, a.presisi)
            cat = "dipilih di validation"
            if amb is None:
                amb = 0.5
                cat = f"tidak ada ambang dengan precision >= {a.presisi:.0%} di validation; dipakai 0.5"
            mt = mu.metrik_ambang(te.y, p_te, amb)
            rec_at = {}
            for pt in PRESISI_LAPORAN:
                ap_ = mu.pilih_ambang(va.y, p_va, pt)
                rec_at[pt] = None if ap_ is None else mu.metrik_ambang(te.y, p_te, ap_)
            lt = mu.lead_time(te, p_te, amb)
            det = [x for x in lt if x[1]]
            leads = sorted(x[2] for x in det if x[2] is not None)
            path = os.path.join(a.keluar, "models", f"baseline_{mid}_{nama}.joblib")
            joblib.dump(dict(model=m, features=cols, machine_id=mid, model_name=nama, ambang=amb, presisi_target=a.presisi, version=VERSI,
                             generator_version=gv, generator_seed=gs, trained_on="train", task="menurun_vs_normal"), path)
            cur = con.execute("""INSERT INTO model_run (started_at, stage, version, machine_id, model_name, n_features, n_train, n_val, n_test, presisi_target, ambang, ambang_catatan,
                                 generator_version, generator_seed, model_path) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (mulai, "baseline", VERSI, mid, nama, len(cols), len(tr), len(va), len(te), a.presisi, amb, cat, gv, gs, os.path.relpath(path, a.keluar)))
            rid = cur.lastrowid
            rows = [(rid, "validation", k, v) for k, v in sk_va.items()] + [(rid, "test", k, v) for k, v in sk_te.items()]
            rows += [(rid, "test", k, float(v)) for k, v in mt.items() if k != "ambang"]
            for pt, r in rec_at.items():
                rows.append((rid, "test", f"recall_pada_precision_{int(pt * 100)}", None if r is None else r["recall"]))
                rows.append((rid, "test", f"precision_aktual_pada_{int(pt * 100)}", None if r is None else r["precision"]))
            rows += [(rid, "test", "episode_kegagalan", len(lt)), (rid, "test", "episode_terdeteksi", len(det)),
                     (rid, "test", "lead_time_median_hari", float(np.median(leads)) if leads else None)]
            con.executemany("INSERT OR REPLACE INTO model_metrics VALUES (?,?,?,?)", rows)
            baris.append((nama, sk_va, sk_te, mt, rec_at, lt, det, leads, cat))
            ringkas.append((mid, nama, sk_te["pr_auc"], sk_te["roc_auc"], mt["precision"], mt["recall"], mt["f1"], amb, f"{len(det)}/{len(lt)}",
                            float(np.median(leads)) if leads else None))
            print(f"{mid} {nama:17s} PR-AUC test {f(sk_te['pr_auc'])}  ROC-AUC {f(sk_te['roc_auc'])}  precision {f(mt['precision'])} recall {f(mt['recall'])} @ambang {amb:.3f}  episode {len(det)}/{len(lt)}")
        lap += ["| Model | PR-AUC val | PR-AUC test | ROC-AUC test | Precision | Recall | F1 | TP / FP / FN / TN | Episode terdeteksi | Lead time median (hari) |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for nama, sv, st, mt, rec_at, lt, det, leads, cat in baris:
            lap.append(f"| {nama} | {f(sv['pr_auc'])} | {f(st['pr_auc'])} | {f(st['roc_auc'])} | {f(mt['precision'])} | {f(mt['recall'])} | {f(mt['f1'])} | "
                       f"{mt['tp']} / {mt['fp']} / {mt['fn']} / {mt['tn']} | {len(det)} dari {len(lt)} | {f(float(np.median(leads)) if leads else None, 1)} |")
        lap += ["", f"Recall pada test untuk tiga precision target (ambang dipilih di validation; precision yang benar-benar tercapai di test dalam kurung):", "",
                "| Model | " + " | ".join(f"Recall pada precision {int(p * 100)}%" for p in PRESISI_LAPORAN) + " |", "| --- | " + " | ".join("---" for _ in PRESISI_LAPORAN) + " |"]
        for nama, sv, st, mt, rec_at, lt, det, leads, cat in baris:
            lap.append(f"| {nama} | " + " | ".join("n/a" if rec_at[p] is None else f"{f(rec_at[p]['recall'])} ({f(rec_at[p]['precision'])})" for p in PRESISI_LAPORAN) + " |")
        cats = {b[0]: b[8] for b in baris if not b[8].startswith("dipilih")}
        if cats:
            lap += ["", "Catatan ambang: " + "; ".join(f"{k}: {v}" for k, v in cats.items())]
        lap.append("")
    con.commit()
    con.close()
    out = os.path.join(a.keluar, "laporan_baseline.md")
    open(out, "w", encoding="utf-8").write("\n".join(lap))
    kepala = ["Mesin", "Model", "PR-AUC", "ROC-AUC", "Precision", "Recall", "F1", "Ambang", "Episode", "Lead(hari)"]
    isi = [[m, n, f(a1), f(a2), f(a3), f(a4), f(a5), f(a6), ep, f(ld, 1)] for m, n, a1, a2, a3, a4, a5, a6, ep, ld in ringkas]
    lebar = [max(len(str(r[i])) for r in [kepala] + isi) for i in range(len(kepala))]
    garis = "+-" + "-+-".join("-" * w for w in lebar) + "-+"
    print("\nRINGKASAN HASIL TEST (ambang dipilih di validation)")
    print(garis)
    print("| " + " | ".join(str(c).ljust(w) for c, w in zip(kepala, lebar)) + " |")
    print(garis)
    for r in isi:
        print("| " + " | ".join(str(c).ljust(w) for c, w in zip(r, lebar)) + " |")
    print(garis)
    print(f"\nModel tersimpan di {os.path.join(a.keluar, 'models')}, ringkasan di tabel model_run dan model_metrics, laporan: {out}")


if __name__ == "__main__":
    main()