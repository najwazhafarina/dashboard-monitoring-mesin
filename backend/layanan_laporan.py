"""Tahap E (bagian 2): laporan dan ekspor.
Jenis laporan, kolom, dan format ekspor di sini RANCANGAN AWAL, belum dikonfirmasi AHM. Semua data masih SIMULASI.
Melihat laporan (format json) butuh izin report.lihat; mengunduh berkas (csv, xlsx, pdf) butuh report.ekspor. Setiap ekspor dicatat di audit log."""
import csv
import io
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from .audit import catat
from .db import get_db
from .layanan_perencanaan import _dt, hitung_kinerja
from .layanan_pantau import LABEL_DATA_SIMULASI
from .security import butuh_izin

router = APIRouter()
BATAS_BARIS = 5000


def _filter(w, a, kolom, machine_id, dari, sampai, kolom_waktu):
    if machine_id:
        w.append(f"{kolom}=?"); a.append(machine_id)
    for d, op in ((dari, ">="), (sampai, "<=")):
        if d:
            try:
                x = _dt(d)
            except ValueError:
                raise HTTPException(422, "Format tanggal tidak dikenali")
            w.append(f"{kolom_waktu}{op}?"); a.append(x.strftime("%Y-%m-%dT%H:%M:%S"))


def _q(db, sql, a):
    return [dict(r) for r in db.execute(sql + f" LIMIT {BATAS_BARIS}", a)]


def _mesin(db, machine_id, dari, sampai):
    w, a = ["1=1"], []
    if machine_id:
        w.append("machine_id=?"); a.append(machine_id)
    return _q(db, "SELECT machine_code, machine_name, machine_type, location, plant, area, line, machine_status, installation_date FROM machines WHERE " + " AND ".join(w) + " ORDER BY machine_code", a)


def _kondisi(db, machine_id, dari, sampai):
    w, a = ["1=1"], []
    if machine_id:
        w.append("m.machine_id=?"); a.append(machine_id)
    return _q(db, "SELECT m.machine_code, p.predicted_at, p.prediction_score, p.risk_level, p.health_index, p.health_status, p.model_name FROM machines m LEFT JOIN prediction_results p ON p.prediction_id="
              "(SELECT prediction_id FROM prediction_results WHERE machine_id=m.machine_id ORDER BY predicted_at DESC, prediction_id DESC LIMIT 1) WHERE " + " AND ".join(w) + " ORDER BY m.machine_code", a)


def _kualitas(db, machine_id, dari, sampai):
    w, a = ["1=1"], []
    _filter(w, a, "q.machine_id", machine_id, dari, sampai, "q.recorded_at")
    return _q(db, "SELECT m.machine_code, q.recorded_at, q.total_characteristics, q.in_tolerance, q.out_of_tolerance, q.quality_rate FROM quality_records q JOIN machines m USING(machine_id) WHERE "
              + " AND ".join(w) + " ORDER BY q.recorded_at DESC", a)


def _prediksi(db, machine_id, dari, sampai):
    w, a = ["1=1"], []
    _filter(w, a, "p.machine_id", machine_id, dari, sampai, "p.predicted_at")
    return _q(db, "SELECT m.machine_code, p.predicted_at, p.prediction_score, p.risk_level, p.health_index, p.health_status, p.model_name, p.model_version FROM prediction_results p JOIN machines m USING(machine_id) WHERE "
              + " AND ".join(w) + " ORDER BY p.predicted_at DESC", a)


def _alert(db, machine_id, dari, sampai):
    w, a = ["1=1"], []
    _filter(w, a, "x.machine_id", machine_id, dari, sampai, "x.created_at")
    return _q(db, "SELECT x.alert_id, m.machine_code, x.category, x.severity, x.alert_status, x.title, x.created_at, x.acknowledged_at, x.resolved_at, x.resolution_notes FROM alerts x JOIN machines m USING(machine_id) WHERE "
              + " AND ".join(w) + " ORDER BY x.created_at DESC", a)


def _pemeliharaan(db, machine_id, dari, sampai):
    w, a = ["1=1"], []
    _filter(w, a, "p.machine_id", machine_id, dari, sampai, "p.requested_at")
    return _q(db, "SELECT p.maintenance_id, m.machine_code, p.maintenance_type, p.priority, p.maintenance_status, p.review_status, p.requested_at, p.scheduled_at, p.started_at, p.completed_at, "
              "t.full_name teknisi, (SELECT COALESCE(SUM(amount),0) FROM maintenance_costs c WHERE c.maintenance_id=p.maintenance_id) biaya_idr FROM maintenance_records p JOIN machines m USING(machine_id) "
              "LEFT JOIN users t ON t.user_id=p.assigned_to WHERE " + " AND ".join(w) + " ORDER BY p.requested_at DESC", a)


def _downtime(db, machine_id, dari, sampai):
    w, a = ["1=1"], []
    _filter(w, a, "d.machine_id", machine_id, dari, sampai, "d.started_at")
    rows = _q(db, "SELECT d.downtime_id, m.machine_code, d.category, d.reason, d.impact, d.started_at, d.ended_at FROM downtime_events d JOIN machines m USING(machine_id) WHERE "
              + " AND ".join(w) + " ORDER BY d.started_at DESC", a)
    s = datetime.now(timezone.utc)
    for r in rows:
        akhir = _dt(r["ended_at"]) or s
        r["durasi_jam"] = round((akhir - _dt(r["started_at"])).total_seconds() / 3600, 2)
        r["status"] = "selesai" if r["ended_at"] else "berjalan"
    return rows


def _kinerja(db, machine_id, dari, sampai):
    k = hitung_kinerja(db, machine_id, _dt(dari) if dari else None, _dt(sampai) if sampai else None)
    out = [{"indikator": "jumlah_pekerjaan", "nilai": k["jumlah_pekerjaan"], "satuan": "buah", "catatan": ""}]
    for nama in ("completion_rate", "overdue_rate", "mttr", "mtbf"):
        x = k[nama]
        out.append({"indikator": nama, "nilai": x.get("nilai"), "satuan": x.get("satuan", ""), "catatan": x.get("alasan", k["definisi"][nama])})
    d, b = k["downtime"], k["biaya"]
    out.append({"indikator": "total_downtime", "nilai": d.get("total_jam"), "satuan": "jam", "catatan": d.get("alasan", k["definisi"]["downtime"])})
    out.append({"indikator": "total_biaya", "nilai": b.get("total"), "satuan": "IDR", "catatan": b.get("alasan", k["definisi"]["biaya"])})
    return out


def _suku_cadang(db, machine_id, dari, sampai):
    return _q(db, "SELECT part_code, part_name, stock_quantity, minimum_stock, unit, CASE WHEN stock_quantity<=minimum_stock THEN 'rendah' ELSE 'aman' END status_stok FROM spare_parts ORDER BY part_code", [])


JENIS = {"mesin": _mesin, "kondisi": _kondisi, "kualitas": _kualitas, "prediksi": _prediksi, "alert": _alert, "pemeliharaan": _pemeliharaan,
         "downtime": _downtime, "kinerja": _kinerja, "suku_cadang": _suku_cadang}


def _susun(db, jenis, machine_id, dari, sampai, kolom):
    if jenis not in JENIS:
        raise HTTPException(404, f"Jenis laporan tidak dikenal. Pilihan: {', '.join(JENIS)}")
    if machine_id and not db.execute("SELECT 1 FROM machines WHERE machine_id=?", (machine_id,)).fetchone():
        raise HTTPException(404, "Mesin tidak ditemukan")
    rows = JENIS[jenis](db, machine_id, dari, sampai)
    tersedia = list(rows[0].keys()) if rows else []
    if kolom:
        pilih = [k.strip() for k in kolom.split(",") if k.strip()]
        salah = [k for k in pilih if rows and k not in tersedia]
        if salah:
            raise HTTPException(422, f"Kolom tidak dikenal: {', '.join(salah)}. Tersedia: {', '.join(tersedia)}")
        rows = [{k: r[k] for k in pilih} for r in rows]
        tersedia = pilih if rows else []
    return rows, tersedia


def _csv(rows, kolom):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(kolom)
    for r in rows:
        w.writerow(["" if r[k] is None else r[k] for k in kolom])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM supaya Excel membaca UTF-8


def _xlsx(rows, kolom, judul):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
    except ImportError:
        raise HTTPException(501, "Ekspor xlsx butuh paket openpyxl. Jalankan: pip install openpyxl")
    wb = Workbook()
    ws = wb.active
    ws.title = judul[:30]
    ws.append(kolom)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append([r[k] for k in kolom])
    for i, k in enumerate(kolom, 1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(40, max(len(k), *(len(str(r[k])) for r in rows[:200])) + 2) if rows else len(k) + 2
    ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _pdf(rows, kolom, judul):
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError:
        raise HTTPException(501, "Ekspor pdf butuh paket reportlab. Jalankan: pip install reportlab")
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=20, rightMargin=20, topMargin=20, bottomMargin=20)
    st = getSampleStyleSheet()
    sel = st["BodyText"].clone("sel", fontSize=6.5, leading=8)
    data = [[Paragraph(f"<b>{k}</b>", sel) for k in kolom]] + [[Paragraph(str("" if r[k] is None else r[k]).replace("&", "&amp;").replace("<", "&lt;"), sel) for k in kolom] for r in rows[:1000]]
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    cat = f"{LABEL_DATA_SIMULASI}. Dibuat {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')} UTC. {len(rows)} baris" + (" (PDF dibatasi 1000 baris pertama)." if len(rows) > 1000 else ".")
    doc.build([Paragraph(judul, st["Title"]), Paragraph(cat, st["BodyText"]), Spacer(1, 8), t])
    return out.getvalue()


@router.get("/api/reports", tags=["Laporan"])
def jenis_laporan(u=Depends(butuh_izin("report.lihat"))):
    """Daftar jenis laporan dan format yang didukung."""
    return {"jenis": list(JENIS), "format": ["json", "csv", "xlsx", "pdf"], "batas_baris": BATAS_BARIS,
            "catatan": "json butuh report.lihat; csv, xlsx, dan pdf butuh report.ekspor. xlsx dan pdf butuh paket openpyxl dan reportlab."}


@router.get("/api/reports/{jenis}", tags=["Laporan"])
def laporan(jenis: str, format: str = Query("json", pattern="^(json|csv|xlsx|pdf)$"), machine_id: Optional[int] = None,
            dari: Optional[str] = Query(None, description="Batas awal (UTC), mis. 2026-11-01"), sampai: Optional[str] = Query(None, description="Batas akhir (UTC)"),
            kolom: Optional[str] = Query(None, description="Kolom yang dipilih, dipisah koma. Kosong = semua"),
            db=Depends(get_db), u=Depends(butuh_izin("report.lihat"))):
    """Membuat laporan. format=json menampilkan di layar; csv, xlsx, pdf mengunduh berkas dan butuh izin report.ekspor."""
    if format != "json" and "report.ekspor" not in u["izin"]:
        raise HTTPException(403, "Mengunduh laporan butuh izin report.ekspor")
    rows, kolom_ok = _susun(db, jenis, machine_id, dari, sampai, kolom)
    if format == "json":
        return {"jenis": jenis, "label": LABEL_DATA_SIMULASI, "dibuat_pada": datetime.now(timezone.utc).isoformat(), "jumlah_baris": len(rows), "terpotong": len(rows) >= BATAS_BARIS, "kolom": kolom_ok, "baris": rows}
    if not rows:
        raise HTTPException(404, "Tidak ada data untuk laporan ini, berkas tidak dibuat")
    judul = f"Laporan {jenis}"
    if format == "csv":
        isi, mime = _csv(rows, kolom_ok), "text/csv; charset=utf-8"
    elif format == "xlsx":
        isi, mime = _xlsx(rows, kolom_ok, judul), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        isi, mime = _pdf(rows, kolom_ok, judul), "application/pdf"
    catat(db, u, "ekspor_laporan", "report", "laporan", jenis, {"format": format, "baris": len(rows), "machine_id": machine_id})
    nama = f"laporan_{jenis}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.{format}"
    return Response(isi, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{nama}"'})
