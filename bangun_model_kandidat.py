"""
Model Training & Experimentation (kotak I, tahap 'Trained Candidate Models').   Pemakaian: python bangun_model_kandidat.py [--db dataset.db] [--percobaan 12] [--seed-ulang 5]
Untuk tiap mesin dan tiap keluarga model, dicoba beberapa konfigurasi acak (random search) DENGAN DILATIH DI TRAIN DAN DINILAI DI VALIDATION (PR-AUC).
Test tidak dipakai untuk memilih apa pun. Konfigurasi terbaik tiap keluarga diulang dengan beberapa seed model untuk melihat kestabilannya,
ambang dipilih di validation (precision target, bawaan 0.8), lalu hasilnya dinilai di test.
Keluarga model: random_forest, hist_gradient_boosting, xgboost, lightgbm (yang belum terpasang dilewati; pip install xgboost lightgbm).
Menyimpan: models/kandidat_<MESIN>_<model>.joblib (seed pertama), tabel model_experiment (SEMUA percobaan), model_run + model_metrics (stage 'candidate'),
laporan_kandidat.md. Hasil baseline dari bangun_model_baseline.py ditampilkan sebagai pembanding bila ada.
Catatan: data adalah simulasi. Angka menunjukkan model menangkap pola yang ditanam generator, bukan akurasi di mesin sungguhan.
"""
import argparse
import json
import os
import random
import sqlite3
import warnings
from datetime import datetime, timezone

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline

import model_umum as mu

warnings.filterwarnings("ignore")
VERSI = "kandidat-1.0"

try:
    from xgboost import XGBClassifier
except Exception:
    XGBClassifier = None
try:
    from lightgbm import LGBMClassifier
except Exception:
    LGBMClassifier = None

RUANG = {
    "random_forest": dict(n_estimators=[200, 400], max_depth=[None, 6, 12], min_samples_leaf=[1, 3, 5], max_features=["sqrt", 0.3],
                          class_weight=["balanced_subsample", None]),
    "hist_gradient_boosting": dict(learning_rate=[0.03, 0.05, 0.1], max_iter=[100, 200, 300], max_depth=[None, 3, 5], min_samples_leaf=[10, 20, 40],
                                   l2_regularization=[0.0, 1.0, 10.0], class_weight=[None, "balanced"]),
    "xgboost": dict(n_estimators=[100, 200, 400], max_depth=[3, 4, 6], learning_rate=[0.03, 0.05, 0.1], subsample=[0.7, 1.0],
                    colsample_bytree=[0.6, 1.0], min_child_weight=[1, 5], reg_lambda=[1.0, 10.0], pos_bobot=[False, True]),
    "lightgbm": dict(n_estimators=[100, 200, 400], num_leaves=[7, 15, 31], learning_rate=[0.03, 0.05, 0.1], min_child_samples=[10, 20, 40],
                     subsample=[0.7, 1.0], colsample_bytree=[0.6, 1.0], reg_lambda=[0.0, 1.0, 10.0], class_weight=[None, "balanced"]),
}
PRESISI_LAPORAN = (0.7, 0.8, 0.9)

DDL = """
CREATE TABLE IF NOT EXISTS model_experiment (
    exp_id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, version TEXT, machine_id TEXT, model_name TEXT, trial INTEGER,
    params TEXT, val_pr_auc REAL, val_roc_auc REAL, dipilih INTEGER DEFAULT 0
);
"""


def buat(nama, p, seed, y):
    p = dict(p)
    if nama == "random_forest":
        return make_pipeline(SimpleImputer(strategy="median"), RandomForestClassifier(random_state=seed, n_jobs=-1, **p))
    if nama == "hist_gradient_boosting":
        return HistGradientBoostingClassifier(random_state=seed, **p)
    if nama == "xgboost":
        pos_bobot = p.pop("pos_bobot")
        spw = float((y == 0).sum()) / max(1.0, float((y == 1).sum())) if pos_bobot else 1.0
        return XGBClassifier(random_state=seed, n_jobs=-1, eval_metric="logloss", scale_pos_weight=spw, verbosity=0, **p)
    return LGBMClassifier(random_state=seed, n_jobs=-1, verbose=-1, **p)


def tersedia(nama):
    return not ((nama == "xgboost" and XGBClassifier is None) or (nama == "lightgbm" and LGBMClassifier is None))


def sampel(nama, rng):
    return {k: rng.choice(v) for k, v in RUANG[nama].items()}


def f(x, nd=3):
    return "n/a" if x is None or x != x else f"{x:.{nd}f}"


def ms(v):
    v = [x for x in v if x is not None and x == x]
    return "n/a" if not v else f"{np.mean(v):.3f} ± {np.std(v):.3f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    ap.add_argument("--percobaan", type=int, default=12, help="jumlah konfigurasi acak per keluarga model per mesin")
    ap.add_argument("--seed-ulang", type=int, default=5, help="jumlah seed model untuk uji kestabilan konfigurasi terbaik")
    ap.add_argument("--presisi", type=float, default=0.8)
    ap.add_argument("--keluar", default=os.path.dirname(os.path.abspath(__file__)))
    a = ap.parse_args()
    task, feat_all, time_all, gen = mu.muat_tugas(a.db)
    md = os.path.join(a.keluar, "models")
    os.makedirs(md, exist_ok=True)
    con = sqlite3.connect(a.db)
    con.executescript("""CREATE TABLE IF NOT EXISTS model_run (
        run_id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, stage TEXT, version TEXT, machine_id TEXT, model_name TEXT,
        n_features INTEGER, n_train INTEGER, n_val INTEGER, n_test INTEGER, presisi_target REAL, ambang REAL, ambang_catatan TEXT,
        generator_version TEXT, generator_seed INTEGER, model_path TEXT);
        CREATE TABLE IF NOT EXISTS model_metrics (run_id INTEGER NOT NULL REFERENCES model_run(run_id), split TEXT NOT NULL, metric TEXT NOT NULL, value REAL,
        PRIMARY KEY (run_id, split, metric));""" + DDL)
    # jalankan ulang aman: buang hasil kandidat sebelumnya
    con.execute("DELETE FROM model_metrics WHERE run_id IN (SELECT run_id FROM model_run WHERE stage='candidate')")
    con.execute("DELETE FROM model_run WHERE stage='candidate'")
    con.execute("DELETE FROM model_experiment")
    for fn in os.listdir(md):
        if fn.startswith("kandidat_") and fn.endswith(".joblib"):
            os.remove(os.path.join(md, fn))
    mulai = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    keluarga = [n for n in RUANG if tersedia(n)]
    dilewati = [n for n in RUANG if not tersedia(n)]
    if dilewati:
        print(f"Dilewati (belum terpasang): {', '.join(dilewati)}. Pasang dengan: pip install xgboost lightgbm")
    ringkas, lap = [], [f"# Laporan Model Kandidat ({VERSI})", "",
                        f"Dibuat {mulai} UTC. Per mesin dan keluarga model: {a.percobaan} konfigurasi acak dipilih berdasarkan PR-AUC di validation; konfigurasi terbaik diulang dengan {a.seed_ulang} seed model.",
                        f"Ambang dipilih di validation (precision target {a.presisi:.0%}); test hanya untuk pelaporan. Data adalah simulasi, bukan akurasi di mesin sungguhan.", ""]
    for mid in sorted(task.machine_id.unique()):
        d = task[task.machine_id == mid].sort_values("ws")
        tr, va, te = (d[d.split == s] for s in ("train", "validation", "test"))
        feat_cols, _ = mu.kolom_mesin(tr, feat_all, time_all)
        gv, gs = gen.get(mid, (None, None))
        if min(len(set(x.y)) for x in (tr, va, te)) < 2:
            print(f"{mid}: salah satu split hanya punya satu kelas, dilewati")
            continue
        Xtr, Xva, Xte = tr[feat_cols].values.astype(float), va[feat_cols].values.astype(float), te[feat_cols].values.astype(float)
        ytr = tr.y.values
        rows_tbl = []
        for nama in keluarga:
            rng = random.Random(f"{mid}-{nama}-pencarian")
            terbaik, hasil = None, []
            for k in range(a.percobaan):
                p = sampel(nama, rng)
                try:
                    m = buat(nama, p, 0, ytr).fit(Xtr, ytr)
                    pv = m.predict_proba(Xva)[:, 1]
                except Exception as e:
                    print(f"  {mid} {nama} percobaan {k}: gagal ({type(e).__name__}: {str(e)[:60]}); dilewati")
                    continue
                sk = mu.skor_tanpa_ambang(va.y, pv)
                cur = con.execute("INSERT INTO model_experiment (started_at, version, machine_id, model_name, trial, params, val_pr_auc, val_roc_auc) VALUES (?,?,?,?,?,?,?,?)",
                                  (mulai, VERSI, mid, nama, k, json.dumps(p, default=str), sk["pr_auc"], sk["roc_auc"]))
                hasil.append((sk["pr_auc"], cur.lastrowid, p))
            if not hasil:
                continue
            hasil.sort(key=lambda x: -x[0])
            val_pr, exp_id, p = hasil[0]
            con.execute("UPDATE model_experiment SET dipilih=1 WHERE exp_id=?", (exp_id,))
            vals, tests, ambs, recs, precs, eps, leads_all = [], [], [], [], [], [], []
            m0 = None
            for sd in range(a.seed_ulang):
                m = buat(nama, p, sd, ytr).fit(Xtr, ytr)
                if sd == 0:
                    m0 = m
                pv, pt = m.predict_proba(Xva)[:, 1], m.predict_proba(Xte)[:, 1]
                vals.append(mu.skor_tanpa_ambang(va.y, pv)["pr_auc"])
                st = mu.skor_tanpa_ambang(te.y, pt)
                tests.append(st["pr_auc"])
                amb = mu.pilih_ambang(va.y, pv, a.presisi)
                cat = "dipilih di validation"
                if amb is None:
                    amb, cat = 0.5, f"tidak ada ambang dengan precision >= {a.presisi:.0%} di validation; dipakai 0.5"
                mt = mu.metrik_ambang(te.y, pt, amb)
                lt = mu.lead_time(te, pt, amb)
                det = [x for x in lt if x[1]]
                if sd == 0:
                    pv0, pt0, mt0, st0, lt0, amb0, cat0 = pv, pt, mt, st, lt, amb, cat
                    rec_at = {}
                    for pp in PRESISI_LAPORAN:
                        ap_ = mu.pilih_ambang(va.y, pv, pp)
                        rec_at[pp] = None if ap_ is None else mu.metrik_ambang(te.y, pt, ap_)
                recs.append(mt["recall"]); precs.append(mt["precision"]); eps.append(len(det))
                ambs.append(amb)
            det0 = [x for x in lt0 if x[1]]
            leads0 = sorted(x[2] for x in det0 if x[2] is not None)
            path = os.path.join(md, f"kandidat_{mid}_{nama}.joblib")
            joblib.dump(dict(model=m0, features=feat_cols, machine_id=mid, model_name=nama, params=p, ambang=amb0, presisi_target=a.presisi, version=VERSI,
                             generator_version=gv, generator_seed=gs, trained_on="train", task="menurun_vs_normal"), path)
            cur = con.execute("""INSERT INTO model_run (started_at, stage, version, machine_id, model_name, n_features, n_train, n_val, n_test, presisi_target, ambang, ambang_catatan,
                                 generator_version, generator_seed, model_path) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (mulai, "candidate", VERSI, mid, nama, len(feat_cols), len(tr), len(va), len(te), a.presisi, amb0, cat0, gv, gs, os.path.relpath(path, a.keluar)))
            rid = cur.lastrowid
            rows = [(rid, "validation", "pr_auc", vals[0]), (rid, "validation", "pr_auc_rata2_seed", float(np.mean(vals))), (rid, "validation", "pr_auc_std_seed", float(np.std(vals))),
                    (rid, "test", "pr_auc", tests[0]), (rid, "test", "roc_auc", st0["roc_auc"]), (rid, "test", "pr_auc_rata2_seed", float(np.mean(tests))),
                    (rid, "test", "pr_auc_std_seed", float(np.std(tests)))]
            rows += [(rid, "test", k2, float(v)) for k2, v in mt0.items() if k2 != "ambang"]
            for pp, r in rec_at.items():
                rows.append((rid, "test", f"recall_pada_precision_{int(pp * 100)}", None if r is None else r["recall"]))
            rows += [(rid, "test", "episode_kegagalan", len(lt0)), (rid, "test", "episode_terdeteksi", len(det0)),
                     (rid, "test", "lead_time_median_hari", float(np.median(leads0)) if leads0 else None)]
            con.executemany("INSERT OR REPLACE INTO model_metrics VALUES (?,?,?,?)", rows)
            rows_tbl.append((nama, vals, tests, mt0, rec_at, lt0, det0, leads0, p))
            ringkas.append((mid, nama, ms(vals), ms(tests), f(mt0["precision"]), f(mt0["recall"]), f(mt0["f1"]), f"{len(det0)}/{len(lt0)}",
                            f(float(np.median(leads0)) if leads0 else None, 1)))
            print(f"{mid} {nama:22s} val PR-AUC {ms(vals)}  test PR-AUC {ms(tests)}")
        base = con.execute("""SELECT m.value FROM model_run r JOIN model_metrics m USING(run_id) WHERE r.stage='baseline' AND r.machine_id=? AND r.model_name='hist_gradient_boosting'
                              AND m.split='test' AND m.metric='pr_auc'""", (mid,)).fetchone()
        lap += [f"## {mid}", "", f"Jendela: train {len(tr)} ({int(tr.y.sum())} menurun), validation {len(va)} ({int(va.y.sum())}), test {len(te)} ({int(te.y.sum())}). Fitur sinyal: {len(feat_cols)}. Generator {gv}, seed {gs}.", "",
                "| Model | PR-AUC val (rata-rata ± std seed) | PR-AUC test (rata-rata ± std seed) | Precision | Recall | F1 | Episode terdeteksi | Lead time median (hari) |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for nama, vals, tests, mt0, rec_at, lt0, det0, leads0, p in rows_tbl:
            lap.append(f"| {nama} | {ms(vals)} | {ms(tests)} | {f(mt0['precision'])} | {f(mt0['recall'])} | {f(mt0['f1'])} | {len(det0)} dari {len(lt0)} | {f(float(np.median(leads0)) if leads0 else None, 1)} |")
        if base:
            lap += ["", f"Pembanding: baseline hist_gradient_boosting (bangun_model_baseline.py) PR-AUC test = {f(base[0])}."]
        lap += ["", "Konfigurasi terbaik di validation:", ""] + [f"- {nama}: `{json.dumps(p, default=str)}`" for nama, *_, p in rows_tbl] + [""]
    con.commit()
    con.close()
    kepala = ["Mesin", "Model", "PR-AUC val", "PR-AUC test", "Precision", "Recall", "F1", "Episode", "Lead(hari)"]
    lebar = [max(len(str(r[i])) for r in [kepala] + ringkas) for i in range(len(kepala))]
    garis = "+-" + "-+-".join("-" * w for w in lebar) + "-+"
    print("\nRINGKASAN KANDIDAT (PR-AUC rata-rata ± std dari seed; precision/recall dari seed pertama)")
    print(garis)
    print("| " + " | ".join(str(c).ljust(w) for c, w in zip(kepala, lebar)) + " |")
    print(garis)
    for r in ringkas:
        print("| " + " | ".join(str(c).ljust(w) for c, w in zip(r, lebar)) + " |")
    print(garis)
    out = os.path.join(a.keluar, "laporan_kandidat.md")
    open(out, "w", encoding="utf-8").write("\n".join(lap))
    print(f"\nModel kandidat di {md}, semua percobaan di tabel model_experiment, laporan: {out}")


if __name__ == "__main__":
    main()
