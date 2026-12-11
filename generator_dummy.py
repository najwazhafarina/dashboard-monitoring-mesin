"""
generator_dummy.py (hist-2.0) SUDAH TIDAK DIPAKAI dan sengaja dikosongkan.

Skrip lama ini dibuat untuk skema database versi awal dan gagal di database sekarang
(sqlite3.OperationalError: signal_catalog punya 15 kolom). Penggantinya:
  - data historis : generator_historis.py (dijalankan otomatis oleh jalankan_semua.py)
  - simulasi live : mock_agent.py + stream_client.py
Boleh dihapus dari folder ini.
"""
import sys

sys.exit("generator_dummy.py sudah digantikan oleh generator_historis.py (data historis) dan "
         "mock_agent.py + stream_client.py (live). Jalankan: python jalankan_semua.py")
