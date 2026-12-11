"""
Model Optimization (kotak I, tahap 'Optimized Model').   Pemakaian: python bangun_model_optimasi.py [--db dataset.db] [--percobaan 8] [--seed-ulang 3]
Menjawab tiga temuan analisis_error.py:
  1. CMM1 baru terdeteksi di beberapa hari terakhir  -> uji fitur riwayat (rata-rata, nilai tertinggi, dan kenaikan 1 sampai 3 hari terakhir, model_umum.tambah_fitur_riwayat).
  2. Pemilihan model di validation kecil tidak stabil -> pemilihan konfigurasi memakai validasi silang menurut waktu (4 blok, ekspansif) pada train+validation, dengan purging
     (jendela latih dari skenario yang juga muncul di blok validasi dibuang).
  3. Ambang -> dipilih dari prediksi out-of-fold (gabungan blok validasi), bukan dari satu split kecil.
Dua perangkat fitur dibandingkan: 'dasar' (sama dengan kandidat) dan 'dasar+riwayat'. Per perangkat dan per keluarga model: konfigurasi acak dipilih berdasarkan PR-AUC rata-rata antar lipatan.
Test TIDAK dipakai untuk memilih apa pun: model akhir dilatih ulang pada train+validation dan dinilai sekali di test.
Menyimpan: models/optimasi_<MESIN>_<perangkat>_<model>.joblib, tabel model_run/model_metrics (stage 'optimized') dan model_experiment_cv, laporan_optimasi.md.
Prasyarat: bangun_model_kandidat.py sudah dijalankan (modulnya dipakai ulang). Data adalah simulasi.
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
import pandas as pd

import model_umum as mu
from bangun_model_kandidat import RUANG, buat, sampel, tersedia

warnings.filterwarnings("ignore")
VERSI = "optimasi-1.0"
PERANGKAT = ("dasar", "dasar+riwayat")
PRESISI_LAPORAN = (0.7, 0.8, 0.9)


def f(x, nd=3):
    return "n/a" if x is None or x != x else f"{x:.{nd}f}"


def ms(v):
    v = [x for x in v if x is not None and x == x]
    return "n/a" if not v else f"{np.mean(v):.3f} ± {np.std(v):.3f}"


def lipatan(dv):
    """Lipatan ekspansif menurut waktu: blok 1..k latih, blok k+1 validasi (k=1..3). Jendela latih dari skenario yang ada di blok validasi dibuang (purging)."""
    dv = dv.sort_values("ws").reset_index(drop=True)
    blok = np.array_split(np.arange(len(dv)), 4)
    out = []
    for k in range(1, 4):
        tr = dv.iloc[np.concatenate(blok[:k])]
        va = dv.iloc[blok[k]]
        sid = set(va.scenario_id.dropna())
        tr = tr[~tr.scenario_id.isin(sid)]
        out.append((tr, va))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    ap.add_argument("--percobaan", type=int, default=8)
    ap.add_argument("--seed-ulang", type=int, default=3)
    ap.add_argument("--presisi", type=float, default=0.8)
    ap.add_argument("--keluar", default=os.path.dirname(os.path.abspath(__file__)))
    a = ap.parse_args()
    task, feat_all, time_all, gen = mu.muat_tugas(a.db, riwayat=True)
    md = os.path.join(a.keluar, "models")
    os.makedirs(md, exist_ok=True)
    con = sqlite3.connect(a.db)
    con.executescript("""CREATE TABLE IF NOT EXISTS model_run (
        run_id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, stage TEXT, version TEXT, machine_id TEXT, model_name TEXT,
        n_features INTEGER, n_train INTEGER, n_val INTEGER, n_test INTEGER, presisi_target REAL, ambang REAL, ambang_catatan TEXT,
        generator_version TEXT, generator_seed INTEGER, model_path TEXT);
        CREATE TABLE IF NOT EXISTS model_metrics (run_id INTEGER NOT NULL REFERENCES model_run(run_id), split TEXT NOT NULL, metric TEXT NOT NULL, value REAL,
        PRIMARY KEY (run_id, split, metric));
        CREATE TABLE IF NOT EXISTS model_experiment_cv (exp_id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, version TEXT, machine_id TEXT, perangkat TEXT,
        model_name TEXT, trial INTEGER, params TEXT, cv_pr_auc_rata2 REAL, cv_pr_auc_per_lipatan TEXT, dipilih INTEGER DEFAULT 0);""")
    con.execute("DELETE FROM model_metrics WHERE run_id IN (SELECT run_id FROM model_run WHERE stage='optimized')")
    con.execute("DELETE FROM model_run WHERE stage='optimized'")
    con.execute("DELETE FROM model_experiment_cv")
    for fn in os.listdir(md):
        if fn.startswith("optimasi_") and fn.endswith(".joblib"):
            os.remove(os.path.join(md, fn))
    mulai = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    keluarga = [n for n in RUANG if tersedia(n)]
    ringkas = []
    lap = [f"# Laporan Optimasi Model ({VERSI})", "",
           f"Dibuat {mulai} UTC. Pemilihan konfigurasi: validasi silang menurut waktu (4 blok ekspansif) pada train+validation, {a.percobaan} konfigurasi acak per keluarga. "
           f"Ambang dari prediksi out-of-fold (precision target {a.presisi:.0%}). Model akhir dilatih pada train+validation dan dinilai sekali di test. Data adalah simulasi.", ""]
    for mid in sorted(task.machine_id.unique()):
        d = task[task.machine_id == mid].sort_values("ws")
        dv, te = d[d.split.isin(["train", "validation"])], d[d.split == "test"]
        base_cols, _ = mu.kolom_mesin(dv, [c for c in feat_all if not c.endswith(mu.RIWAYAT_SUFFIX)], time_all)
        riw_cols, _ = mu.kolom_mesin(dv, [c for c in feat_all if c.endswith(mu.RIWAYAT_SUFFIX)], time_all)
        kolom = {"dasar": base_cols, "dasar+riwayat": base_cols + riw_cols}
        gv, gs = gen.get(mid, (None, None))
        folds = lipatan(dv)
        folds = [(tr, va) for tr, va in folds if len(set(va.y)) == 2 and len(set(tr.y)) == 2]
        if len(folds) < 2 or len(set(te.y)) < 2:
            print(f"{mid}: data tidak cukup untuk validasi silang atau test; dilewati")
            continue
        print(f"\n{mid}: {len(folds)} lipatan; jendela menurun per blok validasi: {[int(va.y.sum()) for _, va in folds]}; fitur dasar {len(base_cols)}, riwayat +{len(riw_cols)}")
        lap += [f"## {mid}", "", f"Train+validation {len(dv)} jendela ({int(dv.y.sum())} menurun), test {len(te)} ({int(te.y.sum())}). Lipatan: {len(folds)}, jendela menurun per blok validasi {[int(va.y.sum()) for _, va in folds]}. "
                f"Fitur dasar {len(base_cols)}, fitur riwayat tambahan {len(riw_cols)}. Generator {gv}, seed {gs}.", "",
                "| Perangkat fitur | Model | CV PR-AUC (rata-rata lipatan) | PR-AUC test (rata-rata ± std seed) | Precision | Recall | Episode terdeteksi | Lead time median (hari) | Terlewat 3-14 hari |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for per in PERANGKAT:
            cols = kolom[per]
            if per == "dasar+riwayat" and not riw_cols:
                continue
            for nama in keluarga:
                rng = random.Random(f"{mid}-{per}-{nama}-cv")
                hasil = []
                for k in range(a.percobaan):
                    p = sampel(nama, rng)
                    skor = []
                    try:
                        for tr, va in folds:
                            m = buat(nama, p, 0, tr.y.values).fit(tr[cols].values.astype(float), tr.y.values)
                            skor.append(mu.skor_tanpa_ambang(va.y, m.predict_proba(va[cols].values.astype(float))[:, 1])["pr_auc"])
                    except Exception as e:
                        print(f"  {mid} {per} {nama} percobaan {k}: gagal ({type(e).__name__}); dilewati")
                        continue
                    cur = con.execute("INSERT INTO model_experiment_cv (started_at, version, machine_id, perangkat, model_name, trial, params, cv_pr_auc_rata2, cv_pr_auc_per_lipatan) VALUES (?,?,?,?,?,?,?,?,?)",
                                      (mulai, VERSI, mid, per, nama, k, json.dumps(p, default=str), float(np.mean(skor)), json.dumps([round(x, 4) for x in skor])))
                    hasil.append((float(np.mean(skor)), cur.lastrowid, p))
                if not hasil:
                    continue
                hasil.sort(key=lambda x: -x[0])
                cvpr, exp_id, p = hasil[0]
                con.execute("UPDATE model_experiment_cv SET dipilih=1 WHERE exp_id=?", (exp_id,))
                # prediksi out-of-fold untuk memilih ambang
                oy, op = [], []
                for tr, va in folds:
                    m = buat(nama, p, 0, tr.y.values).fit(tr[cols].values.astype(float), tr.y.values)
                    oy += list(va.y.values); op += list(m.predict_proba(va[cols].values.astype(float))[:, 1])
                oy, op = np.array(oy), np.array(op)
                amb = mu.pilih_ambang(oy, op, a.presisi)
                cat = "dipilih dari prediksi out-of-fold"
                if amb is None:
                    amb, cat = 0.5, f"tidak ada ambang dengan precision >= {a.presisi:.0%} di out-of-fold; dipakai 0.5"
                tests, rec, prec, eps_det, eps_n, leads_all, miss = [], [], [], [], [], [], []
                m0 = None
                for sd in range(a.seed_ulang):
                    m = buat(nama, p, sd, dv.y.values).fit(dv[cols].values.astype(float), dv.y.values)
                    pt = m.predict_proba(te[cols].values.astype(float))[:, 1]
                    st = mu.skor_tanpa_ambang(te.y, pt)
                    tests.append(st["pr_auc"])
                    mt = mu.metrik_ambang(te.y, pt, amb)
                    lt = mu.lead_time(te, pt, amb)
                    det = [x for x in lt if x[1]]
                    prec.append(mt["precision"]); rec.append(mt["recall"]); eps_det.append(len(det)); eps_n.append(len(lt))
                    leads_all += [x[2] for x in det if x[2] is not None]
                    fm = te.assign(pred=(pt >= amb).astype(int))
                    fm = fm[(fm.label_scope == "kegagalan_mekanis") & (fm.y == 1) & (fm.target_value >= 3) & (fm.target_value < 14)]
                    miss.append(float((fm.pred == 0).mean()) if len(fm) else float("nan"))
                    if sd == 0:
                        m0, mt0, pt0, st0, lt0, det0 = m, mt, pt, st, lt, det
                path = os.path.join(md, f"optimasi_{mid}_{per.replace('+', '_')}_{nama}.joblib")
                joblib.dump(dict(model=m0, features=cols, machine_id=mid, model_name=nama, perangkat_fitur=per, params=p, ambang=amb, presisi_target=a.presisi, version=VERSI,
                                 generator_version=gv, generator_seed=gs, trained_on="train+validation", task="menurun_vs_normal"), path)
                cur = con.execute("""INSERT INTO model_run (started_at, stage, version, machine_id, model_name, n_features, n_train, n_val, n_test, presisi_target, ambang, ambang_catatan,
                                     generator_version, generator_seed, model_path) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                  (mulai, "optimized", VERSI, mid, f"{per}|{nama}", len(cols), len(dv), 0, len(te), a.presisi, amb, cat, gv, gs, os.path.relpath(path, a.keluar)))
                rid = cur.lastrowid
                rows = [(rid, "cv", "pr_auc_rata2_lipatan", cvpr), (rid, "test", "pr_auc_rata2_seed", float(np.mean(tests))), (rid, "test", "pr_auc_std_seed", float(np.std(tests))),
                        (rid, "test", "roc_auc", st0["roc_auc"])]
                rows += [(rid, "test", k2, float(v)) for k2, v in mt0.items() if k2 != "ambang"]
                rows += [(rid, "test", "episode_kegagalan", len(lt0)), (rid, "test", "episode_terdeteksi", len(det0)),
                         (rid, "test", "lead_time_median_hari", float(np.median(leads_all)) if leads_all else None),
                         (rid, "test", "tingkat_terlewat_3_14_hari", float(np.nanmean(miss)) if not all(x != x for x in miss) else None)]
                con.executemany("INSERT OR REPLACE INTO model_metrics VALUES (?,?,?,?)", rows)
                ld = float(np.median(leads_all)) if leads_all else None
                ms_ = float(np.nanmean(miss)) if not all(x != x for x in miss) else None
                baris = (per, nama, f(cvpr), ms(tests), f(np.mean(prec)), f(np.mean(rec)), f"{np.mean(eps_det):.1f}/{eps_n[0]}", f(ld, 1), f(ms_))
                lap.append("| " + " | ".join(baris) + " |")
                ringkas.append((mid,) + baris)
                print(f"{mid} {per:14s} {nama:22s} CV PR-AUC {f(cvpr)}  test PR-AUC {ms(tests)}")
        base = con.execute("""SELECT r.model_name, m.value FROM model_run r JOIN model_metrics m USING(run_id) WHERE r.stage='candidate' AND r.machine_id=? AND m.split='test' AND m.metric='pr_auc_rata2_seed'
                              ORDER BY m.value DESC""", (mid,)).fetchall()
        if base:
            lap += ["", "Pembanding, kandidat sebelumnya (PR-AUC test rata-rata seed): " + ", ".join(f"{n} {f(v)}" for n, v in base) + "."]
        lap.append("")
    con.commit()
    con.close()
    kepala = ["Mesin", "Fitur", "Model", "CV PR-AUC", "PR-AUC test", "Precision", "Recall", "Episode", "Lead(hari)", "Terlewat 3-14h"]
    lebar = [max(len(str(r[i])) for r in [kepala] + ringkas) for i in range(len(kepala))]
    garis = "+-" + "-+-".join("-" * w for w in lebar) + "-+"
    print("\nRINGKASAN OPTIMASI (test hanya untuk pelaporan; pemilihan lewat validasi silang)")
    print(garis)
    print("| " + " | ".join(str(c).ljust(w) for c, w in zip(kepala, lebar)) + " |")
    print(garis)
    for r in ringkas:
        print("| " + " | ".join(str(c).ljust(w) for c, w in zip(r, lebar)) + " |")
    print(garis)
    out = os.path.join(a.keluar, "laporan_optimasi.md")
    open(out, "w", encoding="utf-8").write("\n".join(lap))
    print(f"\nLaporan: {out}")


if __name__ == "__main__":
    main()
