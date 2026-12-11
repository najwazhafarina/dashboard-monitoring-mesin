# Laporan Analisis Kestabilan

Seed-offset: 0, 3, 7, 11. Konfigurasi model tetap (tanpa penyetelan). Ambang dipilih di validation (precision target 80%). Data adalah simulasi.

## CMM1

| Model | PR-AUC val median | PR-AUC val simpangan | PR-AUC test median | test min | test maks | Episode terdeteksi (semua seed) | Terlewat 3-14 hari (median) | Recall (median) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| random_forest | 0.738 | 0.120 | 0.860 | 0.544 | 0.920 | 11/11 | 0.479 | 0.756 |
| lightgbm | 0.691 | 0.073 | 0.787 | 0.553 | 0.864 | 10/11 | 0.541 | 0.628 |
| xgboost | 0.636 | 0.078 | 0.805 | 0.514 | 0.865 | 10/11 | 0.544 | 0.627 |
| hist_gradient_boosting | 0.623 | 0.098 | 0.777 | 0.526 | 0.843 | 10/11 | 0.575 | 0.611 |

Aturan pemilihan: median PR-AUC validation tertinggi, selisih < 0.02 diputuskan oleh simpangan terkecil. Pemenang CMM1: **random_forest** (kandidat dalam selisih: random_forest).

Hasil per seed untuk random_forest:

| Seed | Menurun di test | PR-AUC val | PR-AUC test | Precision | Recall | Episode | Lead median (hari) | Terlewat 3-14 hari |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 49 | 0.610 | 0.544 | 0.786 | 0.224 | 2/2 | 3.0 | 0.966 |
| 3 | 76 | 0.907 | 0.920 | 0.954 | 0.816 | 4/4 | 4.4 | 0.412 |
| 7 | 89 | 0.658 | 0.848 | 0.849 | 0.697 | 4/4 | 4.3 | 0.545 |
| 11 | 23 | 0.817 | 0.872 | 0.392 | 0.870 | 1/1 | 6.1 | 0.200 |

## CONTOUR1

| Model | PR-AUC val median | PR-AUC val simpangan | PR-AUC test median | test min | test maks | Episode terdeteksi (semua seed) | Terlewat 3-14 hari (median) | Recall (median) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| random_forest | 0.968 | 0.075 | 0.971 | 0.939 | 0.993 | 9/9 | 0.066 | 0.982 |
| lightgbm | 0.964 | 0.086 | 0.983 | 0.959 | 0.991 | 9/9 | 0.109 | 0.966 |
| xgboost | 0.963 | 0.085 | 0.977 | 0.960 | 0.991 | 9/9 | 0.109 | 0.966 |
| hist_gradient_boosting | 0.962 | 0.105 | 0.983 | 0.958 | 0.990 | 9/9 | 0.109 | 0.966 |

Aturan pemilihan: median PR-AUC validation tertinggi, selisih < 0.02 diputuskan oleh simpangan terkecil. Pemenang CONTOUR1: **random_forest** (kandidat dalam selisih: random_forest, lightgbm, xgboost, hist_gradient_boosting).

Hasil per seed untuk random_forest:

| Seed | Menurun di test | PR-AUC val | PR-AUC test | Precision | Recall | Episode | Lead median (hari) | Terlewat 3-14 hari |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 198 | 0.802 | 0.988 | 0.994 | 0.904 | 3/3 | 9.9 | 0.235 |
| 3 | 135 | 0.972 | 0.954 | 0.460 | 0.978 | 2/2 | 6.9 | 0.097 |
| 7 | 24 | 0.963 | 0.939 | 0.387 | 1.000 | 1/1 | 7.0 | 0.000 |
| 11 | 152 | 0.985 | 0.993 | 0.915 | 0.987 | 3/3 | 6.1 | 0.034 |
