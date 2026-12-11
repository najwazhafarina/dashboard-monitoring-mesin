# Laporan Validasi dan Model Final

Dibuat 2026-11-18 00:01 UTC. Model: random_forest {"n_estimators": 400, "min_samples_leaf": 3, "max_features": "sqrt", "class_weight": "balanced_subsample"}. Data adalah simulasi.

## Bagian 1: validasi terhadap kriteria keberhasilan

Kriteria (usulan; perlu disepakati dengan Pak Edwin): K1 median PR-AUC test >= 0.7; K2 melebihi model hanya-waktu >= 0.1; K3 episode terdeteksi >= 80%; K4 lead time median >= 3.0 hari; K5 precision median >= 0.7 dan recall median >= 0.6; K6 PR-AUC test terendah >= 0.5.

| Seed | Mesin | Cara ambang | Menurun test | PR-AUC test | Hanya-waktu | Precision | Recall | Episode | Lead (hari) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | CMM1 | A validasi | 49 | 0.544 | 0.079 | 0.786 | 0.224 | 2/2 | 3.0 |
| 3 | CMM1 | A validasi | 76 | 0.920 | 0.189 | 0.954 | 0.816 | 4/4 | 4.4 |
| 7 | CMM1 | A validasi | 89 | 0.848 | 0.169 | 0.849 | 0.697 | 4/4 | 4.3 |
| 11 | CMM1 | A validasi | 23 | 0.872 | 0.035 | 0.392 | 0.870 | 1/1 | 6.1 |
| 0 | CMM1 | B out-of-fold | 49 | 0.565 | 0.079 | 0.818 | 0.184 | 2/2 | 2.1 |
| 3 | CMM1 | B out-of-fold | 76 | 0.920 | 0.189 | 0.984 | 0.816 | 4/4 | 4.4 |
| 7 | CMM1 | B out-of-fold | 89 | 0.835 | 0.169 | 0.908 | 0.663 | 4/4 | 4.3 |
| 11 | CMM1 | B out-of-fold | 23 | 0.843 | 0.035 | 0.556 | 0.870 | 1/1 | 6.1 |
| 0 | CONTOUR1 | A validasi | 198 | 0.988 | 0.576 | 0.994 | 0.904 | 3/3 | 9.9 |
| 3 | CONTOUR1 | A validasi | 135 | 0.954 | 0.715 | 0.460 | 0.978 | 2/2 | 6.9 |
| 7 | CONTOUR1 | A validasi | 24 | 0.939 | 0.064 | 0.387 | 1.000 | 1/1 | 7.0 |
| 11 | CONTOUR1 | A validasi | 152 | 0.993 | 0.872 | 0.915 | 0.987 | 3/3 | 6.1 |
| 0 | CONTOUR1 | B out-of-fold | 198 | 0.989 | 0.576 | 0.881 | 0.970 | 3/3 | 11.4 |
| 3 | CONTOUR1 | B out-of-fold | 135 | 0.941 | 0.715 | 0.458 | 0.970 | 2/2 | 6.9 |
| 7 | CONTOUR1 | B out-of-fold | 24 | 0.952 | 0.064 | 0.229 | 1.000 | 1/1 | 7.0 |
| 11 | CONTOUR1 | B out-of-fold | 152 | 0.993 | 0.872 | 0.807 | 0.993 | 3/3 | 6.1 |

Cara A validasi: selisih rata-rata precision test terhadap target 80% = 0.211; simpangan precision 0.244.
Cara B out-of-fold: selisih rata-rata precision test terhadap target 80% = 0.195; simpangan precision 0.246.

Cara ambang yang dipakai untuk model final: **B out-of-fold** (selisih precision terhadap target paling kecil).

### Pemeriksaan kriteria

| Mesin | K1 PR-AUC | K2 vs waktu | K3 episode | K4 lead | K5 prec/recall | K6 terendah | Hasil |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CMM1 | 0.839 LOLOS | 0.699 LOLOS | 1.00 LOLOS | 4.4 LOLOS | 0.86/0.74 LOLOS | 0.565 LOLOS | 6 dari 6 lolos |
| CONTOUR1 | 0.970 LOLOS | 0.319 LOLOS | 1.00 LOLOS | 6.9 LOLOS | 0.63/0.98 GAGAL | 0.941 LOLOS | 5 dari 6 lolos |

## Bagian 2: model final

| Mesin | Jendela | Menurun | Fitur | Ambang tinggi | Ambang sedang | Berkas |
| --- | --- | --- | --- | --- | --- | --- |
| CMM1 | 2199 | 191 | 61 | 0.500 | 0.300 | models\final_CMM1.joblib |
| CONTOUR1 | 2359 | 924 | 71 | 0.319 | 0.076 | models\final_CONTOUR1.joblib |
