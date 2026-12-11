# Kartu Model: prediksi fase menurun (CMM1 dan CONTOUR1)

Versi final-1.0, dibuat 2026-11-18. Tugas: klasifikasi biner per jendela 4 jam, 'menurun' (menuju kerusakan) vs 'normal'. Satu model per mesin.
Model: random forest ({"n_estimators": 400, "min_samples_leaf": 3, "max_features": "sqrt", "class_weight": "balanced_subsample"}), imputasi median. Data: simulasi dari generator (bukan data mesin sungguhan).

## CMM1

- Dilatih pada 2199 jendela (191 'menurun'), 61 fitur. Generator hist-3.4, seed 42.
- Ambang risiko tinggi 0.500 (precision target 80%), risiko sedang 0.300 (precision target 50%); keduanya dari prediksi out-of-fold.

## CONTOUR1

- Dilatih pada 2359 jendela (924 'menurun'), 71 fitur. Generator hist-3.4, seed 43.
- Ambang risiko tinggi 0.319 (precision target 80%), risiko sedang 0.076 (precision target 50%); keduanya dari prediksi out-of-fold.

## Batasan

- Data simulasi: skor menunjukkan model menangkap pola yang ditanam generator, bukan akurasi di mesin sungguhan.
- Precision di test berubah antar seed generator; ambang perlu dikalibrasi ulang pada data mesin sungguhan.
- Skor bukan probabilitas terkalibrasi.
- Fitur dihitung per jendela 4 jam pada jam operasi (07:00-23:00 WIB, Senin-Sabtu); jendela di luar itu tidak dinilai.
