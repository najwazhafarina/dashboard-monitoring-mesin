"""Notifikasi eksternal (email dan webhook) lewat antrean (outbox).
Alur: alert dibuat atau ditugaskan -> notifikasi di dashboard dibuat -> bila email/webhook diaktifkan di pengaturan dan tingkat alert cukup tinggi, pesan masuk antrean notification_outbox.
Pengiriman dilakukan terpisah (POST /api/admin/outbox/process, atau jalankan kirim_notifikasi_tertunda.py di terminal lain) supaya jaringan yang lambat tidak menahan permintaan API.
Pesan gagal dicoba ulang sampai 3 kali, lalu berstatus gagal dan bisa dicoba lagi manual. Tidak ada yang dikirim bila pengaturan belum diaktifkan."""
import json
import os
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

from .audit import catat
from .db import get_db
from .pengaturan import TINGKAT_NOTIF, ambil
from .security import butuh_izin

router = APIRouter(prefix="/api/admin")
MAKS_COBA = 3
SUFIKS = " (data simulasi)"


def now():
    return datetime.now(timezone.utc).isoformat()


def antre(db, user_ids, alert_id, pesan, severity=None):
    """Memasukkan pesan ke antrean sesuai pengaturan. Tidak melakukan commit (dipanggil di dalam transaksi pemanggil). Mengembalikan jumlah item antrean."""
    if severity is not None and TINGKAT_NOTIF.index(severity) < TINGKAT_NOTIF.index(ambil(db, "notifikasi.min_tingkat")):
        return 0
    n, t = 0, now()
    if ambil(db, "notifikasi.webhook_aktif") and ambil(db, "notifikasi.webhook_url"):
        db.execute("INSERT INTO notification_outbox(channel, target, message, alert_id, created_at) VALUES ('webhook',?,?,?,?)", ("webhook", pesan + SUFIKS, alert_id, t)); n += 1
    if ambil(db, "notifikasi.email_aktif") and ambil(db, "notifikasi.smtp_host") and user_ids:
        for r in db.execute(f"SELECT email FROM users WHERE user_id IN ({','.join('?' * len(set(user_ids)))}) AND account_status='aktif' AND email IS NOT NULL AND email<>''", sorted(set(user_ids))):
            db.execute("INSERT INTO notification_outbox(channel, target, message, alert_id, created_at) VALUES ('email',?,?,?,?)", (r["email"], pesan + SUFIKS, alert_id, t)); n += 1
    return n


def _kirim_webhook(url, pesan, alert_id):
    r = httpx.post(url, json={"text": pesan, "alert_id": alert_id, "simulasi": True}, timeout=5.0)
    r.raise_for_status()


def _kirim_email(konf, tujuan, pesan):
    m = EmailMessage()
    m["Subject"] = pesan[:120]
    m["From"] = konf["dari"] or konf["user"]
    m["To"] = tujuan
    m.set_content(pesan)
    with smtplib.SMTP(konf["host"], konf["port"], timeout=10) as s:
        if konf["tls"]:
            s.starttls()
        sandi = os.environ.get("SMTP_PASSWORD", "")
        if konf["user"] and sandi:
            s.login(konf["user"], sandi)
        s.send_message(m)


def proses(db, maks=50):
    """Mengirim item antrean yang menunggu. Mengembalikan {terkirim, gagal, dilewati}. Pengaturan dibaca saat ini: bila kanal sudah dimatikan, itemnya dilewati (tetap menunggu)."""
    hasil = {"terkirim": 0, "gagal": 0, "dilewati": 0}
    konf = {"host": ambil(db, "notifikasi.smtp_host"), "port": ambil(db, "notifikasi.smtp_port"), "tls": ambil(db, "notifikasi.smtp_tls"),
            "user": ambil(db, "notifikasi.smtp_user"), "dari": ambil(db, "notifikasi.smtp_dari")}
    for it in db.execute("SELECT * FROM notification_outbox WHERE status='menunggu' ORDER BY outbox_id LIMIT ?", (maks,)).fetchall():
        aktif = ambil(db, "notifikasi.webhook_aktif") if it["channel"] == "webhook" else ambil(db, "notifikasi.email_aktif")
        if not aktif:
            hasil["dilewati"] += 1
            continue
        try:
            if it["channel"] == "webhook":
                _kirim_webhook(ambil(db, "notifikasi.webhook_url"), it["message"], it["alert_id"])
            else:
                _kirim_email(konf, it["target"], it["message"])
            db.execute("UPDATE notification_outbox SET status='terkirim', attempts=attempts+1, sent_at=?, last_error=NULL WHERE outbox_id=?", (now(), it["outbox_id"]))
            hasil["terkirim"] += 1
        except Exception as e:  # kegagalan jaringan, SMTP, atau tanggapan error: dicatat, bukan menghentikan semua
            n = it["attempts"] + 1
            db.execute("UPDATE notification_outbox SET status=?, attempts=?, last_error=? WHERE outbox_id=?", ("gagal" if n >= MAKS_COBA else "menunggu", n, str(e)[:300], it["outbox_id"]))
            hasil["gagal"] += 1
        db.commit()
    return hasil


@router.get("/outbox", tags=["Administrasi"])
def lihat_antrean(status: Optional[str] = Query(None, pattern="^(menunggu|terkirim|gagal)$"), limit: int = Query(50, ge=1, le=200), db=Depends(get_db), u=Depends(butuh_izin("admin.lihat"))):
    """Antrean notifikasi eksternal beserta jumlah per status."""
    jumlah = {r[0]: r[1] for r in db.execute("SELECT status, COUNT(*) FROM notification_outbox GROUP BY status")}
    q, a = "SELECT outbox_id, channel, target, message, alert_id, status, attempts, last_error, created_at, sent_at FROM notification_outbox", []
    if status:
        q += " WHERE status=?"; a.append(status)
    return {"jumlah": {k: jumlah.get(k, 0) for k in ("menunggu", "terkirim", "gagal")}, "items": [dict(r) for r in db.execute(q + " ORDER BY outbox_id DESC LIMIT ?", (*a, limit))]}


@router.post("/outbox/process", tags=["Administrasi"])
def proses_antrean(db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    """Mengirim sekarang semua pesan yang menunggu (maksimal 50 per panggilan)."""
    h = proses(db)
    catat(db, u, "proses_outbox", "admin", "outbox", None, h)
    return h


@router.post("/outbox/{outbox_id}/retry", tags=["Administrasi"])
def ulangi(outbox_id: int, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    """Mengembalikan pesan berstatus gagal ke antrean (percobaan diulang dari nol)."""
    cur = db.execute("UPDATE notification_outbox SET status='menunggu', attempts=0 WHERE outbox_id=? AND status='gagal'", (outbox_id,))
    if cur.rowcount == 0:
        raise HTTPException(409, "Item tidak ada atau tidak berstatus gagal")
    db.commit()
    catat(db, u, "ulangi_outbox", "admin", "outbox", outbox_id)
    return {"status": "menunggu"}


@router.post("/notifications/test", status_code=201, tags=["Administrasi"])
def uji_notifikasi(db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    """Memasukkan pesan uji ke antrean (webhook, dan email ke akun yang sedang dipakai bila punya email), lalu jalankan /outbox/process. Mengabaikan batas tingkat."""
    n = antre(db, [u["user_id"]], None, "Pesan uji notifikasi dari dashboard predictive maintenance")
    db.commit()
    if n == 0:
        raise HTTPException(409, "Tidak ada kanal yang siap: aktifkan webhook (dengan URL) atau email (dengan host SMTP, dan isi email akun ini) di pengaturan")
    catat(db, u, "uji_notifikasi", "admin", "outbox", None, {"item": n})
    return {"item_antrean": n}
