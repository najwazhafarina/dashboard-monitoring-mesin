"""Uji sanity kebocoran (label diacak). Pemakaian: python uji_sanity.py [--db dataset.db] [--ulang 5]
Logika: kalau model sungguh belajar dari sinyal sensor, mengacak label di data latih harus menjatuhkan PR-AUC test ke tingkat acak
(= proporsi 'menurun' di test). Kalau PR-AUC tetap tinggi setelah label diacak, ada kebocoran (fitur membawa jawaban lewat jalur lain).
Dua pengacakan: (A) acak biasa per jendela; (B) acak per blok skenario (satu skenario = satu label), lebih ketat karena jendela bertetangga memang mirip.
Pembanding: model asli (label tidak diacak). Data adalah simulasi."""
import argparse, os, warnings
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline
import model_umum as mu

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
K = dict(n_estimators=200, min_samples_leaf=3, max_features="sqrt", class_weight="balanced_subsample")


def tabel(kepala, baris):
    lebar = [max(len(str(r[i])) for r in [kepala] + baris) for i in range(len(kepala))]
    g = "+-" + "-+-".join("-" * w for w in lebar) + "-+"
    return "\n".join([g, "| " + " | ".join(str(c).ljust(w) for c, w in zip(kepala, lebar)) + " |", g] +
                     ["| " + " | ".join(str(c).ljust(w) for c, w in zip(r, lebar)) + " |" for r in baris] + [g])


def skor(tr, te, cols, y_tr, seed):
    m = make_pipeline(SimpleImputer(strategy="median"), RandomForestClassifier(random_state=seed, n_jobs=-1, **K))
    m.fit(tr[cols].values.astype(float), y_tr)
    return average_precision_score(te.y, m.predict_proba(te[cols].values.astype(float))[:, 1])


def acak_blok(tr, rng):
    """Acak label per blok: satu blok = satu skenario (atau satu jendela bila tanpa skenario); label blok ditukar antar blok."""
    kunci = tr.scenario_id.fillna("").astype(str).where(tr.scenario_id.notna(), "j" + tr.index.astype(str))
    y_blok = tr.groupby(kunci).y.agg(lambda s: int(round(s.mean())))
    baru = dict(zip(y_blok.index, rng.permutation(y_blok.values)))
    return kunci.map(baru).values.astype(int)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(HERE, "dataset.db")); ap.add_argument("--ulang", type=int, default=20)
    a = ap.parse_args()
    task, feat_all, time_all, _ = mu.muat_tugas(a.db)
    baris = []
    for mid in sorted(task.machine_id.unique()):
        d = task[task.machine_id == mid]
        tr, te = d[d.split == "train"], d[d.split == "test"]
        cols, _t = mu.kolom_mesin(tr, feat_all, time_all)
        asli = skor(tr, te, cols, tr.y.values, 0)
        rng = np.random.default_rng(0)
        A = [skor(tr, te, cols, rng.permutation(tr.y.values), s) for s in range(a.ulang)]
        B = [skor(tr, te, cols, acak_blok(tr, rng), s) for s in range(a.ulang)]
        acak = te.y.mean()
        ok = max(np.mean(A), np.mean(B)) < acak + 0.05 and np.percentile(A + B, 90) < acak + 0.15
        baris.append((mid, f"{te.y.mean():.3f}", f"{asli:.3f}", f"{np.mean(A):.3f} (maks {max(A):.3f})", f"{np.mean(B):.3f} (maks {max(B):.3f})",
                      "LOLOS" if ok else "CURIGA: periksa kebocoran"))
    print(tabel(["Mesin", "Tingkat acak (proporsi menurun di test)", "PR-AUC test asli", f"Label diacak biasa ({a.ulang}x)", f"Label diacak per blok skenario ({a.ulang}x)", "Hasil"], baris))
    print("\nLolos = rata-rata PR-AUC setelah label diacak < tingkat acak + 0.05 dan persentil ke-90 < tingkat acak + 0.15 (satu-dua nilai maksimum yang tinggi bisa kebetulan, terutama pada pengacakan per blok yang jumlah blok efektifnya sedikit).")


if __name__ == "__main__":
    main()
