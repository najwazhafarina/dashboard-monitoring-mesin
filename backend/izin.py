"""Daftar izin (modul.aksi) dan matriks bawaan peran. Matriks disimpan di tabel permissions dan bisa diubah admin lewat API.
Sesuai Spesifikasi Fitur Dashboard bagian 8: Administrator, Supervisor, Maintenance Planner, Technician, Viewer. Pembagian ini RANCANGAN AWAL, perlu konfirmasi AHM."""

IZIN_VALID = [
    "overview.lihat",
    "machine.lihat", "machine.tambah", "machine.ubah",
    "monitoring.lihat", "monitoring.tambah", "monitoring.kerjakan",
    "quality.lihat", "quality.ubah",
    "prediction.lihat", "prediction.buat", "prediction.ubah",
    "alert.lihat", "alert.kerjakan", "alert.tugaskan", "alert.ubah",
    "maintenance.lihat", "maintenance.tambah", "maintenance.ubah", "maintenance.setujui", "maintenance.tugaskan", "maintenance.kerjakan",
    "parts.lihat", "parts.tambah", "parts.ubah", "parts.kerjakan",
    "report.lihat", "report.ekspor",
    "admin.lihat", "admin.kelola",
]

ARTI = {"lihat": "melihat", "tambah": "menambah/membuat data", "ubah": "mengubah data/konfigurasi", "buat": "membuat", "kerjakan": "mengerjakan/menjalankan", "setujui": "menyetujui atau membatalkan",
        "tugaskan": "menugaskan", "ekspor": "mengekspor", "kelola": "mengelola"}

PERAN = [  # (kode, nama tampil, tanggung jawab utama)
    ("admin", "Administrator", "Mengelola pengguna, hak akses, konfigurasi, sumber data, model, log, dan kesehatan sistem."),
    ("supervisor", "Supervisor", "Memantau kondisi, meninjau alert, meninjau dan menyetujui permintaan maintenance, serta memantau kinerja."),
    ("planner", "Maintenance Planner", "Merencanakan jadwal, mengelola work order, mengatur prioritas, dan mengoordinasikan sumber daya."),
    ("teknisi", "Technician", "Melihat penugasan, menjalankan pekerjaan, mengisi inspeksi, mencatat tindakan, dan melaporkan hasil."),
    ("viewer", "Viewer", "Melihat dashboard, monitoring, laporan, dan informasi sesuai izin."),
]

_LIHAT = [i for i in IZIN_VALID if i.endswith(".lihat") and not i.startswith("admin.")]
DEFAULT = {
    "admin": list(IZIN_VALID),
    "supervisor": _LIHAT + ["machine.ubah", "monitoring.kerjakan", "prediction.buat", "alert.kerjakan", "alert.tugaskan",
                            "maintenance.tambah", "maintenance.ubah", "maintenance.setujui", "maintenance.tugaskan", "maintenance.kerjakan",
                            "parts.tambah", "parts.ubah", "parts.kerjakan", "report.ekspor"],
    "planner": _LIHAT + ["maintenance.tambah", "maintenance.ubah", "maintenance.tugaskan", "report.ekspor"],
    "teknisi": [i for i in _LIHAT if not i.startswith("report.")] + ["monitoring.kerjakan", "prediction.buat", "alert.kerjakan", "maintenance.tambah", "maintenance.kerjakan", "parts.kerjakan"],
    "viewer": _LIHAT,
}
