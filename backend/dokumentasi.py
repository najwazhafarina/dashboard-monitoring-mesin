"""Halaman /docs berbahasa Indonesia: judul, ringkasan, deskripsi, parameter, pesan galat validasi, dan label bawaan Swagger UI (lewat skrip kecil)."""
import json

from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse

RINGKASAN = {
    ("GET", "/api/technicians"): ("Daftar teknisi aktif", "Butuh izin maintenance.tugaskan. Dipakai untuk memilih teknisi saat menugaskan pekerjaan."),
    ("GET", "/api/system/info"): ("Informasi sistem", "Versi aplikasi, model yang dipakai (termasuk penanda simulasi), label Simulasi, dan jumlah data. Butuh izin overview.lihat."),
    ("GET", "/api/admin/users"): ("Daftar pengguna", "Semua akun beserta peran dan statusnya. Butuh izin admin.lihat."),
    ("POST", "/api/admin/users"): ("Tambah pengguna", "Membuat akun baru. Kata sandi minimal 8 karakter, username unik, peran harus sudah ada. Butuh izin admin.kelola."),
    ("PATCH", "/api/admin/users/{user_id}"): ("Ubah pengguna", "Ubah nama, peran, atau status (aktif/nonaktif). Tidak bisa menonaktifkan akun sendiri, dan tidak bisa menurunkan atau menonaktifkan administrator aktif yang terakhir."),
    ("POST", "/api/admin/users/{user_id}/reset-password"): ("Atur ulang kata sandi", "Mengganti kata sandi pengguna (minimal 8 karakter). Kata sandi tidak pernah dicatat di log audit."),
    ("GET", "/api/admin/roles"): ("Daftar peran dan izin", "Tiap peran beserta izin modul.aksi-nya, jumlah penggunanya, dan daftar izin yang valid. Pembagian peran ini masih usulan yang perlu dikonfirmasi AHM."),
    ("PUT", "/api/admin/roles/{role}/permissions"): ("Ubah izin peran", "Mengganti seluruh izin satu peran. Izin harus ada di daftar valid. Peran admin wajib tetap punya admin.lihat dan admin.kelola. Berlaku langsung pada permintaan berikutnya."),
    ("GET", "/api/admin/audit-log"): ("Log audit", "Siapa melakukan apa dan kapan. Bisa disaring menurut username, aksi, modul, dan rentang waktu, dengan limit dan offset."),
    ("POST", "/api/maintenance"): ("Ajukan pemeliharaan", "Membuat permintaan pemeliharaan, boleh dikaitkan ke peringatan, dengan prioritas, tenggat, dan instruksi. Dari supervisor atau admin langsung disetujui (terbit nomor work order); dari peran lain menunggu tinjauan supervisor."),
    ("GET", "/api/maintenance"): ("Daftar pemeliharaan", "Bisa disaring menurut status, mesin, prioritas, dan tinjauan. Pengguna yang hanya boleh mengerjakan (tanpa izin menugaskan) hanya melihat tugasnya sendiri dan yang belum ditugaskan."),
    ("GET", "/api/maintenance/{maintenance_id}"): ("Detail pemeliharaan", "Data pekerjaan beserta inspeksi dan suku cadang yang terpakai."),
    ("POST", "/api/maintenance/{maintenance_id}/assign"): ("Tugaskan teknisi", "Butuh izin maintenance.tugaskan. Pilih teknisi (lihat GET /api/technicians) dan jadwal. Status menjadi dijadwalkan."),
    ("POST", "/api/maintenance/{maintenance_id}/start"): ("Mulai pekerjaan", "Dari dijadwalkan menjadi dikerjakan. Hanya teknisi yang ditugaskan, atau pengguna yang punya izin maintenance.tugaskan."),
    ("POST", "/api/maintenance/{maintenance_id}/complete"): ("Selesaikan pekerjaan", "Dari dikerjakan menjadi selesai. Wajib sudah ada minimal satu inspeksi."),
    ("POST", "/api/maintenance/{maintenance_id}/cancel"): ("Batalkan pemeliharaan", "Butuh izin maintenance.setujui, selama pekerjaan belum selesai."),
    ("POST", "/api/maintenance/{maintenance_id}/inspections"): ("Catat inspeksi", "Hasil: normal, perlu_tindak_lanjut, atau rusak. Hanya saat pekerjaan berstatus dikerjakan."),
    ("GET", "/api/spare-parts"): ("Daftar suku cadang", "Stok tiap suku cadang. stok_rendah=true menyaring yang stoknya sudah di batas minimum atau kurang."),
    ("POST", "/api/spare-parts"): ("Tambah suku cadang", "Butuh izin parts.tambah. Stok awal otomatis dicatat sebagai transaksi masuk."),
    ("POST", "/api/spare-parts/{part_id}/transactions"): ("Catat transaksi stok", "masuk = menambah stok (izin parts.ubah). keluar = dipakai pada pekerjaan berstatus dikerjakan (wajib maintenance_id); ditolak kalau stok tidak cukup."),
    ("GET", "/api/spare-parts/{part_id}/transactions"): ("Riwayat transaksi stok", "Transaksi terbaru lebih dulu."),
    ("POST", "/api/auth/login"): ("Masuk (login)", "Masuk dengan nama pengguna dan kata sandi. Hasilnya token yang dipakai di tombol Otorisasi."),
    ("GET", "/api/auth/me"): ("Lihat akun yang sedang masuk", "Menampilkan nama pengguna, peran, dan daftar izin (modul.aksi) akun pada token yang dipakai."),
    ("GET", "/api/machines"): ("Daftar mesin", "Semua mesin beserta ID-nya, ringkasan kondisi (prediksi terakhir, peringatan terbuka, kesegaran data). ID ini dipakai di endpoint lain."),
    ("GET", "/api/machines/{machine_id}"): ("Detail mesin", "Pusat informasi satu mesin: identitas, lokasi, spesifikasi, konfigurasi, prediksi terakhir, peringatan terbuka, pemeliharaan berjalan, dan kesegaran data."),
    ("POST", "/api/machines"): ("Tambah mesin", "Butuh izin machine.tambah. Kode mesin harus unik."),
    ("PATCH", "/api/machines/{machine_id}"): ("Ubah data mesin", "Butuh izin machine.ubah. Isi hanya field yang ingin diubah. Status siklus hidup: commissioning, aktif, perawatan, nonaktif, decommissioned (daftar ini rancangan, perlu persetujuan AHM). Spesifikasi dan konfigurasi ambang pemantauan juga diubah di sini. Setiap perubahan masuk riwayat mesin."),
    ("POST", "/api/machines/{machine_id}/predict"): ("Jalankan prediksi kerusakan",
        "Menghitung skor risiko, tingkat risiko (RENDAH/SEDANG/TINGGI), indeks kesehatan 0-100, kontribusi fitur, dan rekomendasi, lalu menyimpannya. "
        "Hasilnya memuat label Simulasi karena modelnya dilatih dengan data sintetis. Risiko SEDANG atau TINGGI otomatis membuat peringatan. sumber = dataset memakai fitur dari dataset.db; sumber = live memakai sinyal live "
        "(perlu impor stream dan sinyal sensor lebih dulu; butuh beberapa detik). window_start kosong = jendela terbaru."),
    ("GET", "/api/machines/{machine_id}/predictions"): ("Riwayat prediksi mesin", "Prediksi terbaru lebih dulu."),
    ("GET", "/api/predictions/{prediction_id}"): ("Detail satu prediksi", "Skor, fitur teratas beserta kontribusinya, dan rekomendasi tindakan."),
    ("GET", "/api/alerts"): ("Daftar peringatan", "Bisa disaring menurut status, tingkat keparahan, kategori, mesin, atau yang ditugaskan ke saya. Terbaru di atas."),
    ("GET", "/api/alerts/categories"): ("Kategori alert", "Kategori dan tingkat keparahan yang dikenal sistem. Masih rancangan, perlu disepakati dengan AHM."),
    ("GET", "/api/alerts/assignees"): ("Calon penerima tugas alert", "Pengguna aktif yang boleh diberi tugas alert. Butuh izin alert.tugaskan."),
    ("GET", "/api/alerts/history"): ("Riwayat peristiwa alert", "Semua peristiwa alert: dibuat, diakui, ditugaskan, diselesaikan. Bisa disaring menurut mesin, jenis, dan waktu."),
    ("GET", "/api/alerts/{alert_id}"): ("Detail peringatan", "Pemicu, nilai terkait, prediksi, rekomendasi tindak lanjut, penugasan, dan riwayat satu alert."),
    ("POST", "/api/alerts/{alert_id}/assign"): ("Tugaskan peringatan", "Butuh izin alert.tugaskan. Penerima harus pengguna aktif yang bisa mengerjakan alert (lihat GET /api/alerts/assignees). Penerima mendapat notifikasi."),
    ("POST", "/api/alerts/evaluate"): ("Jalankan aturan alert", "Memeriksa data terbaru dan membuat alert bila aturan terpicu (data terlambat, mesin berhenti, error fatal, kualitas, jadwal terlambat). Aturan masih usulan. Aman diulang. Butuh izin monitoring.kerjakan."),
    ("GET", "/api/notifications"): ("Notifikasi saya", "Notifikasi di dalam dashboard milik pengguna yang login. Parameter belum_dibaca=true untuk yang belum dibaca."),
    ("POST", "/api/notifications/read-all"): ("Tandai semua notifikasi dibaca", "Hanya notifikasi milik pengguna yang login."),
    ("POST", "/api/notifications/{notif_id}/read"): ("Tandai satu notifikasi dibaca", "Hanya notifikasi milik sendiri."),
    ("GET", "/api/machines/{machine_id}/risk-trend"): ("Tren risiko mesin", "Perubahan skor dan kelas risiko dari waktu ke waktu. Butuh minimal 2 prediksi. Hasil berlabel Simulasi. Estimasi waktu menuju kegagalan belum tersedia."),
    ("GET", "/api/comparison"): ("Bandingkan mesin", "Isi ids dengan 2 sampai 6 ID mesin dipisah koma. Membandingkan prediksi, kualitas, ketersediaan, alert, dan pemeliharaan."),
    ("GET", "/api/models/monitoring"): ("Pantauan model dan pelatihan ulang", "Per mesin: sehat/perlu dilatih ulang/sedang dilatih, lima pemicu, model aktif (versi, umur, metrik), pelatihan terakhir. Untuk dashboard."),
    ("POST", "/api/models/monitoring/check"): ("Periksa model sekarang", "Menjalankan pemeriksaan saat itu juga. Bila ada pemicu dan retrain otomatis menyala, pelatihan dimulai."),
    ("POST", "/api/models/{kode}/retrain"): ("Latih ulang satu mesin", "Memulai pelatihan ulang di belakang layar. Hasilnya kandidat yang diuji dulu."),
    ("GET", "/api/models/retrain-jobs"): ("Riwayat pelatihan ulang", "Daftar pekerjaan latih ulang beserta pemicu, status, dan hasil."),
    ("GET", "/api/models/registry"): ("Daftar versi model", "Semua versi model (aktif, kandidat, arsip, ditolak) beserta metrik dan alasan."),
    ("POST", "/api/models/registry/{registry_id}/activate"): ("Aktifkan versi model", "Menjadikan kandidat atau arsip sebagai model aktif; versi aktif lama diarsipkan (bisa dikembalikan)."),
    ("GET", "/api/models"): ("Informasi model prediksi", "Nama, versi, tanggal pelatihan, fitur, ambang, dan pemeriksaan kriteria tiap model final. Kriteria adalah usulan."),
    ("POST", "/api/alerts/{alert_id}/acknowledge"): ("Akui peringatan", "Mengubah status peringatan dari baru menjadi diakui dan mencatat siapa yang mengakui."),
    ("POST", "/api/alerts/{alert_id}/resolve"): ("Selesaikan peringatan", "Menutup peringatan. Catatan penyelesaian wajib diisi."),
    ("POST", "/api/machines/{machine_id}/signals"): ("Kirim sinyal sensor", "Butuh izin monitoring.tambah. Menerima sinyal sensor tambahan dari gateway sensor (getaran, jitter, suhu, dst.). Aman dikirim ulang."),
    ("POST", "/api/machines/{machine_id}/import-stream"): ("Impor data stream MTConnect", "Menyalin pengamatan baru dari live_stream.db ke backend. Melanjutkan dari titik terakhir, jadi tidak menggandakan data."),
    ("GET", "/api/machines/{machine_id}/signals/latest"): ("Nilai terbaru tiap sinyal", "Nilai terakhir setiap sinyal yang sudah masuk untuk mesin ini."),
    ("GET", "/api/machines/{machine_id}/history"): ("Riwayat perubahan mesin", "Siapa mengubah apa dan kapan (data, lokasi, status, konfigurasi). Butuh izin machine.lihat."),
    ("GET", "/api/machines/{machine_id}/data-source"): ("Sumber data mesin", "Status aliran MTConnect, jumlah sinyal per asal data, dan kesegaran data."),
    ("GET", "/api/machines/{machine_id}/monitoring"): ("Pemantauan mesin", "Status mesin, mode operasi, posisi, temperatur, sensor tambahan, dan kesegaran data. Yang tidak tersedia ditandai tersedia=false. Butuh izin monitoring.lihat."),
    ("GET", "/api/machines/{machine_id}/monitoring/timeline"): ("Garis waktu event mesin", "Perubahan status mesin dan pesan error, terbaru di atas."),
    ("GET", "/api/machines/{machine_id}/monitoring/history"): ("Riwayat nilai satu sinyal", "Isi parameter sinyal, mis. execution atau vibration_rms. Bisa disaring dengan dari dan sampai."),
    ("GET", "/api/machines/{machine_id}/quality"): ("Ringkasan kualitas pengukuran", "Total karakteristik, dalam dan luar toleransi, quality rate. Total kosong atau nol menghasilkan N/A. Butuh izin quality.lihat."),
    ("GET", "/api/machines/{machine_id}/quality/history"): ("Riwayat hasil ukur", "Terbaru di atas."),
    ("GET", "/api/machines/{machine_id}/quality/trend"): ("Tren kualitas", "Hanya dibuat bila ada cukup titik data berbeda; kalau tidak, tersedia=false."),
    ("GET", "/api/overview"): ("Ringkasan seluruh mesin", "Kondisi mesin, ketersediaan, prediksi, alert aktif, pemeliharaan, jadwal terdekat, aktivitas terbaru, dan blok kpi (6 kartu: Total Mesin, Normal, Perhatian, Kritis, Availability, Quality Rate dengan perubahan dan tren harian). jumlah_lewat_tenggat = jumlah eksak pekerjaan terlambat (daftar pemeliharaan_lewat_tenggat hanya 10 teratas); per_risiko menghitung semua riwayat prediksi, sedangkan perlu_diperiksa = prediksi terbaru per mesin. Parameter: machine_id, hari (1-90, bawaan 7). Butuh izin overview.lihat."),
    ("GET", "/api/maintenance/dashboard"): ("Dashboard pemeliharaan", "Jumlah per status, menunggu tinjauan, terbuka per prioritas, jadwal 7 hari ke depan, dan pekerjaan terlambat. Teknisi hanya melihat tugasnya dan yang belum ditugaskan."),
    ("GET", "/api/maintenance/calendar"): ("Kalender pemeliharaan", "Pekerjaan terjadwal per tanggal (UTC). Isi dari dan sampai (mis. 2026-11-01); kosong = 30 hari ke depan. Maksimal 366 hari."),
    ("GET", "/api/maintenance/performance"): ("Kinerja pemeliharaan", "Completion rate, overdue rate, MTTR, MTBF. Definisinya ditulis di hasil dan masih usulan. Downtime dan biaya belum tersedia. Butuh izin report.lihat."),
    ("POST", "/api/maintenance/{maintenance_id}/review"): ("Tinjau permintaan pemeliharaan", "Supervisor memilih setujui (terbit nomor work order), revisi, atau tolak (pekerjaan batal). Revisi dan tolak wajib berisi catatan. Butuh izin maintenance.setujui."),
    ("PATCH", "/api/maintenance/{maintenance_id}"): ("Ubah permintaan atau work order", "Ubah deskripsi, prioritas, tenggat, instruksi, atau jadwal selama belum dikerjakan. Pengaju boleh memperbaiki permintaan yang diminta revisi, dan itu otomatis mengajukannya ulang."),
    ("POST", "/api/maintenance/{maintenance_id}/activities"): ("Catat aktivitas pekerjaan", "Teknisi yang ditugaskan mencatat apa yang dikerjakan saat pekerjaan berstatus dikerjakan."),
    ("POST", "/api/maintenance/{maintenance_id}/part-requests"): ("Minta suku cadang untuk pekerjaan", "Oleh teknisi yang ditugaskan, perencana, atau supervisor. Pengelola stok mendapat notifikasi."),
    ("GET", "/api/machines/{machine_id}/maintenance-history"): ("Riwayat pemeliharaan mesin", "Pekerjaan selesai pada mesin ini: tindakan, pelaksana, inspeksi, dan suku cadang yang dipakai."),
    ("GET", "/api/machines/{machine_id}/maintenance-recommendation"): ("Rekomendasi pemeliharaan", "Saran dari prediksi terakhir, alert terbuka, dan pekerjaan berjalan. Hanya saran, perlu validasi teknisi. Berlabel Simulasi."),
    ("GET", "/api/spare-parts/{part_id}"): ("Detail suku cadang", "Spesifikasi, lokasi simpan, kompatibilitas mesin, stok, permintaan terbuka, dan transaksi terakhir."),
    ("PATCH", "/api/spare-parts/{part_id}"): ("Ubah data suku cadang", "Nama, satuan, stok minimum, spesifikasi, lokasi simpan, kompatibilitas. Stok tidak diubah di sini. Butuh izin parts.ubah."),
    ("GET", "/api/part-requests"): ("Daftar permintaan suku cadang", "Bisa disaring menurut status (diminta, disetujui, ditolak, dipenuhi) dan pekerjaan."),
    ("POST", "/api/part-requests/{request_id}/decision"): ("Putuskan permintaan suku cadang", "Setujui atau tolak. Penolakan wajib berisi catatan. Butuh izin parts.ubah."),
    ("POST", "/api/part-requests/{request_id}/fulfill"): ("Serahkan suku cadang", "Untuk permintaan yang disetujui: stok berkurang dan tercatat sebagai pemakaian pada pekerjaan itu. Stok yang turun melewati batas minimum memicu notifikasi."),
    ("GET", "/api/parts-usage"): ("Riwayat pemakaian suku cadang", "Per work order dan per mesin. Bisa disaring menurut suku cadang, mesin, dan waktu."),
    ("GET", "/api/inventory/summary"): ("Ringkasan persediaan", "Jumlah jenis, stok rendah, pemakaian 90 hari, dan kebutuhan pengadaan."),
    ("GET", "/api/machines/{machine_id}/stream-status"): ("Status impor stream", "Titik terakhir impor (checkpoint), jumlah sinyal, dan rentang waktunya."),
    ("POST", "/api/downtime"): ("Catat downtime", "Tanpa ended_at berarti masih berjalan; satu mesin hanya boleh punya satu downtime berjalan. Kategori: kerusakan, perawatan_terjadwal, menunggu_suku_cadang, kalibrasi, lain. Butuh izin maintenance.tambah."),
    ("GET", "/api/downtime"): ("Daftar downtime", "Bisa disaring menurut mesin, status, kategori, dan rentang waktu. Durasi dihitung otomatis."),
    ("GET", "/api/downtime/summary"): ("Ringkasan downtime", "Jumlah dan total jam per mesin dan per kategori."),
    ("POST", "/api/downtime/{downtime_id}/close"): ("Tutup downtime", "Mengisi waktu selesai (kosong = sekarang)."),
    ("PATCH", "/api/downtime/{downtime_id}"): ("Ubah downtime", "Ubah kategori, alasan, dampak, atau kaitan ke pemeliharaan. Butuh izin maintenance.ubah."),
    ("POST", "/api/maintenance/{maintenance_id}/costs"): ("Catat biaya", "Biaya dalam rupiah: tenaga_kerja, suku_cadang, atau lain. Butuh izin maintenance.ubah."),
    ("GET", "/api/maintenance/{maintenance_id}/costs"): ("Lihat biaya", "Rincian dan total biaya satu pekerjaan. Butuh izin report.lihat."),
    ("GET", "/api/knowledge"): ("Cari artikel pengetahuan", "Mencari di judul, gejala, penyebab, dan solusi. Pengguna biasa hanya melihat artikel terbit dan drafnya sendiri."),
    ("GET", "/api/knowledge/{article_id}"): ("Baca artikel", "Detail satu artikel."),
    ("POST", "/api/knowledge"): ("Tulis artikel", "Dibuat sebagai draf. Butuh izin maintenance.tambah."),
    ("PATCH", "/api/knowledge/{article_id}"): ("Ubah artikel", "Penulis (selama draf) atau pemegang izin maintenance.ubah. Mengubah artikel terbit mengembalikannya ke draf."),
    ("POST", "/api/knowledge/{article_id}/publish"): ("Terbitkan artikel", "Butuh izin maintenance.setujui. Artikel wajib punya solusi."),
    ("POST", "/api/knowledge/{article_id}/archive"): ("Arsipkan artikel", "Butuh izin maintenance.setujui."),
    ("GET", "/api/shifts"): ("Daftar shift", "Definisi shift aktif. Struktur shift resmi perlu dikonfirmasi AHM."),
    ("POST", "/api/shifts"): ("Buat shift", "Nama, jam mulai, dan jam selesai (HH:MM). Butuh izin maintenance.tugaskan."),
    ("POST", "/api/shifts/assignments"): ("Tempatkan teknisi pada shift", "Satu teknisi satu shift per tanggal; menempatkan lagi mengganti shift sebelumnya."),
    ("DELETE", "/api/shifts/assignments/{assignment_id}"): ("Hapus penempatan shift", "Butuh izin maintenance.tugaskan."),
    ("GET", "/api/shifts/schedule"): ("Jadwal shift", "Penempatan per tanggal, maksimal rentang 62 hari."),
    ("GET", "/api/technicians/availability"): ("Ketersediaan teknisi", "Shift dan jumlah pekerjaan terjadwal tiap teknisi pada satu tanggal."),
    ("GET", "/api/reports"): ("Jenis laporan", "Daftar jenis laporan dan format."),
    ("GET", "/api/reports/{jenis}"): ("Buat laporan", "json butuh report.lihat; csv, xlsx, pdf butuh report.ekspor dan dicatat di audit log. Kolom bisa dipilih."),
    ("GET", "/api/system/health"): ("Kesehatan sistem", "Status basis data, berkas model, dan jumlah baris tabel. Butuh izin admin.lihat."),
    ("GET", "/api/system/ingestion"): ("Pemantauan penerimaan data", "Sinyal terakhir, kesegaran, dan checkpoint stream per mesin."),
    ("GET", "/api/system/data-quality"): ("Kualitas data", "Sebaran status kualitas dan persentase data valid per mesin."),
    ("POST", "/api/system/backups"): ("Buat cadangan", "Menyalin basis data aplikasi ke folder backups/. Butuh izin admin.kelola. Pemulihan manual."),
    ("GET", "/api/system/backups"): ("Daftar cadangan", "Berkas cadangan yang ada."),
    ("GET", "/api/admin/settings"): ("Daftar pengaturan sistem", "Pengaturan operasional (batas alert prediktif, ambang arah tren, estimasi, downtime otomatis, email dan webhook). Ambang risiko model tidak termasuk. Butuh izin admin.lihat."),
    ("PATCH", "/api/admin/settings"): ("Ubah pengaturan sistem", "Boleh beberapa sekaligus; bila satu tidak valid, tidak ada yang berubah. Butuh izin admin.kelola. Perubahan dicatat di log audit."),
    ("GET", "/api/admin/outbox"): ("Antrean notifikasi email dan webhook", "Jumlah per status dan daftar item beserta kesalahannya. Butuh izin admin.lihat."),
    ("POST", "/api/admin/outbox/process"): ("Kirim antrean notifikasi sekarang", "Mengirim maksimal 50 item yang menunggu. Gagal dicoba ulang sampai 3 kali. Alternatif: jalankan kirim_notifikasi_tertunda.py."),
    ("POST", "/api/admin/outbox/{outbox_id}/retry"): ("Ulangi pengiriman yang gagal", "Hanya untuk item berstatus gagal."),
    ("POST", "/api/admin/notifications/test"): ("Kirim pesan uji notifikasi", "Memasukkan pesan uji ke antrean untuk kanal yang aktif."),
    ("POST", "/api/system/backups/{nama}/restore"): ("Pulihkan dari cadangan", "Wajib konfirmasi PULIHKAN. Cadangan diperiksa dulu, kondisi saat ini otomatis dicadangkan (backend-prapulih-...) supaya bisa dibatalkan. Butuh izin admin.kelola."),
    ("POST", "/api/machines/{machine_id}/live-signals"): ("Kirim data live dari gateway sensor", "Butuh izin monitoring.tambah. Penerima telemetri live (sampai satu titik per detik): {points: [{t, values: {sinyal: nilai}}]}, t = epoch milidetik atau teks ISO. Disimpan di live_stream.db dengan retensi, idempoten per mesin dan waktu. Backend tidak membedakan simulator dan gateway sungguhan."),
    ("GET", "/api/machines/{machine_id}/live"): ("Skor kesehatan live", "Skor kondisi (bukan keluaran model prediksi), deret skor (halus: titik, dan mentah sebelum dihaluskan: titik_mentah) dan sinyal, tren 24 jam, kesegaran data (segar, terlambat, tidak_tersedia), dan peristiwa terbaru. Untuk polling tiap 1 sampai 2 detik, kirim sejak = waktu titik terakhir."),
    ("POST", "/api/maintenance/{maintenance_id}/hold"): ("Tahan pekerjaan", "Menandai pekerjaan ditahan (mis. menunggu suku cadang); status pekerjaan tidak berubah, tetapi tidak bisa dimulai atau diselesaikan sampai dilanjutkan. Bila part_request_id diisi, dilanjutkan otomatis saat suku cadang itu diserahkan."),
    ("POST", "/api/maintenance/{maintenance_id}/resume"): ("Lanjutkan pekerjaan", "Menghapus penanda tahan dan memberi tahu pihak terkait."),
    ("POST", "/api/maintenance/{maintenance_id}/attachments"): ("Unggah lampiran", "multipart/form-data: kolom file (jpg, png, webp, pdf, xlsx, txt, csv, log; maksimal 10 MB; isi diperiksa) dan inspection_id opsional. Paling banyak 20 lampiran per pekerjaan."),
    ("GET", "/api/maintenance/{maintenance_id}/attachments"): ("Daftar lampiran", "Lampiran pada satu pekerjaan."),
    ("GET", "/api/attachments/{attachment_id}"): ("Unduh lampiran", "Butuh token, jadi di frontend ambil lewat fetch lalu buat URL dari blob."),
    ("DELETE", "/api/attachments/{attachment_id}"): ("Hapus lampiran", "Oleh pengunggah, atau supervisor/admin."),
    ("POST", "/api/auth/change-password"): ("Ganti kata sandi sendiri", "Wajib menyebut kata sandi saat ini. Kata sandi salah dijawab 400 (bukan 401)."),
    ("GET", "/api/alerts/evaluate/status"): ("Status evaluasi alert otomatis", "Apakah penjadwal menyala, interval, waktu dan hasil evaluasi terakhir. Diatur di pengaturan alert.evaluasi_otomatis dan alert.interval_evaluasi_menit."),
    ("GET", "/api/data-sources"): ("Daftar sumber data", "Sumber data beserta pemetaan ke mesin dan kesegaran datanya."),
    ("POST", "/api/data-sources"): ("Tambah sumber data", "Jenis: mtconnect_agent, sensor_gateway, xml_file, manual. Agent wajib beralamat http atau https."),
    ("PATCH", "/api/data-sources/{source_id}"): ("Ubah sumber data", "Mengubah nama, pemetaan mesin, alamat, status aktif, atau catatan."),
    ("DELETE", "/api/data-sources/{source_id}"): ("Hapus sumber data", "Menghapus catatan konfigurasi; data yang sudah masuk tidak ikut terhapus."),
    ("POST", "/api/data-sources/{source_id}/test"): ("Uji koneksi sumber data", "Agent MTConnect: meminta /probe dengan batas 5 detik dan menghitung data item. Alihan tidak diikuti; alamat link-local ditolak."),
}
PARAM = {"outbox_id": "ID item antrean notifikasi", "nama": "Nama berkas cadangan, mis. backend-20261120-070000-000000.db (lihat GET /api/system/backups)", "downtime_id": "ID downtime", "article_id": "ID artikel", "assignment_id": "ID penempatan shift", "jenis": "mesin, kondisi, kualitas, prediksi, alert, pemeliharaan, downtime, kinerja, suku_cadang", "notif_id": "ID notifikasi", "ids": "ID mesin dipisah koma, mis. 1,2", "machine_id": "ID mesin di backend (lihat GET /api/machines)", "alert_id": "ID peringatan", "prediction_id": "ID prediksi",
         "maintenance_id": "ID pemeliharaan", "part_id": "ID suku cadang", "user_id": "ID pengguna (lihat GET /api/admin/users)", "role": "Kode peran: admin, supervisor, planner, teknisi, atau viewer", "limit": "Jumlah hasil maksimum", "status": "Saring menurut status peringatan: baru, diakui, atau selesai"}
RESP = {"Successful Response": "Berhasil", "Validation Error": "Galat validasi (isian tidak sesuai)"}
PESAN = {"missing": "Wajib diisi", "string_type": "Harus berupa teks", "float_parsing": "Harus berupa angka", "int_parsing": "Harus berupa bilangan bulat",
         "json_invalid": "Format JSON tidak valid", "list_type": "Harus berupa daftar"}

JS = """
<script>
const K = %s;
function tr(n){ if(n.nodeType===3){ const t=n.nodeValue.trim(); if(K[t]) n.nodeValue=n.nodeValue.replace(t,K[t]); }
  else if(n.nodeType===1 && n.tagName!=='SCRIPT' && n.tagName!=='STYLE' && n.tagName!=='PRE' && n.tagName!=='CODE'){ n.childNodes.forEach(tr); if(n.placeholder && K[n.placeholder]) n.placeholder=K[n.placeholder]; } }
new MutationObserver(m=>m.forEach(x=>{ x.addedNodes.forEach(tr); if(x.type==='characterData') tr(x.target); })).observe(document.body,{childList:true,subtree:true,characterData:true});
tr(document.body);
</script>
"""
TERJEMAH = {"Try it out": "Coba", "Execute": "Jalankan", "Cancel": "Batal", "Clear": "Hapus", "Authorize": "Otorisasi", "Logout": "Keluar", "Close": "Tutup",
    "Responses": "Respons", "Parameters": "Parameter", "No parameters": "Tanpa parameter", "Request body": "Isi permintaan", "Server response": "Respons server",
    "Response body": "Isi respons", "Response headers": "Header respons", "Request URL": "URL permintaan", "Code": "Kode", "Details": "Detail", "Description": "Deskripsi",
    "Name": "Nama", "Example Value": "Contoh nilai", "Model": "Model", "Schema": "Skema", "Schemas": "Skema", "Links": "Tautan", "No links": "Tanpa tautan", "Download": "Unduh",
    "Available authorizations": "Otorisasi yang tersedia", "Authorized": "Sudah diotorisasi", "Media type": "Tipe media", "Controls Accept header.": "Mengatur header Accept.",
    "Request body required": "Isi permintaan wajib", "required": "wajib", "Required": "Wajib", "Reset": "Atur ulang", "Curl": "Curl", "Token URL:": "URL token:", "Flow:": "Alur:",
    "username:": "Nama pengguna:", "password:": "Kata sandi:", "Client credentials location:": "Lokasi kredensial klien:", "client_id:": "client_id (tidak dipakai):",
    "client_secret:": "client_secret (tidak dipakai):", "Scopes:": "Cakupan:", "Parameter": "Parameter", "Execute": "Jalankan", "Filter by tag": "Saring menurut tag",
    "Expand all": "Buka semua", "Collapse all": "Tutup semua", "Loading...": "Memuat...", "Copy to clipboard": "Salin ke papan klip", "Hide": "Sembunyikan", "Show": "Tampilkan"}


def pasang(app):
    app.title = "API Pemeliharaan Prediktif (CMM dan Contour)"
    app.description = ("Backend untuk prediksi kerusakan mesin CMM dan Contour. Data yang dipakai adalah data simulasi, dan setiap hasil prediksi diberi label Simulasi. "
                       "Hak akses diatur per peran lewat izin modul.aksi. Cara memakai: klik Otorisasi dan masuk dengan akun contoh, lalu coba endpoint di bawah dengan tombol Coba.")
    app.docs_url = None

    @app.get("/docs", include_in_schema=False)
    def docs():
        r = get_swagger_ui_html(openapi_url="/openapi.json", title=app.title, swagger_ui_parameters={"docExpansion": "list", "persistAuthorization": True})
        html = r.body.decode().replace("</body>", JS % json.dumps(TERJEMAH) + "</body>")
        return HTMLResponse(html)

    def openapi():
        if app.openapi_schema:
            return app.openapi_schema
        s = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
        for path, ops in s["paths"].items():
            for met, op in ops.items():
                k = (met.upper(), path)
                if k in RINGKASAN:
                    op["summary"], op["description"] = RINGKASAN[k]
                for p in op.get("parameters", []):
                    p.setdefault("description", PARAM.get(p["name"], ""))
                    if not p["description"]:
                        p["description"] = PARAM.get(p["name"], p["description"])
                for code, rsp in op.get("responses", {}).items():
                    rsp["description"] = RESP.get(rsp.get("description"), rsp.get("description"))
        app.openapi_schema = s
        return s
    app.openapi = openapi

    @app.exception_handler(RequestValidationError)
    async def galat_validasi(request, exc):
        out = []
        for e in exc.errors():
            c, t = e.get("ctx", {}) or {}, e["type"]
            if t in PESAN:
                m = PESAN[t]
            elif t == "string_pattern_mismatch":
                m = f"Format tidak sesuai ketentuan: {c.get('pattern')}"
            elif t == "string_too_short":
                m = f"Terlalu pendek (minimal {c.get('min_length')} karakter)"
            elif t == "string_too_long":
                m = f"Terlalu panjang (maksimal {c.get('max_length')} karakter)"
            elif t == "too_short":
                m = f"Daftar terlalu pendek (minimal {c.get('min_length')} isi)"
            elif t == "too_long":
                m = f"Daftar terlalu panjang (maksimal {c.get('max_length')} isi)"
            elif t == "greater_than_equal":
                m = f"Harus lebih besar atau sama dengan {c.get('ge')}"
            elif t == "less_than_equal":
                m = f"Harus lebih kecil atau sama dengan {c.get('le')}"
            else:
                m = e["msg"]
            out.append({"loc": list(e["loc"]), "msg": m, "type": t})
        return JSONResponse(status_code=422, content={"detail": out})

    @app.exception_handler(StarletteHTTPException)
    async def galat_http(request, exc):
        d = exc.detail
        if d == "Not authenticated":
            d = "Belum masuk. Klik tombol Otorisasi dan login dulu."
        elif d == "Not Found":
            d = "Alamat tidak ditemukan. Buka /docs untuk melihat daftar endpoint."
        return JSONResponse(status_code=exc.status_code, content={"detail": d}, headers=getattr(exc, "headers", None))