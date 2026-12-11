# Laporan Baseline Model (baseline-1.0)

Dibuat 2026-11-11 01:27:00 UTC. Tugas: membedakan jendela 4 jam 'menurun' dari 'normal', satu model per mesin. Precision target untuk ambang: 80% (dipilih di validation).
Data adalah simulasi: angka di bawah menunjukkan model menangkap pola yang ditanam generator, bukan akurasi di mesin sungguhan.

## CMM1

Jendela: train 1364 (115 menurun), validation 394 (27), test 441 (49). Fitur: 61 (sinyal), 4 (waktu). Generator hist-3.4, seed 42.

| Model | PR-AUC val | PR-AUC test | ROC-AUC test | Precision | Recall | F1 | TP / FP / FN / TN | Episode terdeteksi | Lead time median (hari) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| time_only_baseline | 0.057 | 0.079 | 0.328 | n/a | 0.000 | 0.000 | 0 / 0 / 49 / 392 | 0 dari 2 | n/a |
| logistic_regression | 0.243 | 0.476 | 0.792 | 0.917 | 0.224 | 0.361 | 11 / 1 / 38 / 391 | 2 dari 2 | 1.2 |
| hist_gradient_boosting | 0.777 | 0.552 | 0.864 | 0.488 | 0.429 | 0.457 | 21 / 22 / 28 / 370 | 2 dari 2 | 5.7 |

Recall pada test untuk tiga precision target (ambang dipilih di validation; precision yang benar-benar tercapai di test dalam kurung):

| Model | Recall pada precision 70% | Recall pada precision 80% | Recall pada precision 90% |
| --- | --- | --- | --- |
| time_only_baseline | n/a | n/a | n/a |
| logistic_regression | 0.224 (0.917) | 0.224 (0.917) | 0.224 (0.917) |
| hist_gradient_boosting | 0.449 (0.361) | 0.429 (0.488) | 0.408 (0.625) |

Catatan ambang: time_only_baseline: tidak ada ambang dengan precision >= 80% di validation; dipakai 0.5

## CONTOUR1

Jendela: train 1429 (682 menurun), validation 466 (44), test 464 (198). Fitur: 71 (sinyal), 4 (waktu). Generator hist-3.4, seed 43.

| Model | PR-AUC val | PR-AUC test | ROC-AUC test | Precision | Recall | F1 | TP / FP / FN / TN | Episode terdeteksi | Lead time median (hari) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| time_only_baseline | 0.088 | 0.576 | 0.527 | 0.426 | 0.364 | 0.392 | 72 / 97 / 126 / 169 | 0 dari 3 | n/a |
| logistic_regression | 0.757 | 0.972 | 0.970 | 0.988 | 0.823 | 0.898 | 163 / 2 / 35 / 264 | 3 dari 3 | 8.1 |
| hist_gradient_boosting | 0.769 | 0.983 | 0.984 | 0.933 | 0.909 | 0.921 | 180 / 13 / 18 / 253 | 3 dari 3 | 11.4 |

Recall pada test untuk tiga precision target (ambang dipilih di validation; precision yang benar-benar tercapai di test dalam kurung):

| Model | Recall pada precision 70% | Recall pada precision 80% | Recall pada precision 90% |
| --- | --- | --- | --- |
| time_only_baseline | n/a | n/a | n/a |
| logistic_regression | 0.854 (0.983) | 0.823 (0.988) | 0.818 (1.000) |
| hist_gradient_boosting | 0.929 (0.902) | 0.909 (0.933) | 0.854 (0.988) |

Catatan ambang: time_only_baseline: tidak ada ambang dengan precision >= 80% di validation; dipakai 0.5
