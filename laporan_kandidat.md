# Laporan Model Kandidat (kandidat-1.0)

Dibuat 2026-11-11 05:39:53 UTC. Per mesin dan keluarga model: 12 konfigurasi acak dipilih berdasarkan PR-AUC di validation; konfigurasi terbaik diulang dengan 5 seed model.
Ambang dipilih di validation (precision target 80%); test hanya untuk pelaporan. Data adalah simulasi, bukan akurasi di mesin sungguhan.

## CMM1

Jendela: train 1364 (115 menurun), validation 394 (27), test 441 (49). Fitur sinyal: 61. Generator hist-3.4, seed 42.

| Model | PR-AUC val (rata-rata ± std seed) | PR-AUC test (rata-rata ± std seed) | Precision | Recall | F1 | Episode terdeteksi | Lead time median (hari) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| random_forest | 0.649 ± 0.030 | 0.553 ± 0.008 | 0.576 | 0.388 | 0.463 | 2 dari 2 | 3.7 |
| hist_gradient_boosting | 0.810 ± 0.000 | 0.469 ± 0.000 | 0.463 | 0.388 | 0.422 | 2 dari 2 | 3.7 |
| xgboost | 0.786 ± 0.016 | 0.481 ± 0.012 | 0.417 | 0.408 | 0.412 | 2 dari 2 | 5.7 |
| lightgbm | 0.766 ± 0.000 | 0.525 ± 0.000 | 0.393 | 0.490 | 0.436 | 2 dari 2 | 6.5 |

Pembanding: baseline hist_gradient_boosting (bangun_model_baseline.py) PR-AUC test = 0.552.

Konfigurasi terbaik di validation:

- random_forest: `{"n_estimators": 200, "max_depth": 6, "min_samples_leaf": 5, "max_features": 0.3, "class_weight": null}`
- hist_gradient_boosting: `{"learning_rate": 0.03, "max_iter": 200, "max_depth": 3, "min_samples_leaf": 20, "l2_regularization": 0.0, "class_weight": "balanced"}`
- xgboost: `{"n_estimators": 100, "max_depth": 3, "learning_rate": 0.1, "subsample": 0.7, "colsample_bytree": 1.0, "min_child_weight": 5, "reg_lambda": 1.0, "pos_bobot": true}`
- lightgbm: `{"n_estimators": 400, "num_leaves": 7, "learning_rate": 0.03, "min_child_samples": 20, "subsample": 0.7, "colsample_bytree": 1.0, "reg_lambda": 1.0, "class_weight": "balanced"}`

## CONTOUR1

Jendela: train 1429 (682 menurun), validation 466 (44), test 464 (198). Fitur sinyal: 71. Generator hist-3.4, seed 43.

| Model | PR-AUC val (rata-rata ± std seed) | PR-AUC test (rata-rata ± std seed) | Precision | Recall | F1 | Episode terdeteksi | Lead time median (hari) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| random_forest | 0.813 ± 0.007 | 0.988 ± 0.000 | 1.000 | 0.904 | 0.950 | 3 dari 3 | 11.2 |
| hist_gradient_boosting | 0.827 ± 0.000 | 0.984 ± 0.000 | 0.974 | 0.934 | 0.954 | 3 dari 3 | 11.2 |
| xgboost | 0.831 ± 0.010 | 0.986 ± 0.000 | 0.959 | 0.939 | 0.949 | 3 dari 3 | 11.4 |
| lightgbm | 0.840 ± 0.000 | 0.984 ± 0.000 | 0.930 | 0.939 | 0.935 | 3 dari 3 | 11.4 |

Pembanding: baseline hist_gradient_boosting (bangun_model_baseline.py) PR-AUC test = 0.983.

Konfigurasi terbaik di validation:

- random_forest: `{"n_estimators": 200, "max_depth": null, "min_samples_leaf": 1, "max_features": 0.3, "class_weight": null}`
- hist_gradient_boosting: `{"learning_rate": 0.03, "max_iter": 100, "max_depth": 5, "min_samples_leaf": 20, "l2_regularization": 0.0, "class_weight": "balanced"}`
- xgboost: `{"n_estimators": 100, "max_depth": 6, "learning_rate": 0.05, "subsample": 0.7, "colsample_bytree": 1.0, "min_child_weight": 1, "reg_lambda": 1.0, "pos_bobot": false}`
- lightgbm: `{"n_estimators": 100, "num_leaves": 31, "learning_rate": 0.05, "min_child_samples": 10, "subsample": 0.7, "colsample_bytree": 1.0, "reg_lambda": 1.0, "class_weight": "balanced"}`
