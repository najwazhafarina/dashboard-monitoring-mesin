"""
Model Validation + Final Selection (kotak I, tahap 'Validation Result' dan 'Validated Final Model').
Pemakaian: python validasi_model_final.py [--seeds 0 3 7 11] [--db dataset.db]
Model final: random_forest (hasil analisis_stabilitas.py) dengan konfigurasi tetap, satu model per mesin.
BAGIAN 1 - Validasi terhadap kriteria keberhasilan (ditetapkan di bawah SEBELUM melihat hasil) pada beberapa seed generator.
  Dua cara memilih ambang dibandingkan: A = dari validation (model dilatih di train); B = dari prediksi out-of-fold validasi silang waktu pada train+validation
  (model akhir dilatih di train+validation). Cara yang precision-nya lebih dekat ke target di semua seed dan lebih stabil yang dipakai.
BAGIAN 2 - Model final: dilatih ulang pada SEMUA data berlabel di --db, ambang dari prediksi out-of-fold, disimpan ke models/final_<MESIN>.joblib
  lengkap dengan dua ambang (risiko tinggi dan sedang), daftar fitur, dan metadata. Menulis model_card.md dan tabel model_final.
Kriteria bawaan (usulan, perlu disepakati dengan Pak Edwin; ubah lewat argumen):
  K1 median PR-AUC test >= 0.70 | K2 mengalahkan model hanya-waktu minimal 0.10 PR-AUC | K3 episode kegagalan terdeteksi >= 80% (semua seed) |
  K4 lead time median >= 3 hari | K5 precision median >= 0.70 dan recall median >= 0.60 | K6 PR-AUC test terendah antar seed >= 0.50
Data adalah simulasi: hasil menunjukkan model menangkap pola yang ditanam generator, bukan akurasi di mesin sungguhan.
"""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
import warnings
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline

import model_umum as mu

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
VERSI = "final-1.0"
KONFIG = dict(n_estimators=400, min_samples_leaf=3, max_features="sqrt", class_weight="balanced_subsample")


def rf(seed):
    return make_pipeline(SimpleImputer(strategy="median"), RandomForestClassifier(random_state=seed, n_jobs=-1, **KONFIG))


def f(x, nd=3):
    return "n/a" if x is None or x != x else f"{x:.{nd}f}"


def tabel(kepala, baris):
    lebar = [max(len(str(r[i])) for r in [kepala] + baris) for i in range(len(kepala))]
    g = "+-" + "-+-".join("-" * w for w in lebar) + "-+"
    return "\n".join([g, "| " + " | ".join(str(c).ljust(w) for c, w in zip(kepala, lebar)) + " |", g] +
                     ["| " + " | ".join(str(c).ljust(w) for c, w in zip(r, lebar)) + " |" for r in baris] + [g])


def md(kepala, baris):
    return "\n".join(["| " + " | ".join(kepala) + " |", "| " + " | ".join("---" for _ in kepala) + " |"] + ["| " + " | ".join(str(c) for c in r) + " |" for r in baris])


def oof(dv, cols, seed=0):
    ys, ps = [], []
    for tr, va in mu.lipatan_waktu(dv):
        m = rf(seed).fit(tr[cols].values.astype(float), tr.y.values)
        ys += list(va.y.values); ps += list(m.predict_proba(va[cols].values.astype(float))[:, 1])
    return np.array(ys), np.array(ps)


def waktu_saja(tr, te, time_cols):
    m = HistGradientBoostingClassifier(max_iter=150, learning_rate=0.1, random_state=0).fit(tr[time_cols], tr.y)
    return mu.skor_tanpa_ambang(te.y, m.predict_proba(te[time_cols])[:, 1])["pr_auc"]


def metrik_split(te, pt, amb):
    mt = mu.metrik_ambang(te.y, pt, amb)
    lt = mu.lead_time(te, pt, amb)
    det = [x for x in lt if x[1]]
    return mt, len(lt), len(det), [x[2] for x in det if x[2] is not None]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(HERE, "dataset.db"))
    ap.add_argument("--seeds", type=int, nargs="+", default=[0, 3, 7, 11])
    ap.add_argument("--presisi", type=float, default=0.8, help="precision target untuk risiko tinggi")
    ap.add_argument("--presisi-sedang", type=float, default=0.5, help="precision target untuk risiko sedang")
    ap.add_argument("--k1", type=float, default=0.70); ap.add_argument("--k2", type=float, default=0.10); ap.add_argument("--k3", type=float, default=0.80)
    ap.add_argument("--k4", type=float, default=3.0); ap.add_argument("--k5p", type=float, default=0.70); ap.add_argument("--k5r", type=float, default=0.60)
    ap.add_argument("--k6", type=float, default=0.50)
    ap.add_argument("--excel", default="catatan_perbaikan_template.xlsx")
    ap.add_argument("--lewati-seed", action="store_true", help="lewati bagian 1 (langsung bangun model final)")
    a = ap.parse_args()
    lap = ["# Laporan Validasi dan Model Final", "", f"Dibuat {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')} UTC. Model: random_forest {json.dumps(KONFIG)}. Data adalah simulasi.", ""]
    rows = []
    if not a.lewati_seed:
        os.makedirs(os.path.join(HERE, "stabilitas"), exist_ok=True)
        for off in a.seeds:
            db = os.path.join(HERE, "stabilitas", f"dataset_s{off}.db")
            if os.path.exists(db):
                os.remove(db)
            print(f"[seed-offset {off}] membangun data ... ", end="", flush=True)
            r = subprocess.run([sys.executable, "jalankan_semua.py", "--db", db, "--seed-offset", str(off), "--excel", a.excel], cwd=HERE, capture_output=True, text=True)
            if r.returncode != 0:
                print("GAGAL\n" + (r.stdout + r.stderr)[-1500:]); continue
            task, feat_all, time_all, gen = mu.muat_tugas(db)
            for mid in sorted(task.machine_id.unique()):
                d = task[task.machine_id == mid].sort_values("ws")
                tr, va, te = (d[d.split == s] for s in ("train", "validation", "test"))
                dv = d[d.split.isin(["train", "validation"])]
                cols, tcols = mu.kolom_mesin(tr, feat_all, time_all)
                if min(len(set(x.y)) for x in (tr, va, te)) < 2:
                    continue
                base = waktu_saja(tr, te, tcols)
                # A: ambang dari validation, model dilatih di train
                mA = rf(0).fit(tr[cols].values.astype(float), tr.y.values)
                ambA = mu.pilih_ambang(va.y, mA.predict_proba(va[cols].values.astype(float))[:, 1], a.presisi) or 0.5
                ptA = mA.predict_proba(te[cols].values.astype(float))[:, 1]
                # B: ambang dari out-of-fold, model dilatih di train+validation
                oy, op = oof(dv, cols)
                ambB = mu.pilih_ambang(oy, op, a.presisi) or 0.5
                mB = rf(0).fit(dv[cols].values.astype(float), dv.y.values)
                ptB = mB.predict_proba(te[cols].values.astype(float))[:, 1]
                for cara, amb, pt in (("A validasi", ambA, ptA), ("B out-of-fold", ambB, ptB)):
                    mt, n_ep, n_det, leads = metrik_split(te, pt, amb)
                    rows.append(dict(seed=off, mesin=mid, cara=cara, pr_auc=mu.skor_tanpa_ambang(te.y, pt)["pr_auc"], baseline=base, precision=mt["precision"], recall=mt["recall"],
                                     n_ep=n_ep, n_det=n_det, lead=float(np.median(leads)) if leads else np.nan, n_pos=int(te.y.sum())))
            print("selesai")
            os.remove(db)
    # ---------- laporan bagian 1
    kriteria_ringkas = []
    if rows:
        df = pd.DataFrame(rows)
        lap += ["## Bagian 1: validasi terhadap kriteria keberhasilan", "",
                f"Kriteria (usulan; perlu disepakati dengan Pak Edwin): K1 median PR-AUC test >= {a.k1}; K2 melebihi model hanya-waktu >= {a.k2}; K3 episode terdeteksi >= {a.k3:.0%}; "
                f"K4 lead time median >= {a.k4} hari; K5 precision median >= {a.k5p} dan recall median >= {a.k5r}; K6 PR-AUC test terendah >= {a.k6}.", ""]
        print("\n" + "=" * 100 + "\nHASIL TIAP SEED\n" + "=" * 100)
        k0 = ["Seed", "Mesin", "Cara ambang", "Menurun test", "PR-AUC test", "Hanya-waktu", "Precision", "Recall", "Episode", "Lead (hari)"]
        b0 = [(r.seed, r.mesin, r.cara, r.n_pos, f(r.pr_auc), f(r.baseline), f(r.precision), f(r.recall), f"{r.n_det}/{r.n_ep}", f(r.lead, 1)) for r in df.sort_values(["mesin", "cara", "seed"]).itertuples()]
        print(tabel(k0, b0))
        lap += [md(k0, b0), ""]
        for cara in ("A validasi", "B out-of-fold"):
            x = df[df.cara == cara]
            gap = (x.precision - a.presisi).abs().mean()
            print(f"\nCara {cara}: selisih rata-rata precision test terhadap target {a.presisi:.0%} = {gap:.3f}; simpangan precision {x.precision.std(ddof=0):.3f}")
            lap.append(f"Cara {cara}: selisih rata-rata precision test terhadap target {a.presisi:.0%} = {gap:.3f}; simpangan precision {x.precision.std(ddof=0):.3f}.")
        gaps = {c: (df[df.cara == c].precision - a.presisi).abs().mean() for c in ("A validasi", "B out-of-fold")}
        cara_pilih = min(gaps, key=gaps.get)
        print(f"Cara ambang yang dipakai: {cara_pilih}")
        lap += ["", f"Cara ambang yang dipakai untuk model final: **{cara_pilih}** (selisih precision terhadap target paling kecil).", ""]
        print("\n" + "=" * 100 + f"\nPEMERIKSAAN KRITERIA (cara {cara_pilih})\n" + "=" * 100)
        kk = ["Mesin", "K1 PR-AUC", "K2 vs waktu", "K3 episode", "K4 lead", "K5 prec/recall", "K6 terendah", "Hasil"]
        bb = []
        for mid in sorted(df.mesin.unique()):
            x = df[(df.mesin == mid) & (df.cara == cara_pilih)]
            c1 = x.pr_auc.median(); c2 = (x.pr_auc - x.baseline).median(); c3 = x.n_det.sum() / max(1, x.n_ep.sum()); c4 = x.lead.median()
            c5p, c5r = x.precision.median(), x.recall.median(); c6 = x.pr_auc.min()
            oks = [c1 >= a.k1, c2 >= a.k2, c3 >= a.k3, (c4 == c4 and c4 >= a.k4), (c5p >= a.k5p and c5r >= a.k5r), c6 >= a.k6]
            tanda = lambda ok: "LOLOS" if ok else "GAGAL"
            bb.append((mid, f"{f(c1)} {tanda(oks[0])}", f"{f(c2)} {tanda(oks[1])}", f"{f(c3, 2)} {tanda(oks[2])}", f"{f(c4, 1)} {tanda(oks[3])}",
                       f"{f(c5p, 2)}/{f(c5r, 2)} {tanda(oks[4])}", f"{f(c6)} {tanda(oks[5])}", f"{sum(oks)} dari 6 lolos"))
            kriteria_ringkas.append((mid, oks))
        print(tabel(kk, bb))
        lap += ["### Pemeriksaan kriteria", "", md(kk, bb), ""]
    else:
        cara_pilih = "B out-of-fold"
    # ---------- bagian 2: model final
    print("\n" + "=" * 100 + "\nMODEL FINAL (dilatih pada semua data berlabel di dataset.db)\n" + "=" * 100)
    task, feat_all, time_all, gen = mu.muat_tugas(a.db)
    con = sqlite3.connect(a.db)
    con.execute("""CREATE TABLE IF NOT EXISTS model_final (machine_id TEXT PRIMARY KEY, version TEXT, created_at TEXT, model_name TEXT, params TEXT, n_windows INTEGER, n_positive INTEGER,
                   n_features INTEGER, ambang_tinggi REAL, ambang_sedang REAL, cara_ambang TEXT, presisi_tinggi REAL, presisi_sedang REAL, generator_version TEXT, generator_seed INTEGER, model_path TEXT)""")
    con.execute("DELETE FROM model_final")
    md_dir = os.path.join(HERE, "models"); os.makedirs(md_dir, exist_ok=True)
    kartu = ["# Kartu Model: prediksi fase menurun (CMM1 dan CONTOUR1)", "",
             f"Versi {VERSI}, dibuat {datetime.now(timezone.utc).strftime('%Y-%m-%d')}. Tugas: klasifikasi biner per jendela 4 jam, 'menurun' (menuju kerusakan) vs 'normal'. Satu model per mesin.",
             f"Model: random forest ({json.dumps(KONFIG)}), imputasi median. Data: simulasi dari generator (bukan data mesin sungguhan).", ""]
    fin = []
    for mid in sorted(task.machine_id.unique()):
        d = task[task.machine_id == mid].sort_values("ws")
        cols, _ = mu.kolom_mesin(d, feat_all, time_all)
        if len(set(d.y)) < 2:
            continue
        oy, op = oof(d, cols)
        pre_t, pre_s = a.presisi, a.presisi_sedang
        amb_t = mu.pilih_ambang(oy, op, pre_t); amb_s = mu.pilih_ambang(oy, op, pre_s)
        amb_t = 0.5 if amb_t is None else amb_t
        amb_s = min(amb_t, 0.3 if amb_s is None else amb_s)
        m = rf(0).fit(d[cols].values.astype(float), d.y.values)
        gv, gs = gen.get(mid, (None, None))
        path = os.path.join(md_dir, f"final_{mid}.joblib")
        info = dict(model=m, features=cols, machine_id=mid, model_name="random_forest", params=KONFIG, ambang_tinggi=float(amb_t), ambang_sedang=float(amb_s), presisi_tinggi=pre_t,
                    presisi_sedang=pre_s, cara_ambang="out-of-fold validasi silang waktu pada semua data berlabel", version=VERSI, generator_version=gv, generator_seed=gs,
                    trained_on="semua jendela berlabel (train+validation+test)", task="menurun_vs_normal", window_hours=4,
                    catatan="Data simulasi. Skor bukan probabilitas terkalibrasi. Tingkat risiko dari dua ambang: skor >= ambang_tinggi = tinggi, >= ambang_sedang = sedang, selain itu rendah.")
        joblib.dump(info, path)
        con.execute("INSERT INTO model_final VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (mid, VERSI, datetime.now(timezone.utc).isoformat(), "random_forest", json.dumps(KONFIG), len(d), int(d.y.sum()), len(cols), float(amb_t), float(amb_s),
                     info["cara_ambang"], pre_t, pre_s, gv, gs, os.path.relpath(path, HERE)))
        fin.append((mid, len(d), int(d.y.sum()), len(cols), f(amb_t), f(amb_s), os.path.relpath(path, HERE)))
        kartu += [f"## {mid}", "", f"- Dilatih pada {len(d)} jendela ({int(d.y.sum())} 'menurun'), {len(cols)} fitur. Generator {gv}, seed {gs}.",
                  f"- Ambang risiko tinggi {f(amb_t)} (precision target {pre_t:.0%}), risiko sedang {f(amb_s)} (precision target {pre_s:.0%}); keduanya dari prediksi out-of-fold.", ""]
    con.commit(); con.close()
    kf = ["Mesin", "Jendela", "Menurun", "Fitur", "Ambang tinggi", "Ambang sedang", "Berkas"]
    print(tabel(kf, fin))
    lap += ["## Bagian 2: model final", "", md(kf, fin), ""]
    kartu += ["## Batasan", "", "- Data simulasi: skor menunjukkan model menangkap pola yang ditanam generator, bukan akurasi di mesin sungguhan.",
              "- Precision di test berubah antar seed generator; ambang perlu dikalibrasi ulang pada data mesin sungguhan.",
              "- Skor bukan probabilitas terkalibrasi.",
              "- Fitur dihitung per jendela 4 jam pada jam operasi (07:00-23:00 WIB, Senin-Sabtu); jendela di luar itu tidak dinilai.", ""]
    open(os.path.join(HERE, "model_card.md"), "w", encoding="utf-8").write("\n".join(kartu))
    open(os.path.join(HERE, "laporan_validasi_final.md"), "w", encoding="utf-8").write("\n".join(lap))
    print(f"\nModel final di {md_dir}, tabel model_final di database, kartu model: model_card.md, laporan: laporan_validasi_final.md")


if __name__ == "__main__":
    main()
