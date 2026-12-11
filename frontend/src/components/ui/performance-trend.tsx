"use client"

/**
 * Performance Trend: dua garis (Availability dan Quality Rate) dalam satu grafik.
 * Bentuk dan gerak mengikuti template Chart Line (garis halus, area tipis, garis bidik, titik akhir berdenyut),
 * ditulis dengan SVG + framer-motion (sudah terpasang) dan warna variabel kartu dashboard (--card, --tx, --bd, --grid).
 *
 * Fokus:
 *  - activeKey menentukan garis yang tampil jelas. Garis lainnya menjadi samar (garis, area, dan titik akhirnya).
 *  - activeKey dikendalikan dari luar, jadi kartu KPI di Overview dan grafik ini selalu sama.
 *  - Klik kartu KPI mengubah activeKey dari luar. Klik garis, titik akhir, atau tombol legend di grafik
 *    memanggil onActiveChange, lalu Overview menaikkan kartu KPI yang sesuai.
 *
 * Tampilan: garis tanpa area (sumbu-y tidak mulai dari 0, jadi area akan menyesatkan), garis target putus-putus,
 * penanda titik hanya pada hari yang di bawah target, dan pita arsir "tanpa data" pada hari yang tidak punya data sama sekali.
 * Target (prop target, bawaan 95; null = tanpa garis target) hanya berlaku untuk Availability dan Quality Rate.
 * Garis target dan penanda ikut samar saat fokus ada di garis lain (mis. Kondisi mesin).
 *
 * Data datang dari Overview (metrics), jadi komponen ini tidak memuat data sendiri dan memakai rentang yang sama
 * dengan kartu KPI (30 hari terakhir). Nilai berupa persen.
 * Warna garis mengikuti warna aksen kartu KPI-nya (metric.accent dari Overview): oranye tua untuk Availability dan merah tua untuk Quality Rate.
 */
import { useEffect, useId, useState } from "react"
import { motion, useReducedMotion } from "framer-motion"

import type { TrendMetric } from "@/components/ui/cell-column-trend"
import { useBahasa } from "@/lib/bahasa"

const W = 480
const H = 188
const PAD = { l: 40, r: 60, t: 12, b: 24 }
/** Cadangan bila metrik tidak membawa accent. Normalnya warna datang dari accent (sama dengan kartu KPI). */
const WARNA: Record<string, string> = { kondisi: "#b4f24e", availability: "#a78bfa", quality_rate: "#94a3b8" }
/** Garis yang memakai target (persen Availability dan Quality Rate). Garis lain, mis. persen mesin normal, tidak ikut target. */
const PUNYA_TARGET = ["availability", "quality_rate"]
const warnaDari = (m: TrendMetric) => m.accent ?? WARNA[m.key] ?? "#94a3b8"
/** Keburaman garis yang tidak difokuskan. */
const REDUP = 0.22

type Pt = { x: number; y: number }

const r1 = (v: number) => Math.round(v * 10) / 10

/** Garis halus yang tidak melewati nilai data (interpolasi monoton), supaya garis tidak "melambung" di luar rentang. */
function garisHalus(p: Pt[]): string {
  const n = p.length
  if (n === 0) return ""
  if (n === 1) return `M${p[0].x},${p[0].y}`
  if (n === 2) return `M${p[0].x},${p[0].y}L${p[1].x},${p[1].y}`
  const dx: number[] = []
  const m: number[] = []
  const s: number[] = []
  for (let i = 0; i < n - 1; i++) {
    dx[i] = p[i + 1].x - p[i].x
    m[i] = (p[i + 1].y - p[i].y) / dx[i]
  }
  s[0] = m[0]
  s[n - 1] = m[n - 2]
  for (let i = 1; i < n - 1; i++) s[i] = m[i - 1] * m[i] <= 0 ? 0 : (m[i - 1] + m[i]) / 2
  for (let i = 0; i < n - 1; i++) {
    if (m[i] === 0) {
      s[i] = 0
      s[i + 1] = 0
      continue
    }
    const a = s[i] / m[i]
    const b = s[i + 1] / m[i]
    const q = a * a + b * b
    if (q > 9) {
      const k = 3 / Math.sqrt(q)
      s[i] = k * a * m[i]
      s[i + 1] = k * b * m[i]
    }
  }
  let d = `M${p[0].x},${p[0].y}`
  for (let i = 0; i < n - 1; i++) {
    const h = dx[i] / 3
    d += `C${r1(p[i].x + h)},${r1(p[i].y + s[i] * h)},${r1(p[i + 1].x - h)},${r1(p[i + 1].y - s[i + 1] * h)},${r1(p[i + 1].x)},${r1(p[i + 1].y)}`
  }
  return d
}

/** Rentang sumbu-y mengikuti data (persen tidak perlu mulai dari 0), dibatasi 0 sampai 100. */
function skala(nilai: number[]): { lo: number; hi: number; ticks: number[] } {
  if (!nilai.length) return { lo: 0, hi: 100, ticks: [0, 25, 50, 75, 100] }
  const mn = Math.min(...nilai)
  const mx = Math.max(...nilai)
  const rentang = Math.max(mx - mn, 2)
  const tengah = (mx + mn) / 2
  const kasar = rentang * 1.5
  const langkah = [0.5, 1, 2, 5, 10, 20, 25].find((f) => f * 4 >= kasar) ?? 25
  let lo = Math.max(0, Math.floor((tengah - kasar / 2) / langkah) * langkah)
  let hi = Math.min(100, Math.ceil((tengah + kasar / 2) / langkah) * langkah)
  if (hi - lo < langkah * 2) hi = Math.min(100, lo + langkah * 2)
  if (hi - lo < langkah * 2) lo = Math.max(0, hi - langkah * 2)
  const ticks: number[] = []
  for (let v = lo; v <= hi + 1e-9; v += langkah) ticks.push(Math.round(v * 100) / 100)
  return { lo, hi, ticks }
}

type Props = {
  /** Satu entri per garis (Availability dan Quality Rate). Format sama dengan yang dipakai Overview untuk grafik sel. */
  metrics: TrendMetric[]
  /** Kunci garis yang difokuskan. Garis lain dibuat samar. */
  activeKey: string
  /** Dipanggil saat garis, titik akhir, atau tombol legend diklik. */
  onActiveChange: (key: string) => void
  title?: string
  caption?: string
  /** Keterangan tambahan, ditampilkan sebagai tooltip caption (mis. "Data terakhir ..."). */
  status?: string
  /** Peringatan setelah caption (amber), mis. "Data sudah lama". */
  notice?: string
  tabsLabel?: string
  /** Garis target (persen) untuk kedua garis. Bawaan 95. Isi null untuk menyembunyikan. */
  target?: number | null
}

export function PerformanceTrend({ metrics, activeKey, onActiveChange, title, caption, status, notice, tabsLabel, target = 95 }: Props) {
  const { t, locale } = useBahasa()
  const kurangGerak = useReducedMotion()
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "")
  const [aktif, setAktif] = useState<number | null>(null)
  /** Jeda animasi masuk titik akhir hanya dipakai saat grafik pertama kali muncul, bukan saat fokus dipindah. */
  const [siap, setSiap] = useState(false)
  useEffect(() => {
    const id = setTimeout(() => setSiap(true), 1400)
    return () => clearTimeout(id)
  }, [])

  const nf = (n: number, d = 1) => new Intl.NumberFormat(locale, { minimumFractionDigits: 0, maximumFractionDigits: d }).format(n)
  const fmt = (m: TrendMetric | undefined, v: number) => (m?.format ? m.format(v) : `${nf(v, 1)}%`)

  const seri = metrics.map((m) => ({ m, warna: warnaDari(m) }))
  const n = Math.max(0, ...metrics.map((m) => m.values.length))
  /** Deret yang lebih pendek disejajarkan ke kanan, supaya hari terakhir tetap sejajar. */
  const nilaiDi = (m: TrendMetric, i: number): number | null => m.values[i - (n - m.values.length)] ?? null
  const labelSumber = metrics.reduce<string[]>((a, m) => ((m.labels?.length ?? 0) > a.length ? (m.labels as string[]) : a), [])
  const labelDi = (i: number) => labelSumber[i - (n - labelSumber.length)] ?? ""

  const fokusM = metrics.find((m) => m.key === activeKey) ?? metrics[0]
  const nilaiFokus = fokusM ? Array.from({ length: n }, (_, i) => nilaiDi(fokusM, i)).filter((v): v is number => v !== null) : []
  const rata = nilaiFokus.length ? nilaiFokus.reduce((a, b) => a + b, 0) / nilaiFokus.length : null
  const terakhir = nilaiFokus.length ? nilaiFokus[nilaiFokus.length - 1] : null

  const semua = seri.flatMap(({ m }) => Array.from({ length: n }, (_, i) => nilaiDi(m, i)).filter((v): v is number => v !== null))
  const adaTarget = typeof target === "number"
  const { lo, hi, ticks } = skala(adaTarget ? [...semua, target] : semua)
  const plot = { x: PAD.l, y: PAD.t, w: W - PAD.l - PAD.r, h: H - PAD.t - PAD.b }
  const X = (i: number) => r1(n <= 1 ? plot.x + plot.w / 2 : plot.x + (i / (n - 1)) * plot.w)
  const Y = (v: number) => r1(plot.y + plot.h - ((v - lo) / (hi - lo)) * plot.h)
  const dasar = plot.y + plot.h

  // Hari tanpa data memutus garis, bukan dihubungkan lurus.
  const bentuk = seri.map((s) => {
    const potongan: Pt[][] = []
    let jalan: Pt[] = []
    const bawah: Pt[] = []
    let ujung: Pt | null = null
    for (let i = 0; i < n; i++) {
      const v = nilaiDi(s.m, i)
      if (v === null) {
        if (jalan.length) potongan.push(jalan)
        jalan = []
      } else {
        const p = { x: X(i), y: Y(v) }
        jalan.push(p)
        if (adaTarget && PUNYA_TARGET.includes(s.m.key) && v < target) bawah.push(p)
        ujung = p
      }
    }
    if (jalan.length) potongan.push(jalan)
    const panjang = potongan.filter((p) => p.length > 1)
    return {
      ...s,
      garis: panjang.map(garisHalus).join(""),
      bawah,
      sendiri: potongan.filter((p) => p.length === 1).map((p) => p[0]),
      ujung,
    }
  })

  // Hari yang tidak punya data di semua garis: ditandai pita arsir dari hari data terakhir sampai hari data berikutnya.
  const kosong = Array.from({ length: n }, (_, i) => seri.every(({ m }) => nilaiDi(m, i) === null))
  const celah: { dari: number; ke: number }[] = []
  for (let i = 0; i < n; ) {
    if (!kosong[i]) {
      i++
      continue
    }
    let j = i
    while (j + 1 < n && kosong[j + 1]) j++
    celah.push({ dari: i > 0 ? X(i - 1) : plot.x, ke: j < n - 1 ? X(j + 1) : plot.x + plot.w })
    i = j + 1
  }

  // Garis yang difokuskan digambar paling akhir (paling atas). Area klik dibalik: garis samar di atas, supaya bisa dipilih saat bertumpuk.
  const urut = [...bentuk].sort((a, b) => Number(a.m.key === activeKey) - Number(b.m.key === activeKey))
  const urutKlik = [...urut].reverse()

  const jarak = Math.max(1, Math.ceil(n / 6))
  const labelX = Array.from({ length: n }, (_, i) => i).filter((i) => (n - 1 - i) % jarak === 0)

  const idx = aktif !== null && aktif < n ? aktif : null
  const gerak = (e: React.PointerEvent<SVGSVGElement>) => {
    if (!n) return
    const r = e.currentTarget.getBoundingClientRect()
    const x = ((e.clientX - r.left) / r.width) * W
    setAktif(n <= 1 ? 0 : Math.min(n - 1, Math.max(0, Math.round(((x - plot.x) / plot.w) * (n - 1)))))
  }
  const tombol = (e: React.KeyboardEvent) => {
    if (!n) return
    if (e.key === "ArrowRight") setAktif((a) => (a === null ? 0 : Math.min(n - 1, a + 1)))
    else if (e.key === "ArrowLeft") setAktif((a) => (a === null ? n - 1 : Math.max(0, a - 1)))
    else if (e.key === "Home") setAktif(0)
    else if (e.key === "End") setAktif(n - 1)
    else if (e.key === "Escape") setAktif(null)
    else return
    e.preventDefault()
  }

  const durasi = kurangGerak ? 0 : 0.9
  const fadeCss = kurangGerak ? undefined : "opacity .25s ease"
  const yFokus = idx !== null && fokusM ? nilaiDi(fokusM, idx) : null
  const tooltipTop = yFokus === null ? plot.y + plot.h / 2 : Math.min(Math.max(Y(yFokus), 52), dasar - 40)

  return (
    <div
      className="flex h-full min-w-0 flex-col overflow-hidden"
      style={{ borderRadius: 16, background: "var(--card)", border: "1px solid var(--bd)", boxShadow: "var(--shadow)", color: "var(--tx)" }}
    >
      <div className="shrink-0 px-5 pt-[18px]">
        {title && <div className="text-[15px] font-semibold tracking-[-0.02em]">{title}</div>}
        {(caption || notice) && (
          <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-[12px]" style={{ color: "var(--tx3)" }}>
            {caption && <span title={status}>{caption}</span>}
            {notice && <span style={{ color: "#fbbf24" }}>{notice}</span>}
          </div>
        )}
      </div>

      <div className="flex shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-2 px-5 pt-3">
        <div role="group" aria-label={tabsLabel} className="inline-flex rounded-[10px] p-0.5" style={{ background: "var(--hv)" }}>
          {seri.map(({ m, warna }) => {
            const on = m.key === activeKey
            return (
              <button
                key={m.key}
                type="button"
                aria-pressed={on}
                onClick={() => onActiveChange(m.key)}
                className="flex items-center gap-1.5 rounded-[8px] px-2.5 py-1 text-[12px] font-medium outline-offset-1 transition-colors focus-visible:outline focus-visible:outline-2"
                style={on ? { background: "var(--card)", color: "var(--tx)", boxShadow: "0 1px 2px rgba(0,0,0,.1), 0 0 0 1px var(--bd)", outlineColor: warna } : { color: "var(--tx3)", outlineColor: warna }}
              >
                <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: warna, opacity: on ? 1 : 0.45 }} />
                {m.label}
                <span className="font-mono tabular-nums" style={{ color: on ? "var(--tx2)" : "var(--tx3)" }}>{m.summary}</span>
              </button>
            )
          })}
        </div>

        <div className="flex items-baseline gap-3 text-[12px]" style={{ color: "var(--tx3)" }}>
          <span className="flex items-baseline gap-1.5">
            <span>{t("prf.rata")}</span>
            <span className="font-mono text-[15px] font-semibold tabular-nums" style={{ color: rata === null ? "var(--tx3)" : "var(--tx)" }}>
              {rata === null ? "N/A" : fmt(fokusM, rata)}
            </span>
          </span>
          {terakhir !== null && (
            <span className="flex items-baseline gap-1.5">
              <span>{t("prf.terakhir")}</span>
              <span className="font-mono tabular-nums" style={{ color: "var(--tx2)" }}>{fmt(fokusM, terakhir)}</span>
            </span>
          )}
        </div>
      </div>

      <div className="relative min-h-0 flex-1 px-3 pb-3 pt-2">
        {semua.length === 0 ? (
          <div className="grid h-full place-items-center px-6 text-center text-[13px]" style={{ color: "var(--tx3)" }}>
            {fokusM?.emptyText ?? t("prf.tanpaData")}
          </div>
        ) : (
          <>
            <svg
              role="img"
              aria-label={t("prf.aria", { metrik: metrics.map((m) => m.label).join(" / "), periode: caption ?? "" })}
              viewBox={`0 0 ${W} ${H}`}
              className="h-full w-full touch-pan-y select-none rounded-md outline-offset-2 focus-visible:outline focus-visible:outline-2"
              style={{ outlineColor: fokusM ? warnaDari(fokusM) : undefined }}
              tabIndex={0}
              onKeyDown={tombol}
              onBlur={() => setAktif(null)}
              onPointerMove={gerak}
              onPointerLeave={() => setAktif(null)}
            >
              <defs>
                <pattern id={`${uid}-kosong`} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                  <line x1="0" y1="0" x2="0" y2="6" strokeWidth="2" style={{ stroke: "var(--bd)" }} />
                </pattern>
              </defs>

              {celah.map((c, i) => (
                <g key={`celah-${i}`} pointerEvents="none">
                  <rect x={c.dari} y={plot.y} width={Math.max(c.ke - c.dari, 0)} height={plot.h} fill={`url(#${uid}-kosong)`} opacity={0.7} />
                  {c.ke - c.dari >= 48 && (
                    <text
                      x={(c.dari + c.ke) / 2}
                      y={plot.y + plot.h / 2}
                      textAnchor="middle"
                      dominantBaseline="middle"
                      fontSize={9}
                      style={{ fill: "var(--tx3)", stroke: "var(--card)", strokeWidth: 3, paintOrder: "stroke" }}
                    >
                      {t("prf.celah")}
                    </text>
                  )}
                </g>
              ))}

              {ticks.map((v) => (
                <g key={v}>
                  <line x1={plot.x} x2={plot.x + plot.w} y1={Y(v)} y2={Y(v)} stroke="var(--grid)" strokeWidth={1} strokeDasharray="3 4" />
                  <text x={plot.x - 8} y={Y(v)} textAnchor="end" dominantBaseline="middle" fontSize={10} style={{ fill: "var(--tx3)" }} className="tabular-nums">
                    {nf(v, v % 1 ? 1 : 0)}%
                  </text>
                </g>
              ))}

              {adaTarget && target >= lo && target <= hi && (
                <g pointerEvents="none" style={{ opacity: PUNYA_TARGET.includes(activeKey) ? 1 : 0.25, transition: fadeCss }}>
                  <line x1={plot.x} x2={plot.x + plot.w} y1={Y(target)} y2={Y(target)} strokeWidth={1.2} strokeDasharray="5 4" strokeOpacity={0.6} style={{ stroke: "var(--tx2)" }} />
                  <text x={plot.x + plot.w + 9} y={Y(target)} dominantBaseline="middle" fontSize={9} style={{ fill: "var(--tx2)" }}>
                    {t("prf.target", { n: `${nf(target, 0)}%` })}
                  </text>
                </g>
              )}

              {labelX.map((i) => (
                <text
                  key={i}
                  x={X(i)}
                  y={H - 8}
                  textAnchor={i === 0 ? "start" : i === n - 1 ? "end" : "middle"}
                  fontSize={10}
                  style={{ fill: idx === i ? "var(--tx)" : "var(--tx3)" }}
                >
                  {labelDi(i)}
                </text>
              ))}

              {urut.map((s) => {
                const fokus = s.m.key === activeKey
                return (
                  <g key={s.m.key} style={{ opacity: fokus ? 1 : REDUP, transition: fadeCss }}>
                    {s.garis && (
                      <motion.path
                        d={s.garis}
                        fill="none"
                        stroke={s.warna}
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        pathLength={1}
                        strokeDasharray={1}
                        style={{ strokeWidth: fokus ? 2.5 : 1.75, transition: kurangGerak ? undefined : "stroke-width .25s ease" }}
                        initial={{ strokeDashoffset: kurangGerak ? 0 : 1 }}
                        animate={{ strokeDashoffset: 0 }}
                        transition={{ duration: durasi, ease: [0.65, 0, 0.35, 1] }}
                      />
                    )}
                    {s.bawah.map((p, i) => (
                      <circle key={`b-${i}`} cx={p.x} cy={p.y} r={3.2} fill={s.warna} style={{ stroke: "var(--card)", strokeWidth: 1.5 }} />
                    ))}
                    {s.sendiri.map((p, i) => (
                      <circle key={i} cx={p.x} cy={p.y} r={3} fill={s.warna} />
                    ))}
                  </g>
                )
              })}

              {/* Penanda garis bidik dan titik per garis saat kursor di atas grafik */}
              {idx !== null && (
                <g pointerEvents="none">
                  <line x1={X(idx)} x2={X(idx)} y1={plot.y - 4} y2={dasar} stroke="var(--tx)" strokeOpacity={0.25} strokeDasharray="3 3" />
                  {urut.map((s) => {
                    const v = nilaiDi(s.m, idx)
                    if (v === null) return null
                    return (
                      <circle
                        key={s.m.key}
                        cx={X(idx)}
                        cy={Y(v)}
                        r={s.m.key === activeKey ? 5 : 4}
                        strokeWidth={2.5}
                        style={{ fill: s.warna, stroke: "var(--card)", opacity: s.m.key === activeKey ? 1 : 0.5 }}
                      />
                    )
                  })}
                </g>
              )}

              {/* Titik akhir berdenyut, hanya untuk garis yang difokuskan */}
              {idx === null &&
                urut.map((s) => {
                  if (!s.ujung) return null
                  const fokus = s.m.key === activeKey
                  return (
                    <motion.g
                      key={`u-${s.m.key}`}
                      pointerEvents="none"
                      initial={{ opacity: kurangGerak ? 1 : 0 }}
                      animate={{ opacity: fokus ? 1 : REDUP }}
                      transition={{ delay: kurangGerak || siap ? 0 : durasi * 0.95, duration: 0.25 }}
                    >
                      {!kurangGerak && fokus && (
                        <motion.circle
                          cx={s.ujung.x}
                          cy={s.ujung.y}
                          r={6}
                          fill={s.warna}
                          style={{ transformBox: "fill-box", transformOrigin: "center", opacity: 0 }}
                          animate={{ scale: [1, 2.4], opacity: [0.35, 0] }}
                          transition={{ duration: 1.8, repeat: Infinity, ease: "easeOut", delay: durasi }}
                        />
                      )}
                      <circle cx={s.ujung.x} cy={s.ujung.y} r={6.5} style={{ fill: "var(--card)" }} />
                      <circle cx={s.ujung.x} cy={s.ujung.y} r={4} fill={s.warna} />
                    </motion.g>
                  )
                })}

              {/* Area klik: klik pada garis atau titik akhirnya memindahkan fokus (dan kartu KPI ikut berpindah) */}
              <g>
                {urutKlik.map((s) => (
                  <g key={`k-${s.m.key}`} style={{ cursor: s.m.key === activeKey ? "default" : "pointer" }} onClick={() => onActiveChange(s.m.key)}>
                    {s.garis && <path d={s.garis} fill="none" stroke="transparent" strokeWidth={16} strokeLinecap="round" pointerEvents="stroke" />}
                    {s.ujung && <circle cx={s.ujung.x} cy={s.ujung.y} r={11} fill="transparent" pointerEvents="all" />}
                  </g>
                ))}
              </g>
            </svg>

            {idx !== null && (
              <div
                className="pointer-events-none absolute z-10 w-[176px] rounded-[10px] border p-2.5 text-[12px]"
                style={{
                  left: `${(X(idx) / W) * 100}%`,
                  top: `${(tooltipTop / H) * 100}%`,
                  transform: `translate(${X(idx) / W > 0.6 ? "-108%" : "8%"}, -50%)`,
                  background: "var(--card)",
                  borderColor: "var(--bd2)",
                  boxShadow: "0 12px 30px -10px rgba(0,0,0,.35)",
                }}
              >
                <div className="text-[11.5px]" style={{ color: "var(--tx3)" }}>{labelDi(idx)}</div>
                {seri.map(({ m, warna }) => {
                  const v = nilaiDi(m, idx)
                  const on = m.key === activeKey
                  return (
                    <div key={m.key} className="mt-1 flex items-center justify-between gap-2" style={{ opacity: on ? 1 : 0.6 }}>
                      <span className={`flex min-w-0 items-center gap-1.5 ${on ? "font-semibold" : ""}`}>
                        <span className="h-2 w-2 shrink-0 rounded-[2px]" style={{ background: warna }} />
                        <span className="truncate">{m.label}</span>
                      </span>
                      <span className={`font-mono tabular-nums ${on ? "font-semibold" : ""}`} style={{ color: v === null ? "var(--tx3)" : undefined }}>
                        {v === null ? "N/A" : fmt(m, v)}
                      </span>
                    </div>
                  )
                })}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}

export default PerformanceTrend