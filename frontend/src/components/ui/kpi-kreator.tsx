"use client"

/**
 * Kartu KPI dan grafik utama bergaya "Creator Dashboard" (21st.dev).
 * Isi: kartu putih, angka besar yang menghitung naik, panah perubahan, garis kecil di pojok kanan bawah,
 * kartu bisa diklik, dan grafik besar yang berubah mengikuti kartu yang dipilih (garis halus, kursor bergaris, tooltip).
 * Ukuran huruf mengikuti skala aplikasi. Hanya tema terang. Semua angka datang dari props (data asli).
 */
import * as React from "react"

export type NadaKpi = "baik" | "buruk" | "netral"

const CSS = `
.kd{--card:#0f1524;--bd:rgba(255,255,255,.07);--bd2:rgba(255,255,255,.12);--tx:#e7ecf5;--tx2:rgba(231,236,245,.66);--tx3:rgba(231,236,245,.44);--hv:rgba(255,255,255,.05);--grid:rgba(255,255,255,.07);--good:#22c55e;--bad:#ef4444;--shadow:0 1px 2px rgba(0,0,0,.25)}
@keyframes kd-in{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
@keyframes kd-draw{from{stroke-dashoffset:1}to{stroke-dashoffset:0}}
@keyframes kd-ping{0%{transform:scale(1);opacity:.7}100%{transform:scale(2.6);opacity:0}}
.kd .kd-in{animation:kd-in .4s cubic-bezier(.2,.8,.2,1) both}
.kd .kd-ping{animation:kd-ping 1.6s cubic-bezier(0,0,.2,1) infinite}
@media (prefers-reduced-motion: reduce){.kd *{animation-duration:1ms!important;transition-duration:1ms!important}}
`

function useTween(target: number, ms = 650) {
  const [v, setV] = React.useState(0)
  const from = React.useRef(0)
  React.useEffect(() => {
    const start = performance.now()
    const a = from.current
    let raf = 0
    const f = (t: number) => {
      const p = Math.min(1, (t - start) / ms)
      const e = 1 - Math.pow(1 - p, 3)
      const cur = a + (target - a) * e
      setV(cur)
      from.current = cur
      if (p < 1) raf = requestAnimationFrame(f)
    }
    raf = requestAnimationFrame(f)
    return () => cancelAnimationFrame(raf)
  }, [target, ms])
  return v
}

/** Pembungkus: memasang variabel warna dan animasi. Bungkus semua kartu dan grafik dengan ini. */
export function RuangKpi({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <div className={"kd " + (className ?? "")} style={{ color: "var(--tx)" }}>
      <style>{CSS}</style>
      {children}
    </div>
  )
}

type Titik = number | null

/** Pecah deret menjadi potongan tanpa nilai kosong, lalu buat garis halus. */
function buatGaris(vals: Titik[], X: (i: number) => number, Y: (v: number) => number) {
  const ruas: [number, number][][] = []
  let cur: [number, number][] = []
  vals.forEach((v, i) => {
    if (v === null) {
      if (cur.length) ruas.push(cur)
      cur = []
    } else cur.push([X(i), Y(v)])
  })
  if (cur.length) ruas.push(cur)
  return ruas.map((p) => {
    let d = `M${p[0][0].toFixed(1)},${p[0][1].toFixed(1)}`
    for (let i = 1; i < p.length; i++) {
      const [x0, y0] = p[i - 1]
      const [x1, y1] = p[i]
      const cx = (x0 + x1) / 2
      d += ` C${cx.toFixed(1)},${y0.toFixed(1)} ${cx.toFixed(1)},${y1.toFixed(1)} ${x1.toFixed(1)},${y1.toFixed(1)}`
    }
    return { d, awal: p[0], akhir: p[p.length - 1], banyak: p.length }
  })
}

/* ------------------------------------------------------------------ garis kecil */
function Spark({ data, w, h, color }: { data: Titik[]; w: number; h: number; color: string }) {
  const id = React.useId().replace(/[^a-zA-Z0-9]/g, "")
  const ada = data.filter((v): v is number => v !== null)
  if (ada.length < 2) return null
  const mn = Math.min(...ada)
  const mx = Math.max(...ada)
  const span = mx - mn || 1
  const X = (i: number) => (i / (data.length - 1)) * w
  const Y = (v: number) => (mx === mn ? h / 2 : h - 4 - ((v - mn) / span) * (h - 8))
  const ruas = buatGaris(data, X, Y)
  return (
    <svg width={w} height={h} className="overflow-visible">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" style={{ stopColor: color, stopOpacity: 0.28 }} />
          <stop offset="1" style={{ stopColor: color, stopOpacity: 0 }} />
        </linearGradient>
      </defs>
      {ruas.map((r, k) => (
        <g key={k}>
          {r.banyak > 1 && <path d={`${r.d} L${r.akhir[0]},${h} L${r.awal[0]},${h}Z`} fill={`url(#${id})`} />}
          <path d={r.d} fill="none" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" style={{ stroke: color }} />
        </g>
      ))}
    </svg>
  )
}

/* ------------------------------------------------------------------ kartu */
export interface KartuRingkasProps {
  label: string
  /** null = belum ada data (tampil "N/A"). */
  value: number | null
  decimals?: number
  /** Teks setelah angka, mis. "%". */
  suffix?: string
  /** Deret harian untuk garis kecil (lama ke baru). */
  spark?: Titik[] | null
  deltaText?: string
  trend?: "up" | "down" | "none"
  tone?: NadaKpi
  caption?: string
  /** Alasan bila tidak ada data (jadi tooltip). */
  reason?: string
  /** Kosongkan onClick bila kartu hanya menampilkan angka (tidak memilih grafik): kartu menjadi statis, bukan tombol. */
  active?: boolean
  onClick?: () => void
  accent: string
  delay?: number
  locale: string
}

export function KartuRingkas({ label, value, decimals = 0, suffix = "", spark, deltaText, trend = "none", tone = "netral", caption, reason, active, onClick, accent, delay = 0, locale }: KartuRingkasProps) {
  const v = useTween(value ?? 0)
  const warna = tone === "baik" ? "var(--good)" : tone === "buruk" ? "var(--bad)" : "var(--tx3)"
  const teks = value === null ? "N/A" : v.toLocaleString(locale, { minimumFractionDigits: decimals, maximumFractionDigits: decimals }) + suffix
  const dasar = "kd-in group relative h-full min-h-[116px] w-full overflow-hidden rounded-[14px] border p-4 text-left transition-all"
  const Tag = (onClick ? "button" : "div") as "button"
  const sifat = onClick ? { type: "button" as const, onClick, "aria-pressed": !!active } : {}
  return (
    <Tag
      {...sifat}
      title={reason}
      className={onClick ? `${dasar} outline-none hover:-translate-y-px focus-visible:ring-2` : `${dasar} cursor-default`}
      style={{
        animationDelay: `${delay}ms`,
        background: "var(--card)",
        borderColor: active ? `color-mix(in srgb, ${accent} 55%, transparent)` : "var(--bd)",
        boxShadow: active ? `0 0 0 3px color-mix(in srgb, ${accent} 16%, transparent), var(--shadow)` : "var(--shadow)",
      }}
    >
      <div className="flex items-center justify-between">
        <span className="text-[12px] font-medium" style={{ color: "var(--tx2)" }}>{label}</span>
        {active && <span className="h-1.5 w-1.5 rounded-full" style={{ background: accent }} />}
      </div>
      <div className="mt-1 font-mono text-[24px] font-semibold leading-tight tracking-[-0.04em] tabular-nums" style={{ color: value === null ? "var(--tx3)" : undefined }}>{teks}</div>
      {deltaText ? (
        <div className="mt-1 flex items-center gap-1 font-mono text-[12px] font-medium tabular-nums" style={{ color: warna }}>
          {trend !== "none" && (
            <svg width="9" height="9" viewBox="0 0 10 10" style={{ transform: trend === "down" ? "rotate(180deg)" : undefined }}>
              <path d="M5 1l4 6H1z" fill="currentColor" />
            </svg>
          )}
          {deltaText}
        </div>
      ) : null}
      {caption && <div className="mt-0.5 text-[11.5px]" style={{ color: "var(--tx3)" }}>{caption}</div>}
      {spark && (
        <div className="pointer-events-none absolute bottom-0 right-0 hidden opacity-70 transition-opacity group-hover:opacity-100 sm:block">
          <Spark data={spark} w={84} h={32} color={accent} />
        </div>
      )}
    </Tag>
  )
}

/* ------------------------------------------------------------------ grafik utama */
export interface GrafikKpiProps {
  judul: string
  sub: string
  /** Satu titik per hari. value null = hari tanpa data (garis putus). */
  titik: { label: string; value: number | null }[] | null
  accent: string
  /** true = sumbu Y mengikuti rentang data (untuk persen); false = mulai dari 0 (untuk jumlah mesin). */
  persen: boolean
  formatNilai: (v: number) => string
  /** Peringatan di kanan atas, mis. "Data lama". */
  peringatan?: string
  /** Teks kecil di kanan atas, mis. "Data terakhir ...". */
  status?: string
  /** Pesan bila grafik tidak bisa digambar. */
  kosong: string
}

export function GrafikKpi({ judul, sub, titik, accent, persen, formatNilai, peringatan, status, kosong }: GrafikKpiProps) {
  const wrap = React.useRef<HTMLDivElement | null>(null)
  const [W, setW] = React.useState(700)
  const [hi, setHi] = React.useState(-1)
  const gid = "kd-g" + React.useId().replace(/[^a-zA-Z0-9]/g, "")
  React.useEffect(() => {
    const el = wrap.current
    if (!el) return
    const ro = new ResizeObserver(() => setW(Math.max(240, el.getBoundingClientRect().width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const nilai = (titik ?? []).map((p) => p.value)
  const ada = nilai.filter((v): v is number => v !== null)
  const bisa = !!titik && titik.length >= 2 && ada.length >= 1

  const H = 240, pl = 44, pr = 16, pt = 16, pb = 28
  const iw = Math.max(10, W - pl - pr), ih = H - pt - pb
  let lo = 0, hi_ = 4
  if (bisa) {
    const mn = Math.min(...ada), mx = Math.max(...ada)
    if (persen) {
      lo = Math.max(0, Math.floor(mn - 2))
      hi_ = Math.min(100, Math.ceil(mx + 2))
      if (hi_ - lo < 4) hi_ = Math.min(100, lo + 4)
      if (hi_ - lo < 4) lo = Math.max(0, hi_ - 4)
    } else {
      lo = 0
      hi_ = Math.max(4, Math.ceil(mx / 4) * 4)
    }
  }
  const n = titik?.length ?? 0
  const X = (i: number) => pl + (n <= 1 ? iw / 2 : (i / (n - 1)) * iw)
  const Y = (v: number) => pt + ih - ((v - lo) / (hi_ - lo || 1)) * ih
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => lo + t * (hi_ - lo))
  const ruas = bisa ? buatGaris(nilai, X, Y) : []
  const xTicks = Math.min(W < 520 ? 3 : 7, n)
  const iAkhir = (() => {
    for (let i = nilai.length - 1; i >= 0; i--) if (nilai[i] !== null) return i
    return -1
  })()

  const onMove = (e: React.PointerEvent) => {
    const r = (e.currentTarget as SVGElement).getBoundingClientRect()
    const i = Math.round(((e.clientX - r.left - pl) / iw) * (n - 1))
    setHi(Math.max(0, Math.min(n - 1, i)))
  }

  return (
    <div className="min-w-0 overflow-hidden rounded-[16px] border" style={{ background: "var(--card)", borderColor: "var(--bd)", boxShadow: "var(--shadow)" }}>
      <div className="flex flex-wrap items-start gap-x-3 gap-y-1 px-5 pt-4">
        <div className="mr-auto min-w-0">
          <div className="text-[13px] font-semibold">{judul}</div>
          <div className="text-[12px]" style={{ color: "var(--tx3)" }}>{sub}</div>
        </div>
        <div className="flex flex-col items-start text-[12px]">
          {peringatan && <span className="font-medium text-amber-400">{peringatan}</span>}
          {status && <span style={{ color: "var(--tx3)" }}>{status}</span>}
        </div>
      </div>
      <div ref={wrap} className="relative px-1 pb-2">
        {!bisa ? (
          <div className="grid place-items-center px-6 text-center text-[13px]" style={{ height: H, color: "var(--tx3)" }}>{kosong}</div>
        ) : (
          <>
            <svg width={W} height={H} className="block touch-none select-none" onPointerMove={onMove} onPointerLeave={() => setHi(-1)}>
              <defs>
                <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" style={{ stopColor: accent, stopOpacity: 0.3 }} />
                  <stop offset="1" style={{ stopColor: accent, stopOpacity: 0 }} />
                </linearGradient>
              </defs>
              {ticks.map((t, i) => (
                <g key={i}>
                  <line x1={pl} x2={W - pr} y1={Y(t)} y2={Y(t)} style={{ stroke: "var(--grid)" }} strokeDasharray={i ? "2 4" : undefined} />
                  <text x={pl - 8} y={Y(t) + 3.5} textAnchor="end" fontSize="11" style={{ fill: "var(--tx3)" }} className="tabular-nums">
                    {persen ? `${Math.round(t)}%` : Math.round(t)}
                  </text>
                </g>
              ))}
              {Array.from({ length: xTicks }, (_, k) => {
                const i = Math.round((k / Math.max(1, xTicks - 1)) * (n - 1))
                return (
                  <text key={k} x={X(i)} y={H - 8} textAnchor={k === 0 ? "start" : k === xTicks - 1 ? "end" : "middle"} fontSize="11" style={{ fill: "var(--tx3)" }}>
                    {titik![i].label}
                  </text>
                )
              })}
              <g key={gid + nilai.join(",")}>
                {ruas.map((r, k) => (
                  <g key={k}>
                    {r.banyak > 1 && <path d={`${r.d} L${r.akhir[0]},${pt + ih} L${r.awal[0]},${pt + ih}Z`} fill={`url(#${gid})`} className="kd-in" />}
                    <path d={r.d} fill="none" strokeWidth="2.2" strokeLinecap="round" pathLength={1} strokeDasharray="1" style={{ stroke: accent, animation: "kd-draw .9s cubic-bezier(.3,.7,.2,1) both" }} />
                  </g>
                ))}
                {iAkhir >= 0 && (
                  <>
                    <circle cx={X(iAkhir)} cy={Y(nilai[iAkhir] as number)} r="4" style={{ fill: accent }} />
                    <circle cx={X(iAkhir)} cy={Y(nilai[iAkhir] as number)} r="4" className="kd-ping" style={{ fill: accent, transformOrigin: `${X(iAkhir)}px ${Y(nilai[iAkhir] as number)}px` }} />
                  </>
                )}
              </g>
              {hi >= 0 && (
                <g>
                  <line x1={X(hi)} x2={X(hi)} y1={pt} y2={pt + ih} style={{ stroke: "var(--bd2)" }} />
                  {nilai[hi] !== null && <circle cx={X(hi)} cy={Y(nilai[hi] as number)} r="5" strokeWidth="2.5" style={{ fill: "var(--card)", stroke: accent }} />}
                </g>
              )}
            </svg>
            {hi >= 0 && (() => {
              const flip = X(hi) > W - 170
              return (
                <div className="pointer-events-none absolute top-3 w-[150px] rounded-[10px] border p-2.5 text-[12px]" style={{ left: flip ? X(hi) - 162 : X(hi) + 12, background: "var(--card)", borderColor: "var(--bd2)", boxShadow: "0 12px 30px -10px rgba(0,0,0,.35)" }}>
                  <div className="text-[11.5px]" style={{ color: "var(--tx3)" }}>{titik![hi].label}</div>
                  <div className="mt-1 flex items-center gap-1.5 font-semibold tabular-nums">
                    <span className="h-2 w-2 rounded-full" style={{ background: accent }} />
                    {nilai[hi] === null ? "N/A" : formatNilai(nilai[hi] as number)}
                  </div>
                </div>
              )
            })()}
          </>
        )}
      </div>
    </div>
  )
}