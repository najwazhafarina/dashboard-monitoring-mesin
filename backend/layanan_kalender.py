"""Kalender alert: jumlah alert (atau catatan downtime) per hari selama setahun, untuk grafik Alert Calendar di halaman Overview.
Hari dihitung menurut WIB (UTC+7), sama dengan jam operasi yang dipakai layanan_alert.py, supaya alert pukul 23:30 WIB tidak jatuh ke hari berikutnya.
Hanya hari yang punya kejadian yang dikirim; hari kosong diisi nol oleh grafik di frontend."""
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query

from .db import get_db
from .security import butuh_izin

router = APIRouter()
WIB = timezone(timedelta(hours=7))

# (tabel, kolom waktu). Nama ini tetap di kode, bukan dari input pengguna, jadi aman dipakai di SQL.
SUMBER = {"alert": ("alerts", "created_at"), "downtime": ("downtime_events", "started_at")}


@router.get("/api/kalender-alert", tags=["Peringatan"])
def kalender_alert(hari: int = Query(365, ge=28, le=730, description="Panjang periode (hari) yang berakhir hari ini"),
                   machine_id: Optional[int] = None,
                   jenis: str = Query("alert", pattern="^(alert|downtime)$", description="alert = alert yang dibuat, downtime = catatan downtime yang dimulai"),
                   db=Depends(get_db), u=Depends(butuh_izin("alert.lihat"))):
    """Jumlah kejadian per hari. Contoh hasil: {"akhir": "2026-12-03", "total": 812, "hari": [{"date": "2026-11-30", "count": 4}, ...]}"""
    akhir = datetime.now(WIB).date()
    awal = akhir - timedelta(days=hari - 1)
    tabel, kolom = SUMBER[jenis]
    hari_wib = f"date({kolom}, '+7 hours')"
    q = f"SELECT {hari_wib}, COUNT(*) FROM {tabel} WHERE {hari_wib} >= ?"
    arg = [awal.isoformat()]
    if machine_id:
        q += " AND machine_id=?"
        arg.append(machine_id)
    q += f" GROUP BY {hari_wib} ORDER BY 1"
    baris = [{"date": r[0], "count": r[1]} for r in db.execute(q, arg) if r[0] and r[0] <= akhir.isoformat()]
    return {"jenis": jenis, "awal": awal.isoformat(), "akhir": akhir.isoformat(), "total": sum(b["count"] for b in baris), "hari": baris}