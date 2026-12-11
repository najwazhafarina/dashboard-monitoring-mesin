"use client"

/**
 * Priority Action: tindakan yang paling perlu dikerjakan sekarang, dihitung dari data nyata backend:
 * alert terbuka (per mesin), permintaan dan stok sparepart, pekerjaan pemeliharaan terlambat, prediksi risiko mesin,
 * downtime yang masih berjalan, dan sinyal mesin yang terlambat. Tiap kandidat diberi skor, diurutkan, lalu
 * tiga teratas ditampilkan. Skor menentukan tingkat (kritis, tinggi, sedang, rendah) dan warnanya.
 * Tampilan memakai template Onboarding Step Tracker (nomor bulat, accordion, tombol di dalam isi),
 * tetapi tingginya tetap dan tanpa scroll: maksimal 3 aksi dan hanya satu yang terbuka.
 */
import { CheckIcon } from "lucide-react"
import { useEffect, useMemo, useRef, useState } from "react"
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import {
  GalatApi,
  PRIORITAS_KOSONG,
  ambilDataPrioritas,
  type AlertPrioritas,
  type DataOverview,
  type DataPrioritas,
  type PekerjaanPrioritas,
} from "@/lib/api"
import { INK, LIME } from "@/components/ui/bento"
import { useBahasa, type Terjemah } from "@/lib/bahasa"
import { cn } from "@/lib/utils"

const MAKS_AKSI = 3

/** Tinta gelap dengan keburaman p% di atas latar lime, dipakai di mode solid. */
const tinta = (p: number) => `color-mix(in oklch, ${INK} ${p}%, transparent)`
const SEGAR_ULANG_MS = 60_000

type Tingkat = "kritis" | "tinggi" | "sedang" | "rendah"

type Aksi = {
  value: string
  skor: number
  title: string
  description: string
  /** id menu (lib/menu.ts) yang dibuka tombol, dan izin yang dibutuhkan untuk membukanya. */
  menu: string
  izin: string
}

/** Warna per tingkat. Kelas ditulis utuh supaya Tailwind tidak membuangnya. */
const NADA: Record<Tingkat, { chip: string; bulat: string; bulatUtama: string; item: string; itemUtama: string }> = {
  kritis: {
    chip: "bg-red-500/15 text-red-400",
    bulat: "border-red-500/60 bg-red-500/10 text-red-400",
    bulatUtama: "bg-red-500 text-white shadow-[0_0_14px_-1px_rgba(239,68,68,0.75)]",
    item: "border-red-500/25 bg-red-500/[0.04]",
    itemUtama: "border-red-500/50 bg-red-500/10 ring-1 ring-red-500/25",
  },
  tinggi: {
    chip: "bg-orange-500/15 text-orange-400",
    bulat: "border-orange-500/60 bg-orange-500/10 text-orange-400",
    bulatUtama: "bg-orange-500 text-white shadow-[0_0_14px_-1px_rgba(249,115,22,0.75)]",
    item: "border-orange-500/25 bg-orange-500/[0.04]",
    itemUtama: "border-orange-500/50 bg-orange-500/10 ring-1 ring-orange-500/25",
  },
  sedang: {
    chip: "bg-amber-500/15 text-amber-400",
    bulat: "border-amber-500/60 bg-amber-500/10 text-amber-400",
    bulatUtama: "bg-amber-500 text-white shadow-[0_0_14px_-1px_rgba(245,158,11,0.75)]",
    item: "border-amber-500/25 bg-amber-500/[0.04]",
    itemUtama: "border-amber-500/50 bg-amber-500/10 ring-1 ring-amber-500/25",
  },
  rendah: {
    chip: "bg-violet-400/15 text-violet-300",
    bulat: "border-violet-400/60 bg-violet-400/10 text-violet-300",
    bulatUtama: "bg-violet-400 text-white shadow-[0_0_14px_-1px_rgba(167,139,250,0.7)]",
    item: "border-violet-400/25 bg-violet-400/[0.04]",
    itemUtama: "border-violet-400/50 bg-violet-400/10 ring-1 ring-violet-400/25",
  },
}

const tingkatDariSkor = (skor: number): Tingkat => (skor >= 90 ? "kritis" : skor >= 70 ? "tinggi" : skor >= 45 ? "sedang" : "rendah")

/** Waktu dari backend adalah UTC; yang tanpa zona waktu dianggap UTC (sama dengan perhitungan umur di backend). */
function waktuMs(s: string): number {
  const iso = s.replace(" ", "T")
  return Date.parse(/(z|[+-]\d{2}:?\d{2})$/i.test(iso) ? iso : `${iso}Z`)
}
const umurJam = (s: string): number => {
  const ms = waktuMs(s)
  return Number.isNaN(ms) ? 0 : Math.max((Date.now() - ms) / 3_600_000, 0)
}

const DASAR_ALERT: Record<string, number> = { kritis: 100, tinggi: 78, sedang: 52, rendah: 30, informasi: 15 }
const URUT_ALERT = ["kritis", "tinggi", "sedang", "rendah", "informasi"]

function teksUmur(jam: number, t: Terjemah): string {
  if (jam < 1) return t("pa.umur.baru")
  if (jam < 48) return t("pa.umur.jam", { n: Math.round(jam) })
  return t("pa.umur.hari", { n: Math.round(jam / 24) })
}

export function turunkanAksi(data: DataOverview, extra: DataPrioritas, machineId: number | undefined, t: Terjemah, locale: string): Aksi[] {
  const hasil: Aksi[] = []
  const nf1 = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 })
  const tgl = new Intl.DateTimeFormat(locale, { day: "numeric", month: "short" })
  const tglJam = new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
  const kodeMesin = machineId !== undefined ? data.kesehatan_mesin?.find((m) => m.machine_id === machineId)?.machine_code : undefined
  const sev = (s: string) => t(`pa.sev.${s}`)

  /* 1. Alert terbuka, dikelompokkan per mesin: yang tertinggi menentukan skor, ditambah umur dan jumlahnya. */
  const alertAktif: AlertPrioritas[] =
    extra.alert?.filter((a) => a.alert_status === "baru" || a.alert_status === "diakui") ??
    (data.alert_aktif?.daftar ?? []).map((a) => ({ ...a, title: null, category: null, alert_type: null, assigned_name: null }))
  const perMesin = new Map<string, AlertPrioritas[]>()
  for (const a of alertAktif) perMesin.set(a.machine_code, [...(perMesin.get(a.machine_code) ?? []), a])
  for (const [mesin, daftar] of perMesin) {
    const urut = [...daftar].sort((a, b) => URUT_ALERT.indexOf(a.severity) - URUT_ALERT.indexOf(b.severity) || waktuMs(a.created_at) - waktuMs(b.created_at))
    const utama = urut[0]
    const jam = umurJam(urut.reduce((tertua, a) => (waktuMs(a.created_at) < waktuMs(tertua) ? a.created_at : tertua), utama.created_at))
    const skor = Math.min(100, (DASAR_ALERT[utama.severity] ?? 30) + Math.min(jam / 24, 3) * 2 + Math.min(daftar.length - 1, 3))
    const judul = utama.title || utama.category || utama.alert_type || t("pa.alert.tanpaJudul")
    hasil.push({
      value: `alert:${mesin}`,
      skor,
      title: t("pa.alert.judul", { tingkat: sev(utama.severity), mesin }),
      description:
        t("pa.alert.detail", { judul, umur: teksUmur(jam, t) }) +
        (daftar.length > 1 ? t("pa.alert.lain", { n: daftar.length - 1 }) : "") +
        (!utama.assigned_name && utama.alert_status === "baru" ? t("pa.alert.belumTugas") : ""),
      menu: "alert",
      izin: "alert.lihat",
    })
  }

  /* 2. Sparepart yang kurang untuk permintaan pemeliharaan yang masih berjalan, dikelompokkan per sparepart. */
  const sudahDibahas = new Set<string>()
  if (extra.permintaan) {
    const peta = new Map<string, { nama: string; stok: number; butuh: number; wo: Set<string>; mesin: Set<string> }>()
    for (const r of extra.permintaan) {
      if (r.request_status !== "diminta" && r.request_status !== "disetujui") continue
      if (kodeMesin && r.machine_code !== kodeMesin) continue
      if (r.stock_quantity >= r.quantity) continue
      const g = peta.get(r.part_code) ?? { nama: r.part_name, stok: r.stock_quantity, butuh: 0, wo: new Set<string>(), mesin: new Set<string>() }
      g.butuh += r.quantity
      g.wo.add(r.wo_number || `#${r.maintenance_id}`)
      g.mesin.add(r.machine_code)
      peta.set(r.part_code, g)
    }
    for (const [kode, g] of peta) {
      sudahDibahas.add(kode)
      const habis = g.stok <= 0
      hasil.push({
        value: `permintaan:${kode}`,
        skor: habis ? 88 : 74,
        title: t(habis ? "pa.permintaan.judulHabis" : "pa.permintaan.judulKurang", { part: g.nama }),
        description: t("pa.permintaan.detail", { wo: [...g.wo].join(", "), mesin: [...g.mesin].join(", "), qty: g.butuh, stok: g.stok }),
        menu: "parts",
        izin: "parts.lihat",
      })
    }
  }

  /* 3. Sparepart di bawah stok minimum (tidak terkait satu mesin, jadi disembunyikan saat filter mesin dipilih). */
  if (extra.stok && machineId === undefined) {
    for (const p of extra.stok) {
      if (sudahDibahas.has(p.part_code)) continue
      const habis = p.stock_quantity <= 0
      const kurang = p.minimum_stock > 0 ? Math.min((p.minimum_stock - p.stock_quantity) / p.minimum_stock, 1) : 0
      hasil.push({
        value: `stok:${p.part_code}`,
        skor: habis ? 60 : 44 + kurang * 10,
        title: t(habis ? "pa.stok.judulHabis" : "pa.stok.judulRendah", { part: p.part_name }),
        description: t("pa.stok.detail", { stok: p.stock_quantity, min: p.minimum_stock, unit: p.unit ? ` ${p.unit}` : "", kode: p.part_code }),
        menu: "parts",
        izin: "parts.lihat",
      })
    }
  }

  /* 4. Pekerjaan pemeliharaan yang sudah lewat jadwal. */
  const sekarang = Date.now()
  const pekerjaan: PekerjaanPrioritas[] =
    extra.pekerjaan?.filter((p) => (p.maintenance_status === "dijadwalkan" || p.maintenance_status === "dikerjakan") && p.scheduled_at && waktuMs(p.scheduled_at) < sekarang) ??
    data.pemeliharaan_lewat_tenggat ??
    []
  for (const p of pekerjaan) {
    if (!p.scheduled_at) continue
    const jam = Math.max((sekarang - waktuMs(p.scheduled_at)) / 3_600_000, 0)
    const wo = p.wo_number || `#${p.maintenance_id}`
    const mendesak = p.priority === "mendesak" || p.priority === "tinggi" ? 8 : 0
    const ringkas = p.description ? ` ${p.description.length > 90 ? `${p.description.slice(0, 90)}…` : p.description}` : ""
    hasil.push({
      value: `pekerjaan:${p.maintenance_id}`,
      skor: 68 + Math.min(jam / 24, 10) * 1.5 + mendesak,
      title: t("pa.overdue.judul", { wo, umur: teksUmur(jam, t) }),
      description: t("pa.overdue.detail", { jenis: p.maintenance_type || t("pa.overdue.jenisKosong"), mesin: p.machine_code, tanggal: tgl.format(new Date(waktuMs(p.scheduled_at))) }) + ringkas,
      menu: "maintenance",
      izin: "maintenance.lihat",
    })
  }

  /* 5. Mesin berisiko menurut prediksi terbaru. Sisa umur yang pendek menaikkan skornya. */
  for (const m of data.kesehatan_mesin ?? []) {
    if (m.risk_level !== "TINGGI" && m.risk_level !== "SEDANG") continue
    const rul = typeof m.rul_hari === "number" ? m.rul_hari : null
    const tinggi = m.risk_level === "TINGGI"
    const skor = tinggi ? 74 + (rul !== null ? (rul <= 7 ? 16 : rul <= 14 ? 8 : 0) : 0) : 46 + (rul !== null && rul <= 14 ? 6 : 0)
    hasil.push({
      value: `risiko:${m.machine_code}`,
      skor,
      title: t("pa.risk.judul", { mesin: m.machine_code, tingkat: sev(tinggi ? "tinggi" : "sedang") }),
      description:
        (typeof m.health_index === "number" ? t("pa.risk.skor", { skor: Math.round(m.health_index) }) : "") +
        (rul !== null ? t("pa.risk.rul", { hari: nf1.format(rul) }) : "") +
        ((m.peringatan_terbuka ?? 0) > 0 ? t("pa.risk.alert", { n: m.peringatan_terbuka as number }) : "") ||
        t("pa.risk.dasar"),
      menu: "prediction",
      izin: "prediction.lihat",
    })
  }

  /* 6. Downtime yang masih berjalan (per mesin bila rinciannya tersedia). */
  if (extra.downtime) {
    for (const d of extra.downtime) {
      if (kodeMesin && d.machine_code !== kodeMesin) continue
      hasil.push({
        value: `downtime:${d.downtime_id}`,
        skor: 84 + Math.min(d.durasi_jam / 24, 1) * 8,
        title: t("pa.downtime.judul", { mesin: d.machine_code }),
        description: t("pa.downtime.detail", { kategori: d.category || "-", umur: teksUmur(d.durasi_jam, t) }) + (d.reason ? t("pa.downtime.alasan", { alasan: d.reason }) : ""),
        menu: "maintenance",
        izin: "maintenance.lihat",
      })
    }
  } else if ((data.downtime_tercatat?.berlangsung ?? 0) > 0) {
    const n = data.downtime_tercatat?.berlangsung ?? 0
    hasil.push({ value: "downtime:umum", skor: 84, title: t("pa.downtime.judulUmum", { n }), description: t("pa.downtime.deskUmum"), menu: "maintenance", izin: "maintenance.lihat" })
  }

  /* 7. Mesin yang sinyalnya terlambat atau tidak ada. */
  for (const m of data.kesehatan_mesin ?? []) {
    if (m.kesegaran_data !== "terlambat" && m.kesegaran_data !== "tidak_tersedia") continue
    const ms = m.waktu_data_terakhir ? waktuMs(m.waktu_data_terakhir) : NaN
    hasil.push({
      value: `data:${m.machine_code}`,
      skor: 42,
      title: t("pa.data.judul", { mesin: m.machine_code }),
      description: Number.isNaN(ms) ? t("pa.data.detailKosong") : t("pa.data.detail", { waktu: tglJam.format(new Date(ms)) }),
      menu: "monitoring",
      izin: "monitoring.lihat",
    })
  }

  return hasil.sort((a, b) => b.skor - a.skor)
}

type Props = {
  token: string
  onSesiBerakhir: () => void
  /** Mesin yang dipilih di filter Overview; kosong = semua mesin. */
  machineId?: number
  /** Data /api/overview yang sama dengan kartu-kartu lain di Overview. */
  data: DataOverview | null
  gagal: boolean
  /** Izin pengguna (sesi.izin). Tombol hanya tampil untuk modul yang boleh dibuka. */
  izin?: string[]
  /** Membuka modul (id menu). Tanpa ini, tombol tidak tampil. */
  onBuka?: (menu: string) => void
  /** Kotak fokus ala bento: latar lime penuh dengan tinta gelap. */
  solid?: boolean
}

export function Pattern({ token, onSesiBerakhir, machineId, data, gagal, izin = [], onBuka, solid = false }: Props) {
  const { t, locale } = useBahasa()
  const [extra, setExtra] = useState<DataPrioritas | null>(null)
  const berakhir = useRef(onSesiBerakhir)
  berakhir.current = onSesiBerakhir

  useEffect(() => {
    let batal = false
    setExtra(null)
    const muat = () =>
      ambilDataPrioritas(token, machineId)
        .then((d) => !batal && setExtra(d))
        .catch((e) => {
          if (batal) return
          if (e instanceof GalatApi && e.status === 401) berakhir.current()
          else setExtra(PRIORITAS_KOSONG)
        })
    muat()
    const id = setInterval(muat, SEGAR_ULANG_MS)
    return () => {
      batal = true
      clearInterval(id)
    }
  }, [token, machineId])

  const semua = useMemo(() => (data && extra ? turunkanAksi(data, extra, machineId, t, locale) : []), [data, extra, machineId, t, locale])
  const steps = semua.slice(0, MAKS_AKSI)

  // Seperti template, satu langkah terbuka sejak awal: aksi nomor 1. Hanya satu yang bisa terbuka supaya tinggi kartu tetap.
  const [opened, setOpened] = useState<string[]>([])
  const sudahAtur = useRef(false)
  useEffect(() => {
    if (sudahAtur.current || !steps.length) return
    sudahAtur.current = true
    setOpened([steps[0].value])
  }, [steps])

  const aman = !!data && !!extra && semua.length === 0

  return (
    <div
      className={cn("flex h-full min-w-0 flex-col overflow-hidden", solid ? "p-5" : "p-4")}
      style={solid ? { borderRadius: 26, background: LIME, color: INK } : { borderRadius: 16, background: "var(--card)", border: "1px solid var(--bd)", boxShadow: "var(--shadow)", color: "var(--tx)" }}
    >
      {data && extra ? (
        <div className="mx-auto flex min-h-0 w-full max-w-md flex-1 flex-col">
          <div className="mb-3 flex shrink-0 items-baseline justify-between gap-3">
            <h2 className="font-semibold text-base">{t("pa.judul")}</h2>
            <p className={cn("truncate text-sm", !solid && "text-muted-foreground")} style={solid ? { color: tinta(70) } : undefined}>
              {aman ? "" : semua.length > MAKS_AKSI ? t("pa.subTop", { k: MAKS_AKSI, n: semua.length }) : t("pa.sub", { n: semua.length })}
            </p>
          </div>
          <div className="min-h-0 flex-1 overflow-hidden">
            {aman ? (
              <Accordion className="w-full space-y-2 border-none" multiple={false} onValueChange={() => {}} value={["aman"]}>
                <AccordionItem className="rounded-lg border border-emerald-200 bg-emerald-50/50 px-4 last:border-b dark:border-emerald-900 dark:bg-emerald-950/30" style={solid ? { borderColor: tinta(30), background: tinta(10), borderRadius: 14 } : undefined} value="aman">
                  <AccordionTrigger className="py-3 hover:no-underline" tabIndex={-1}>
                    <div className="flex items-center gap-3">
                      <div className="flex size-6 shrink-0 items-center justify-center rounded-full bg-emerald-500 font-semibold text-white text-xs" style={solid ? { background: INK, color: LIME } : undefined}>
                        <CheckIcon className="size-3.5" />
                      </div>
                      <span className="font-medium text-sm">{t("pa.aman.judul")}</span>
                    </div>
                  </AccordionTrigger>
                  <AccordionContent className="pb-3 pl-9">
                    <p className={cn("text-sm", !solid && "text-muted-foreground")} style={solid ? { color: tinta(78) } : undefined}>{t("pa.aman.desk")}</p>
                  </AccordionContent>
                </AccordionItem>
              </Accordion>
            ) : (
              <Accordion className="w-full space-y-2 border-none" multiple={false} onValueChange={setOpened} value={opened}>
                {steps.map((step, i) => {
                  const tingkat = tingkatDariSkor(step.skor)
                  const nada = NADA[tingkat]
                  const utama = i === 0
                  const bisaBuka = !!onBuka && izin.includes(step.izin)
                  return (
                    <AccordionItem className={cn("rounded-lg border px-4 last:border-b", !solid && (utama ? nada.itemUtama : nada.item))} key={step.value} style={solid ? { borderColor: tinta(utama ? 40 : 18), background: tinta(utama ? 14 : 5), borderRadius: 14 } : undefined} value={step.value}>
                      <AccordionTrigger className="py-3 hover:no-underline">
                        <div className="flex min-w-0 flex-1 items-center gap-3">
                          <div
                            className={cn("flex size-6 shrink-0 items-center justify-center rounded-full font-semibold text-xs", !solid && (utama ? nada.bulatUtama : `border-2 ${nada.bulat}`), solid && !utama && "border-2")}
                            style={solid ? (utama ? { background: INK, color: LIME } : { borderColor: tinta(50), color: INK }) : undefined}
                          >
                            {i + 1}
                          </div>
                          <span className="min-w-0 flex-1 truncate font-medium text-sm" title={step.title}>
                            {step.title}
                          </span>
                          {!solid && <span className={cn("shrink-0 rounded-full px-1.5 py-0.5 font-semibold text-[10px] uppercase tracking-wide", !solid && nada.chip)} style={solid ? (utama ? { background: INK, color: LIME } : { background: tinta(14), color: INK }) : undefined}>{t(`pa.tingkat.${tingkat}`)}</span>}
                        </div>
                      </AccordionTrigger>
                      <AccordionContent className="pb-3 pl-9">
                        {solid && <span className={cn("mb-2 inline-block rounded-full px-1.5 py-0.5 font-semibold text-[10px] uppercase tracking-wide", !solid && nada.chip)} style={solid ? (utama ? { background: INK, color: LIME } : { background: tinta(14), color: INK }) : undefined}>{t(`pa.tingkat.${tingkat}`)}</span>}
                        <p className={cn("mb-2 line-clamp-3 text-sm", !solid && "text-muted-foreground")} style={solid ? { color: tinta(78) } : undefined} title={step.description}>
                          {step.description}
                        </p>
                        {bisaBuka && (
                          <Button className="h-8" onClick={() => onBuka?.(step.menu)} size="sm" style={solid ? { background: INK, color: LIME } : undefined}>
                            {t(`pa.buka.${step.menu}`)}
                          </Button>
                        )}
                      </AccordionContent>
                    </AccordionItem>
                  )
                })}
              </Accordion>
            )}
          </div>
        </div>
      ) : gagal && !data ? (
        <div className="text-sm text-muted-foreground" style={solid ? { color: tinta(75) } : undefined}>
          <p>{t("pa.gagal")}</p>
        </div>
      ) : (
        <Skeleton className="h-full rounded-[12px]" />
      )}
    </div>
  )
}

export { Pattern as PriorityAction }
export default Pattern