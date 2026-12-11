# Laporan Analisis Kesalahan

Dihitung pada split test. Data adalah simulasi: temuan menjelaskan perilaku model pada pola yang ditanam generator.

## CMM1

Model: **hist_gradient_boosting** (dipilih dari PR-AUC validation tertinggi, 0.810). Ambang 0.425 (dipilih di validation).

Test 441 jendela: TP 19, FP 22, FN 30, TN 370. Precision 0.463, recall 0.388.

### Kejadian terlewat (FN) menurut jenis skenario dan kelompok penyebab

| Jenis skenario | Kelompok penyebab | Jendela menurun | Terlewat (FN) | Tingkat terlewat |
| --- | --- | --- | --- | --- |
| kegagalan_mekanis | 1 kotoran rel udara dan guideway | 38 | 26 | 0.684 |
| kegagalan_mekanis | 4 mekanik dan cover | 11 | 4 | 0.364 |

### Kegagalan mekanis: tingkat terlewat menurut jarak ke henti

| Hari sampai henti | Jendela menurun | Terlewat (FN) | Tingkat terlewat |
| --- | --- | --- | --- |
| 0-3 hari | 20 | 2 | 0.100 |
| 3-7 hari | 15 | 14 | 0.933 |
| 7-14 hari | 14 | 14 | 1.000 |

### Alarm palsu (FP) menurut jenis jendela normal

| Jenis jendela normal | Jendela | Alarm palsu (FP) | Tingkat alarm palsu |
| --- | --- | --- | --- |
| alarm_palsu | 122 | 19 | 0.156 |
| tanpa_skenario | 270 | 3 | 0.011 |

### Alarm palsu menurut hari sejak kalibrasi

| Hari sejak kalibrasi | Jendela normal | Alarm palsu (FP) | Tingkat alarm palsu |
| --- | --- | --- | --- |
| 0-14 hari | 33 | 0 | 0.000 |
| 14-45 hari | 62 | 10 | 0.161 |
| 45-75 hari | 104 | 4 | 0.038 |
| >75 hari | 193 | 8 | 0.041 |

Dari 22 alarm palsu, 6 jatuh dalam 7 hari setelah akhir sebuah skenario kegagalan atau drift (sisa pengaruh pasca-kejadian).

### Per episode kegagalan mekanis di test

| Skenario | Kelompok penyebab | Varian | Lead sebenarnya (hari) | Jendela menurun | Jendela terdeteksi | Deteksi pertama (hari sebelum henti) |
| --- | --- | --- | --- | --- | --- | --- |
| CMM1-0023 | mekanik dan cover | utama | 3.9 | 11 | 7 | 1.5 |
| CMM1-0024 | kotoran rel udara dan guideway | utama | 10.7 | 38 | 12 | 6.0 |

### 10 fitur paling berpengaruh (permutation importance di validation)

| Fitur | Turun PR-AUC jika diacak |
| --- | --- |
| vibration_rms__z_smooth | 0.576 |
| vibration_rms__rms | 0.120 |
| room_humidity_pct__z_smooth | 0.115 |
| stylus_travel_m__last | 0.060 |
| vibration_rms__mean | 0.049 |
| probe_qual_error_um__last | 0.023 |
| vibration_rms__max | 0.009 |
| probe_qual_error_um__z_last | 0.008 |
| room_humidity_pct__max | 0.006 |
| room_humidity_pct__mean | 0.004 |

### Sinyal dasar paling berpengaruh

| Sinyal dasar | Jumlah pengaruh fitur |
| --- | --- |
| vibration_rms | 0.754 |
| room_humidity_pct | 0.125 |
| stylus_travel_m | 0.060 |
| probe_qual_error_um | 0.031 |
| cycle_time_ratio | 0.004 |
| pos_jitter_um | 0.002 |

## CONTOUR1

Model: **lightgbm** (dipilih dari PR-AUC validation tertinggi, 0.840). Ambang 0.767 (dipilih di validation).

Test 464 jendela: TP 186, FP 14, FN 12, TN 252. Precision 0.930, recall 0.939.

### Kejadian terlewat (FN) menurut jenis skenario dan kelompok penyebab

| Jenis skenario | Kelompok penyebab | Jendela menurun | Terlewat (FN) | Tingkat terlewat |
| --- | --- | --- | --- | --- |
| drift_kalibrasi | 9 kalibrasi dan penuaan | 81 | 0 | 0.000 |
| kegagalan_mekanis | 5 probe dan stylus | 117 | 12 | 0.103 |

### Kegagalan mekanis: tingkat terlewat menurut jarak ke henti

| Hari sampai henti | Jendela menurun | Terlewat (FN) | Tingkat terlewat |
| --- | --- | --- | --- |
| 0-3 hari | 36 | 0 | 0.000 |
| 3-7 hari | 36 | 0 | 0.000 |
| 7-14 hari | 45 | 12 | 0.267 |

### Alarm palsu (FP) menurut jenis jendela normal

| Jenis jendela normal | Jendela | Alarm palsu (FP) | Tingkat alarm palsu |
| --- | --- | --- | --- |
| alarm_palsu | 60 | 14 | 0.233 |
| tanpa_skenario | 206 | 0 | 0.000 |

### Alarm palsu menurut hari sejak kalibrasi

| Hari sejak kalibrasi | Jendela normal | Alarm palsu (FP) | Tingkat alarm palsu |
| --- | --- | --- | --- |
| 0-14 hari | 46 | 0 | 0.000 |
| 14-45 hari | 162 | 11 | 0.068 |
| 45-75 hari | 58 | 3 | 0.052 |

Dari 14 alarm palsu, 2 jatuh dalam 7 hari setelah akhir sebuah skenario kegagalan atau drift (sisa pengaruh pasca-kejadian).

### Per episode kegagalan mekanis di test

| Skenario | Kelompok penyebab | Varian | Lead sebenarnya (hari) | Jendela menurun | Jendela terdeteksi | Deteksi pertama (hari sebelum henti) |
| --- | --- | --- | --- | --- | --- | --- |
| CONTOUR1-0028 | probe dan stylus | utama | 9.7 | 26 | 24 | 6.9 |
| CONTOUR1-0029 | probe dan stylus | utama | 13.9 | 47 | 44 | 12.9 |
| CONTOUR1-0031 | probe dan stylus | utama | 13.0 | 44 | 37 | 11.4 |

### 10 fitur paling berpengaruh (permutation importance di validation)

| Fitur | Turun PR-AUC jika diacak |
| --- | --- |
| hole_spacing_err_um__mean | 0.483 |
| characteristics_bad__rate_z_smooth | 0.149 |
| room_humidity_pct__z_smooth | 0.056 |
| radius_err_um__mean | 0.044 |
| room_temp_c__z_smooth | 0.026 |
| hole_spacing_err_um__max | 0.018 |
| characteristics_bad__rate | 0.009 |
| pos_jitter_z_um__p2p | 0.007 |
| radius_err_um__min | 0.006 |
| radius_err_um__z_smooth | 0.005 |

### Sinyal dasar paling berpengaruh

| Sinyal dasar | Jumlah pengaruh fitur |
| --- | --- |
| hole_spacing_err_um | 0.501 |
| characteristics_bad | 0.160 |
| room_humidity_pct | 0.059 |
| radius_err_um | 0.055 |
| room_temp_c | 0.031 |
| pos_jitter_z_um | 0.014 |
