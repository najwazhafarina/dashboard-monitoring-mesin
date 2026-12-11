# Laporan Optimasi Model (optimasi-1.0)

Dibuat 2026-11-12 00:20:51 UTC. Pemilihan konfigurasi: validasi silang menurut waktu (4 blok ekspansif) pada train+validation, 8 konfigurasi acak per keluarga. Ambang dari prediksi out-of-fold (precision target 80%). Model akhir dilatih pada train+validation dan dinilai sekali di test. Data adalah simulasi.

## CMM1

Train+validation 1758 jendela (142 menurun), test 441 (49). Lipatan: 2, jendela menurun per blok validasi [22, 27]. Fitur dasar 61, fitur riwayat tambahan 28. Generator hist-3.4, seed 42.

| Perangkat fitur | Model | CV PR-AUC (rata-rata lipatan) | PR-AUC test (rata-rata ± std seed) | Precision | Recall | Episode terdeteksi | Lead time median (hari) | Terlewat 3-14 hari |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| dasar | random_forest | 0.592 | 0.441 ± 0.016 | 0.534 | 0.367 | 2.0/2 | 3.0 | 0.954 |
| dasar | hist_gradient_boosting | 0.702 | 0.499 ± 0.000 | 0.636 | 0.286 | 2.0/2 | 2.1 | 1.000 |
| dasar | xgboost | 0.707 | 0.431 ± 0.004 | 0.889 | 0.041 | 1.0/2 | 0.5 | 1.000 |
| dasar | lightgbm | 0.644 | 0.537 ± 0.000 | 1.000 | 0.184 | 2.0/2 | 2.1 | 1.000 |
| dasar+riwayat | random_forest | 0.770 | 0.384 ± 0.015 | n/a | 0.000 | 0.0/2 | n/a | 1.000 |
| dasar+riwayat | hist_gradient_boosting | 0.759 | 0.178 ± 0.000 | 0.000 | 0.000 | 0.0/2 | n/a | 1.000 |
| dasar+riwayat | xgboost | 0.732 | 0.169 ± 0.003 | 0.000 | 0.000 | 0.0/2 | n/a | 1.000 |
| dasar+riwayat | lightgbm | 0.794 | 0.185 ± 0.005 | 0.000 | 0.000 | 0.0/2 | n/a | 1.000 |

Pembanding, kandidat sebelumnya (PR-AUC test rata-rata seed): random_forest 0.553, lightgbm 0.525, xgboost 0.481, hist_gradient_boosting 0.469.

## CONTOUR1

Train+validation 1895 jendela (726 menurun), test 464 (198). Lipatan: 3, jendela menurun per blok validasi [232, 250, 46]. Fitur dasar 71, fitur riwayat tambahan 32. Generator hist-3.4, seed 43.

| Perangkat fitur | Model | CV PR-AUC (rata-rata lipatan) | PR-AUC test (rata-rata ± std seed) | Precision | Recall | Episode terdeteksi | Lead time median (hari) | Terlewat 3-14 hari |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| dasar | random_forest | 0.900 | 0.989 ± 0.000 | 0.884 | 0.970 | 3.0/3 | 11.4 | 0.074 |
| dasar | hist_gradient_boosting | 0.900 | 0.988 ± 0.000 | 0.850 | 0.970 | 3.0/3 | 11.4 | 0.074 |
| dasar | xgboost | 0.898 | 0.988 ± 0.000 | 0.844 | 0.975 | 3.0/3 | 11.4 | 0.062 |
| dasar | lightgbm | 0.906 | 0.987 ± 0.000 | 0.856 | 0.961 | 3.0/3 | 11.4 | 0.095 |
| dasar+riwayat | random_forest | 0.906 | 0.978 ± 0.002 | 0.850 | 0.971 | 3.0/3 | 11.4 | 0.070 |
| dasar+riwayat | hist_gradient_boosting | 0.881 | 0.981 ± 0.000 | 0.879 | 0.955 | 3.0/3 | 11.4 | 0.111 |
| dasar+riwayat | xgboost | 0.891 | 0.983 ± 0.001 | 0.853 | 0.965 | 3.0/3 | 11.4 | 0.086 |
| dasar+riwayat | lightgbm | 0.885 | 0.979 ± 0.000 | 0.870 | 0.949 | 3.0/3 | 11.4 | 0.123 |

Pembanding, kandidat sebelumnya (PR-AUC test rata-rata seed): random_forest 0.988, xgboost 0.986, hist_gradient_boosting 0.984, lightgbm 0.984.
