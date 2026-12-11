"""
Stability Analysis (kotak I, tahap 'Stability & Failure Case Analysis').   Pemakaian: python analisis_stabilitas.py [--seeds 0 3 7 11] [--simpan-db]
Untuk tiap seed-offset: membangun ulang seluruh data (jalankan_semua.py ke database sementara, seed generator berbeda), lalu melatih keluarga model
dengan KONFIGURASI TETAP (tanpa penyetelan, supaya perbedaan antar seed berasal dari data, bukan dari penyetelan) dan menilai di validation dan test.
Aturan pemilihan (ditetapkan sebelum melihat hasil): model dengan PR-AUC validation median terbaik antar seed; bila selisih < 0.02, yang simpangannya lebih kecil.
Menjawab: apakah kelemahan CMM1 (deteksi dini 3-14 hari) muncul di semua seed (rancangan sinyal) atau hanya di seed tertentu (kebetulan data).
Menyimpan: stabilitas_hasil.csv, laporan_stabilitas.md. Database sementara dihapus kecuali --simpan-db. Butuh waktu sekitar 1 menit per seed.
Data adalah simulasi: temuan menjelaskan perilaku model pada pola yang ditanam generator.
"""
import argparse
import os
import subprocess
import sys
import warnings

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline

import model_umum as mu

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
try:
    from xgboost import XGBClassifier
except Exception:
    XGBClassifier = None
try:
    from lightgbm import LGBMClassifier
except Exception:
    LGBMClassifier = None


def keluarga():
    k = {
        "random_forest": lambda s: make_pipeline(SimpleImputer(strategy="median"), RandomForestClassifier(n_estimators=400, min_samples_leaf=3, max_features="sqrt",
                                                                                                          class_weight="balanced_subsample", random_state=s, n_jobs=-1)),
        "hist_gradient_boosting": lambda s: HistGradientBoostingClassifier(max_iter=150, learning_rate=0.1, random_state=s),
    }
    if XGBClassifier:
        k["xgboost"] = lambda s: XGBClassifier(n_estimators=200, max_depth=4, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8, random_state=s, n_jobs=-1, verbosity=0)
    if LGBMClassifier:
        k["lightgbm"] = lambda s: LGBMClassifier(n_estimators=200, num_leaves=15, learning_rate=0.05, subsample=0.8, subsample_freq=1, colsample_bytree=0.8, random_state=s, n_jobs=-1, verbose=-1)
    return k


def f(x, nd=3):
    return "n/a" if x is None or x != x else f"{x:.{nd}f}"


def tabel(kepala, baris):
    lebar = [max(len(str(r[i])) for r in [kepala] + baris) for i in range(len(kepala))]
    g = "+-" + "-+-".join("-" * w for w in lebar) + "-+"
    return "\n".join([g, "| " + " | ".join(str(c).ljust(w) for c, w in zip(kepala, lebar)) + " |", g] +
                     ["| " + " | ".join(str(c).ljust(w) for c, w in zip(r, lebar)) + " |" for r in baris] + [g])


def md(kepala, baris):
    return "\n".join(["| " + " | ".join(kepala) + " |", "| " + " | ".join("---" for _ in kepala) + " |"] + ["| " + " | ".join(str(c) for c in r) + " |" for r in baris])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, nargs="+", default=[0, 3, 7, 11])
    ap.add_argument("--presisi", type=float, default=0.8)
    ap.add_argument("--simpan-db", action="store_true")
    ap.add_argument("--excel", default="catatan_perbaikan_template.xlsx")
    a = ap.parse_args()
    os.makedirs(os.path.join(HERE, "stabilitas"), exist_ok=True)
    fam = keluarga()
    hasil = []
    for off in a.seeds:
        db = os.path.join(HERE, "stabilitas", f"dataset_s{off}.db")
        if os.path.exists(db):
            os.remove(db)
        print(f"\n[seed-offset {off}] membangun data ... ", end="", flush=True)
        r = subprocess.run([sys.executable, "jalankan_semua.py", "--db", db, "--seed-offset", str(off), "--excel", a.excel], cwd=HERE, capture_output=True, text=True)
        if r.returncode != 0:
            print("GAGAL\n" + (r.stdout + r.stderr)[-1500:])
            continue
        print("selesai")
        task, feat_all, time_all, gen = mu.muat_tugas(db)
        for mid in sorted(task.machine_id.unique()):
            d = task[task.machine_id == mid].sort_values("ws")
            tr, va, te = (d[d.split == s] for s in ("train", "validation", "test"))
            cols, _ = mu.kolom_mesin(tr, feat_all, time_all)
            if min(len(set(x.y)) for x in (tr, va, te)) < 2:
                print(f"  {mid}: salah satu split hanya punya satu kelas, dilewati")
                continue
            for nama, mk in fam.items():
                m = mk(0).fit(tr[cols].values.astype(float), tr.y.values)
                pv, pt = (m.predict_proba(x[cols].values.astype(float))[:, 1] for x in (va, te))
                amb = mu.pilih_ambang(va.y, pv, a.presisi)
                amb = 0.5 if amb is None else amb
                mt = mu.metrik_ambang(te.y, pt, amb)
                lt = mu.lead_time(te, pt, amb)
                det = [x for x in lt if x[1]]
                tt = te.assign(pred=(pt >= amb).astype(int))
                dini = tt[(tt.label_scope == "kegagalan_mekanis") & (tt.y == 1) & (tt.target_value >= 3) & (tt.target_value < 14)]
                hasil.append(dict(seed=off, mesin=mid, model=nama, jendela_menurun_test=int(te.y.sum()), episode=len(lt), terdeteksi=len(det),
                                  val_pr=mu.skor_tanpa_ambang(va.y, pv)["pr_auc"], test_pr=mu.skor_tanpa_ambang(te.y, pt)["pr_auc"],
                                  precision=mt["precision"], recall=mt["recall"], lead_median=float(np.median([x[2] for x in det if x[2] is not None])) if any(x[2] is not None for x in det) else np.nan,
                                  terlewat_3_14=float((dini.pred == 0).mean()) if len(dini) else np.nan))
            print(f"  {mid}: {len(tr)}/{len(va)}/{len(te)} jendela train/val/test, menurun di test {int(te.y.sum())}")
        if not a.simpan_db:
            os.remove(db)
    if not hasil:
        sys.exit("Tidak ada hasil.")
    df = pd.DataFrame(hasil)
    df.to_csv(os.path.join(HERE, "stabilitas_hasil.csv"), index=False)
    lap = ["# Laporan Analisis Kestabilan", "", f"Seed-offset: {', '.join(map(str, a.seeds))}. Konfigurasi model tetap (tanpa penyetelan). Ambang dipilih di validation (precision target {a.presisi:.0%}). Data adalah simulasi.", ""]
    for mid in sorted(df.mesin.unique()):
        x = df[df.mesin == mid]
        print("\n" + "=" * 100 + f"\n{mid}\n" + "=" * 100)
        lap += [f"## {mid}", ""]
        baris, ringkas_ = [], []
        for nama, g in x.groupby("model"):
            ringkas_.append((nama, g.val_pr.median(), g.val_pr.std(ddof=0), g.test_pr.median(), g.test_pr.min(), g.test_pr.max(), g.terdeteksi.sum(), g.episode.sum(),
                             g.terlewat_3_14.median(), g.recall.median()))
        ringkas_.sort(key=lambda r: -r[1])
        k1 = ["Model", "PR-AUC val median", "PR-AUC val simpangan", "PR-AUC test median", "test min", "test maks", "Episode terdeteksi (semua seed)", "Terlewat 3-14 hari (median)", "Recall (median)"]
        b1 = [(r[0], f(r[1]), f(r[2]), f(r[3]), f(r[4]), f(r[5]), f"{r[6]}/{r[7]}", f(r[8]), f(r[9])) for r in ringkas_]
        print(tabel(k1, b1))
        lap += [md(k1, b1), ""]
        # pemenang menurut aturan
        top = ringkas_[0]
        kand = [r for r in ringkas_ if top[1] - r[1] < 0.02]
        menang = min(kand, key=lambda r: r[2])
        kal = f"Aturan pemilihan: median PR-AUC validation tertinggi, selisih < 0.02 diputuskan oleh simpangan terkecil. Pemenang {mid}: **{menang[0]}** (kandidat dalam selisih: {', '.join(r[0] for r in kand)})."
        print("\n" + kal.replace("**", ""))
        lap += [kal, ""]
        # per seed untuk pemenang
        p = x[x.model == menang[0]].sort_values("seed")
        k2 = ["Seed", "Menurun di test", "PR-AUC val", "PR-AUC test", "Precision", "Recall", "Episode", "Lead median (hari)", "Terlewat 3-14 hari"]
        b2 = [(int(r.seed), r.jendela_menurun_test, f(r.val_pr), f(r.test_pr), f(r.precision), f(r.recall), f"{r.terdeteksi}/{r.episode}", f(r.lead_median, 1), f(r.terlewat_3_14)) for r in p.itertuples()]
        print(f"\nHasil per seed untuk {menang[0]}:\n" + tabel(k2, b2))
        lap += [f"Hasil per seed untuk {menang[0]}:", "", md(k2, b2), ""]
    cm = df[df.mesin == df.mesin.unique()[0]]
    print(f"\nHasil mentah: {os.path.join(HERE, 'stabilitas_hasil.csv')}")
    open(os.path.join(HERE, "laporan_stabilitas.md"), "w", encoding="utf-8").write("\n".join(lap))
    print(f"Laporan: {os.path.join(HERE, 'laporan_stabilitas.md')}")


if __name__ == "__main__":
    main()
