"use client"

/**
 * Kartu KPI persegi panjang dengan glow, grafik garis, titik puncak, dan angka yang menghitung naik.
 * Diadaptasi dari "Peak Chart" (Louis Studios): elemen dan gaya sama, tetapi bentuk persegi panjang,
 * ukuran huruf mengikuti skala aplikasi (12px, 13px, 16px), dan warna diturunkan dari satu warna aksen
 * (biru, hijau, oranye, merah, dst. yang sudah dipakai di dasbor). Semua ukuran dalam piksel CSS.
 */
import * as React from "react"
import { ChevronDown, Check } from "lucide-react"

export type NadaKpi = "baik" | "buruk" | "netral"

export interface KartuKpiProps {
  /** Judul kartu, di kiri atas. */
  title: string
  /** Angka utama. null = belum ada data (ditampilkan sebagai "N/A"). Angka menghitung naik dari nol saat kartu muncul. */
  value: number | null
  /** Teks setelah angka, misalnya "%". */
  valueSuffix?: string
  /** Jumlah angka desimal. */
  decimals?: number
  /** Deret nilai untuk garis (lama ke baru). Titik terakhir adalah nilai sekarang. Kurang dari 2 titik = tanpa garis. */
  data?: Array<number | null> | null
  /** Label tiap titik untuk keterangan saat kursor di atas grafik (mis. tanggal). */
  labels?: string[]
  /** Perubahan, mis. "+17,8 poin". Kosong = tidak ditampilkan. */
  deltaText?: string
  /** Arah panah. */
  trend?: "up" | "down" | "none"
  /** Warna panah dan teks perubahan: baik (hijau), buruk (merah), netral (abu-abu). */
  tone?: NadaKpi
  /** Keterangan di bawah perubahan, mis. "dibanding periode sebelumnya". */
  caption?: string
  /** Baris status kecil di kiri bawah, mis. "Data terakhir 28 Okt, 22.50". */
  statusText?: string
  /** Titik status berwarna kuning bila data usang. */
  stale?: boolean
  /** Alasan bila tidak ada data (jadi tooltip di baris keterangan). */
  reason?: string
  /** Warna aksen kartu (hex). Glow, garis, grid, dan titik diturunkan dari sini. */
  accent?: string
  /** Pilihan periode (pil kanan atas). Kosongkan untuk menyembunyikan pil. */
  periods?: { value: string; label: string }[]
  period?: string
  onPeriodChange?: (value: string) => void
  /** Format angka untuk keterangan saat kursor di atas grafik. */
  formatValue?: (v: number) => string
  /** Locale untuk format angka utama. */
  locale?: string
  /** Tinggi kartu (px). Lebar mengikuti wadah. */
  height?: number
  className?: string
}

/* ---------- ukuran (px) ---------- */
const CR = 16 // radius sudut
const PAD = 16
const CHART_TOP = 56
const CHART_BOTTOM_GAP = 24
const CHART_RIGHT_GAP = 20
const LINE_W = 2.4
const DOT_R = 4.6
const NAVY = [2, 8, 23] as const // hsl(222.2 84% 4.9%) = warna --foreground dasbor
const GRAIN = 1.4

/* ---------- waktu (detik) ---------- */
const T_GRID = 0.8
const T_DRAW0 = 0.2
const T_DRAW = 1.5
const T_NUM0 = 0.3
const T_NUM = 1.2
const T_ARROW = 1.4
const T_REST = 2.2
const T_MORPH = 0.7

/* ---------- matematika ---------- */
const clamp01 = (x: number) => (x < 0 ? 0 : x > 1 ? 1 : x)
const smooth = (x: number) => {
  const t = clamp01(x)
  return t * t * (3 - 2 * t)
}
const easeInOut = (x: number) => {
  const t = clamp01(x)
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2
}
const easeOut = (x: number) => 1 - Math.pow(1 - clamp01(x), 3)
const backOut = (x: number) => {
  const t = clamp01(x)
  const c = 1.9
  return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2)
}
function erf(x: number) {
  const s = x < 0 ? -1 : 1
  const a = Math.abs(x)
  const t = 1 / (1 + 0.3275911 * a)
  const y = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-a * a)
  return s * y
}
const phi = (x: number) => 0.5 * (1 + erf(x / Math.SQRT2))
function rng(seed: number) {
  let s = seed >>> 0
  return () => {
    s = (s + 0x6d2b79f5) >>> 0
    let t = s
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

type RGB = readonly [number, number, number]
function rgbOf(color: string): RGB {
  const c = color.trim()
  const hex = /^#([0-9a-f]{6}|[0-9a-f]{3})(?![0-9a-f])/i.exec(c)
  if (hex) {
    const h = hex[1].length === 3 ? hex[1].split("").map((d) => d + d).join("") : hex[1]
    return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)]
  }
  return [180, 242, 78]
}
const mix = (a: RGB, b: RGB, t: number): RGB => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]
const css = (c: RGB, a = 1) => `rgba(${Math.round(c[0])},${Math.round(c[1])},${Math.round(c[2])},${a.toFixed(4)})`
const WHITE: RGB = [255, 255, 255]

/** Palet turunan dari satu warna aksen. */
function palet(accent: string) {
  const a = rgbOf(accent)
  return {
    fill: mix(a, [0, 0, 0], 0.3),
    haze: mix(a, WHITE, 0.2),
    rim1: mix(a, [0, 0, 0], 0.1),
    rim2: mix(a, WHITE, 0.2),
    rim3: mix(a, WHITE, 0.82),
    line: mix(a, WHITE, 0.42),
    dotTop: a,
    dotMid: mix(a, WHITE, 0.5),
    dotBottom: mix(a, WHITE, 0.86),
    glow: a,
    pulse: mix(a, WHITE, 0.45),
    grid: mix(a, WHITE, 0.3),
    soft: mix(a, WHITE, 0.7), // warna teks aksen
  }
}
type Palet = ReturnType<typeof palet>

/** Jarak bertanda ke sudut membulat (px), negatif di dalam. */
function sdf(x: number, y: number, w: number, h: number, r: number) {
  const qx = Math.abs(x - w / 2) - (w / 2 - r)
  const qy = Math.abs(y - h / 2) - (h / 2 - r)
  const ox = Math.max(qx, 0)
  const oy = Math.max(qy, 0)
  return Math.sqrt(ox * ox + oy * oy) + Math.min(Math.max(qx, qy), 0) - r
}

function makeCanvas(w: number, h: number) {
  const c = document.createElement("canvas")
  c.width = Math.max(1, Math.round(w))
  c.height = Math.max(1, Math.round(h))
  return c
}

/* ---------- lapisan statis ---------- */

/** Medan cahaya kartu: dasar aksen, bayangan gelap yang memahat bagian tengah, lalu tiga cincin cahaya dari tepi bawah. Dikembalikan dua versi (diam dan lebih terang untuk "napas"). */
function buildField(w: number, h: number, dpr: number, p: Palet, seed: number) {
  const pw = Math.max(1, Math.round(w * dpr))
  const ph = Math.max(1, Math.round(h * dpr))
  const rest = makeCanvas(pw, ph)
  const lift = makeCanvas(pw, ph)
  const c1 = rest.getContext("2d")!
  const c2 = lift.getContext("2d")!
  const i1 = c1.createImageData(pw, ph)
  const i2 = c2.createImageData(pw, ph)
  const d1 = i1.data
  const d2 = i2.data
  const rand = rng(seed)
  // bentuk: [cx, cy, sx, sy] dalam pecahan lebar/tinggi kartu
  const shades = [
    { cx: 0.42, cy: 0.5, sx: 0.7, sy: 0.9, rgb: NAVY, a: 1 },
    { cx: 0.1, cy: 0.12, sx: 0.46, sy: 0.55, rgb: NAVY, a: 0.9 },
    { cx: 0.5, cy: 1.2, sx: 0.8, sy: 0.3, rgb: [0, 4, 14] as RGB, a: 1 },
    { cx: 0.98, cy: -0.05, sx: 0.28, sy: 0.4, rgb: p.haze, a: 0.3 },
  ].map((o) => ({ ...o, isx: 1 / o.sx, isy: 1 / o.sy }))
  // cincin: dorongan ke atas (px), jarak ke tepi (px), kelembutan (px)
  const rims = [
    { off: h * 0.2, sp: -h * 0.08, sg: h * 0.14, rgb: p.rim1, a: 0.8 },
    { off: h * 0.1, sp: -h * 0.04, sg: h * 0.08, rgb: p.rim2, a: 0.8 },
    { off: h * 0.045, sp: -h * 0.02, sg: h * 0.045, rgb: p.rim3, a: 0.55 },
  ]
  const lift2 = 1.4
  for (let j = 0; j < ph; j++) {
    const y = (j + 0.5) / dpr
    const v = y / h
    for (let i = 0; i < pw; i++) {
      const x = (i + 0.5) / dpr
      const u = x / w
      let r = p.fill[0], g = p.fill[1], b = p.fill[2]
      for (const o of shades) {
        const du = (u - o.cx) * o.isx
        const dv = (v - o.cy) * o.isy
        const m = o.a * Math.exp(-0.5 * (du * du + dv * dv))
        r += m * (o.rgb[0] - r); g += m * (o.rgb[1] - g); b += m * (o.rgb[2] - b)
      }
      let r2 = r, g2 = g, b2 = b
      for (const o of rims) {
        const ys = y + o.off
        const dx = Math.min(x, w - x)
        const dy = Math.min(ys, h - ys)
        const ratio = Math.min(1, phi((-sdf(x, ys, w, h, CR) - o.sp) / o.sg) / Math.max(1e-9, phi((Math.min(dx, dy) - o.sp) / o.sg)))
        const k = 1 - phi((dx - o.sp) / o.sg) * phi((dy - o.sp) / o.sg) * ratio
        const m = o.a * k
        r += m * (o.rgb[0] - r); g += m * (o.rgb[1] - g); b += m * (o.rgb[2] - b)
        const m2 = Math.min(1, m * lift2)
        r2 += m2 * (o.rgb[0] - r2); g2 += m2 * (o.rgb[1] - g2); b2 += m2 * (o.rgb[2] - b2)
      }
      const n = (rand() + rand() + rand() - 1.5) * 2 * GRAIN
      const q = (j * pw + i) * 4
      d1[q] = r + n; d1[q + 1] = g + n; d1[q + 2] = b + n; d1[q + 3] = 255
      d2[q] = r2 + n; d2[q + 1] = g2 + n; d2[q + 2] = b2 + n; d2[q + 3] = 255
    }
  }
  c1.putImageData(i1, 0, 0)
  c2.putImageData(i2, 0, 0)
  return { rest, lift }
}

/** Grid tipis yang memudar ke atas dan ke samping, hanya di area grafik. */
function buildGrid(w: number, h: number, dpr: number, p: Palet, box: { x0: number; x1: number; top: number; bottom: number }) {
  const c = makeCanvas(w * dpr, h * dpr)
  const ctx = c.getContext("2d")!
  ctx.scale(dpr, dpr)
  const step = 20
  ctx.strokeStyle = css(p.grid, 1)
  ctx.lineWidth = 1
  ctx.beginPath()
  const gx0 = box.x0 - 40
  for (let x = gx0 - (gx0 % step); x <= w; x += step) { ctx.moveTo(x + 0.5, box.top - 8); ctx.lineTo(x + 0.5, h) }
  for (let y = h - 6; y >= box.top - 8; y -= step) { ctx.moveTo(gx0, y + 0.5); ctx.lineTo(w, y + 0.5) }
  ctx.stroke()
  // topeng alfa: tinggi di bawah grafik, memudar ke atas dan ke kiri
  const mw = 64, mh = 40
  const m = makeCanvas(mw, mh)
  const mc = m.getContext("2d")!
  const img = mc.createImageData(mw, mh)
  const cx = (box.x0 + box.x1) / 2
  for (let j = 0; j < mh; j++) {
    const y = ((j + 0.5) / mh) * h
    const my = smooth((y - box.top) / (box.bottom - box.top + 10))
    for (let i = 0; i < mw; i++) {
      const x = ((i + 0.5) / mw) * w
      const mx = Math.exp(-0.5 * Math.pow((x - cx) / ((box.x1 - box.x0) * 0.55), 2))
      img.data[(j * mw + i) * 4 + 3] = Math.round(255 * 0.2 * mx * my)
    }
  }
  mc.putImageData(img, 0, 0)
  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.globalCompositeOperation = "destination-in"
  ctx.imageSmoothingEnabled = true
  ctx.drawImage(m, 0, 0, c.width, c.height)
  return c
}

/* ---------- kurva ---------- */

type Curve = { ys: Float32Array; lastX: number; lo: number; hi: number; n: number }

/** Kubik monoton (Steffen) lewat titik berjarak sama, dicuplik tiap piksel. Tidak pernah melampaui data, jadi titik tertinggi tetap puncak kurva. */
function buildCurve(data: number[], w: number, box: { x0: number; x1: number; top: number; bottom: number }): Curve {
  const vals = data.length >= 2 ? data : data.length === 1 ? [data[0], data[0]] : [0, 0]
  const n = vals.length
  let lo = Infinity, hi = -Infinity
  for (const v of vals) { if (v < lo) lo = v; if (v > hi) hi = v }
  const span = hi - lo || 1
  const yv = vals.map((v) => (hi === lo ? (box.top + box.bottom) / 2 : box.top + (1 - (v - lo) / span) * (box.bottom - box.top)))
  const h = (box.x1 - box.x0) / (n - 1)
  const sl: number[] = []
  for (let i = 0; i < n - 1; i++) sl.push((yv[i + 1] - yv[i]) / h)
  const m: number[] = [sl[0]]
  for (let i = 1; i < n - 1; i++) {
    const a = sl[i - 1], b = sl[i]
    m.push((Math.sign(a) + Math.sign(b)) * Math.min(Math.abs(a), Math.abs(b), 0.25 * Math.abs(a + b)))
  }
  m.push(sl[n - 2])
  const size = Math.ceil(w) + 1
  const ys = new Float32Array(size + 1)
  for (let x = 0; x <= size; x++) {
    let y: number
    if (x <= box.x0) y = yv[0]
    else if (x >= box.x1) y = yv[n - 1]
    else {
      const t = (x - box.x0) / h
      const i = Math.min(n - 2, Math.floor(t))
      const f = t - i
      const f2 = f * f, f3 = f2 * f
      y = (2 * f3 - 3 * f2 + 1) * yv[i] + (f3 - 2 * f2 + f) * h * m[i] + (-2 * f3 + 3 * f2) * yv[i + 1] + (f3 - f2) * h * m[i + 1]
    }
    ys[x] = y
  }
  return { ys, lastX: box.x1, lo, hi, n }
}
function curveY(ys: Float32Array, x: number) {
  const xc = Math.max(0, Math.min(ys.length - 2, x))
  const i = Math.floor(xc)
  const f = xc - i
  return ys[i] * (1 - f) + ys[i + 1] * f
}

/* ---------- garis waktu ---------- */

type Frame = { grid: number; draw: number; dotS: number; dotA: number; num: number; numA: number; numY: number; arrow: number; arrowA: number; breath: number }
function frameAt(t: number): Frame {
  return {
    grid: smooth(t / T_GRID),
    draw: easeInOut((t - T_DRAW0) / T_DRAW),
    dotS: backOut((t - T_DRAW0) / 0.4),
    dotA: smooth((t - T_DRAW0) / 0.2),
    num: easeOut((t - T_NUM0) / T_NUM),
    numA: smooth((t - T_NUM0) / 0.45),
    numY: 1 - easeOut((t - T_NUM0) / 0.7),
    arrow: backOut((t - T_ARROW) / 0.45),
    arrowA: smooth((t - T_ARROW) / 0.18),
    breath: t > T_REST ? 0.55 * Math.pow(Math.sin((Math.PI * (t - T_REST)) / 7), 2) : 0,
  }
}

const TONE: Record<NadaKpi, string> = { baik: "#4ade80", buruk: "#ef4444", netral: "#94a3b8" }

/* ---------- komponen ---------- */

export function KartuKpi({
  title,
  value,
  valueSuffix = "",
  decimals = 0,
  data,
  labels,
  deltaText,
  trend = "none",
  tone = "netral",
  caption,
  statusText,
  stale = false,
  reason,
  accent = "#b4f24e",
  periods,
  period,
  onPeriodChange,
  formatValue,
  locale = "id-ID",
  height = 152,
  className,
}: KartuKpiProps) {
  const ada = value !== null
  const garis = React.useMemo(() => (data ?? []).map((v, i) => ({ v, l: labels?.[i] })).filter((p): p is { v: number; l: string | undefined } => typeof p.v === "number"), [data, labels])
  const adaGaris = ada && garis.length >= 2
  const warna = ada ? accent : "#94a3b8" // tanpa data: glow abu-abu
  const pal = React.useMemo(() => palet(warna), [warna])

  const [open, setOpen] = React.useState(false)
  const [lebar, setLebar] = React.useState(0)
  const rootRef = React.useRef<HTMLDivElement>(null)
  const canvasRef = React.useRef<HTMLCanvasElement>(null)
  const digitsRef = React.useRef<HTMLSpanElement>(null)
  const numRef = React.useRef<HTMLDivElement>(null)
  const arrowRef = React.useRef<SVGSVGElement>(null)
  const readRef = React.useRef<HTMLDivElement>(null)
  const readValRef = React.useRef<HTMLSpanElement>(null)
  const readLabRef = React.useRef<HTMLSpanElement>(null)
  const pillRef = React.useRef<HTMLButtonElement>(null)
  const menuRef = React.useRef<HTMLDivElement>(null)

  const nilaiAkhir = value ?? 0
  const fmtAngka = (n: number) => n.toLocaleString(locale, { minimumFractionDigits: decimals, maximumFractionDigits: decimals })

  const live = React.useRef({
    curve: null as Curve | null,
    from: null as Curve | null,
    morph: 1,
    labels: garis.map((p) => p.l),
    value: nilaiAkhir,
    shown: 0,
    valueFrom: 0,
    valueT: 1,
    hover: null as number | null,
    hoverX: 0,
    hoverMix: 0,
    fmt: formatValue,
    suffix: valueSuffix,
    decimals,
    locale,
    kick: () => {},
  })
  const L = live.current
  L.labels = garis.map((p) => p.l)
  L.fmt = formatValue
  L.suffix = valueSuffix
  L.decimals = decimals
  L.locale = locale

  // ukuran wadah (lebar mengikuti grid, tinggi tetap)
  React.useEffect(() => {
    const el = rootRef.current
    if (!el) return
    let timer = 0
    const ro = new ResizeObserver(([e]) => {
      const w = Math.round(e.contentRect.width)
      window.clearTimeout(timer)
      timer = window.setTimeout(() => setLebar((p) => (Math.abs(p - w) >= 2 ? w : p)), lebar === 0 ? 0 : 120)
    })
    ro.observe(el)
    setLebar(Math.round(el.getBoundingClientRect().width))
    return () => { ro.disconnect(); window.clearTimeout(timer) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const box = React.useMemo(() => {
    const x0 = Math.max(lebar * 0.46, 150)
    return { x0, x1: Math.max(x0 + 40, lebar - CHART_RIGHT_GAP), top: CHART_TOP, bottom: height - CHART_BOTTOM_GAP }
  }, [lebar, height])

  // perubahan data -> garis berubah bentuk perlahan
  const kunci = garis.map((p) => p.v).join(",") + "|" + Math.round(box.x0) + "|" + Math.round(box.x1)
  const pertama = React.useRef(true)
  React.useEffect(() => {
    if (!lebar) return
    const next = adaGaris ? buildCurve(garis.map((p) => p.v), lebar, box) : null
    if (pertama.current || !L.curve || !next) {
      pertama.current = false
      L.curve = next
      L.from = null
      L.morph = 1
      L.kick()
      return
    }
    const t = easeInOut(L.morph)
    if (L.from && L.morph < 1) {
      const ys = new Float32Array(next.ys.length)
      for (let x = 0; x < ys.length; x++) ys[x] = L.from.ys[x] + (L.curve.ys[x] - L.from.ys[x]) * t
      L.from = { ...L.curve, ys }
    } else L.from = L.curve
    L.curve = next
    L.morph = 0
    L.kick()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kunci, lebar, adaGaris])

  // angka utama berubah -> dihitung ulang dengan animasi
  React.useEffect(() => {
    if (L.value === nilaiAkhir) return
    L.valueFrom = L.shown
    L.value = nilaiAkhir
    L.valueT = 0
    L.kick()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nilaiAkhir])

  // loop gambar
  React.useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || !lebar) return
    const ctx = canvas.getContext("2d")
    if (!ctx) return
    const reduce = typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches
    const dpr = Math.min(2, Math.max(1, window.devicePixelRatio || 1))
    const W = lebar
    const H = height
    canvas.width = Math.round(W * dpr)
    canvas.height = Math.round(H * dpr)
    canvas.style.width = `${W}px`
    canvas.style.height = `${H}px`
    const { rest: field, lift: bright } = buildField(W, H, dpr, pal, 11)
    const grid = buildGrid(W, H, dpr, pal, box)
    const tLand = T_DRAW0 + T_DRAW * 0.999

    let clock = reduce ? T_REST + 0.01 : 0
    let started = reduce
    let visible = true
    let raf = 0
    let last = performance.now()

    const clipCard = () => {
      ctx.beginPath()
      ctx.moveTo(CR, 0)
      ctx.arcTo(W, 0, W, H, CR)
      ctx.arcTo(W, H, 0, H, CR)
      ctx.arcTo(0, H, 0, 0, CR)
      ctx.arcTo(0, 0, W, 0, CR)
      ctx.closePath()
    }

    const draw = (dt: number) => {
      const hovering = L.hover !== null
      if (started && !reduce) {
        const frozen = hovering && clock >= T_REST
        if (!frozen) clock += dt
      }
      const t = clock
      const F = started ? frameAt(t) : frameAt(0)
      if (reduce) F.breath = 0

      if (L.morph < 1) L.morph = reduce ? 1 : Math.min(1, L.morph + dt / T_MORPH)
      const mk = easeInOut(L.morph)
      const C = L.curve
      let ys: Float32Array | null = C ? C.ys : null
      let lo = C ? C.lo : 0
      let hi = C ? C.hi : 1
      if (C && L.from && L.morph < 1) {
        ys = new Float32Array(C.ys.length)
        for (let x = 0; x < ys.length; x++) ys[x] = L.from.ys[x] + (C.ys[x] - L.from.ys[x]) * mk
        lo = L.from.lo + (C.lo - L.from.lo) * mk
        hi = L.from.hi + (C.hi - L.from.hi) * mk
      }

      const landed = t >= tLand && F.dotA > 0.99
      const wantHover = hovering && (landed || reduce) && !!ys
      if (L.hover !== null) L.hoverX = reduce ? L.hover : L.hoverX + (L.hover - L.hoverX) * (1 - Math.exp(-dt * 14))
      L.hoverMix = reduce ? (wantHover ? 1 : 0) : L.hoverMix + ((wantHover ? 1 : 0) - L.hoverMix) * (1 - Math.exp(-dt * 10))

      // angka
      if (L.valueT < 1) L.valueT = reduce ? 1 : Math.min(1, L.valueT + dt / 0.9)
      const target = L.valueFrom + (L.value - L.valueFrom) * easeOut(L.valueT)
      const shown = target * F.num
      L.shown = shown
      if (digitsRef.current) {
        const txt = shown.toLocaleString(L.locale, { minimumFractionDigits: L.decimals, maximumFractionDigits: L.decimals })
        if (digitsRef.current.textContent !== txt) digitsRef.current.textContent = txt
      }
      if (numRef.current) {
        numRef.current.style.opacity = String(F.numA)
        numRef.current.style.transform = `translateY(${(F.numY * 5).toFixed(2)}px)`
        const blur = Math.abs(F.numY) * 5
        numRef.current.style.filter = blur > 0.05 ? `blur(${blur.toFixed(2)}px)` : ""
      }
      if (arrowRef.current) {
        arrowRef.current.style.opacity = String(F.arrowA)
        arrowRef.current.style.transform = `scale(${Math.max(0, F.arrow).toFixed(3)})`
      }

      // kanvas
      ctx.setTransform(1, 0, 0, 1, 0, 0)
      ctx.clearRect(0, 0, canvas.width, canvas.height)
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.imageSmoothingEnabled = true
      ctx.imageSmoothingQuality = "high"
      ctx.save()
      clipCard()
      ctx.clip()
      ctx.drawImage(field, 0, 0, W, H)
      if (F.breath > 0.001) {
        ctx.globalAlpha = F.breath
        ctx.drawImage(bright, 0, 0, W, H)
      }
      if (F.grid > 0.001) {
        ctx.globalAlpha = F.grid
        ctx.drawImage(grid, 0, 0, W, H)
      }
      ctx.globalAlpha = 1

      if (ys) {
        const xs = box.x0
        const xe = box.x0 + F.draw * (box.x1 - box.x0)
        if (xe - xs > 0.5) {
          const falloff = (box.x1 - box.x0) * 0.7
          const g = ctx.createLinearGradient(box.x0, 0, box.x1, 0)
          const head = 0.95 * (1 - smooth((F.draw - 0.8) / 0.2))
          const prog = F.draw * (box.x1 - box.x0)
          for (let i = 0; i <= 40; i++) {
            const f = i / 40
            const x = box.x0 + f * (box.x1 - box.x0)
            let a = Math.exp(-Math.pow(Math.abs(x - box.x1) / falloff, 1.3))
            a = 0.18 + 0.82 * a
            if (head > 0.001) a = Math.max(a, head * Math.exp(-Math.max(0, xs + prog - x) / 28) * (x <= xs + prog + 6 ? 1 : 0))
            g.addColorStop(f, css(pal.line, a))
          }
          ctx.strokeStyle = g
          ctx.lineWidth = LINE_W
          ctx.lineCap = "round"
          ctx.lineJoin = "round"
          ctx.beginPath()
          ctx.moveTo(xs, curveY(ys, xs))
          for (let x = Math.floor(xs) + 1; x < xe; x++) ctx.lineTo(x, ys[x])
          ctx.lineTo(xe, curveY(ys, xe))
          ctx.stroke()
        }

        // titik: ikut ujung garis saat digambar, diam di nilai terakhir, ikut kursor saat hover
        if (F.dotA > 0.001) {
          const baseX = Math.min(xe, box.x1)
          const dx = baseX + (L.hoverX - baseX) * L.hoverMix
          const dy = curveY(ys, dx)
          const since = t - tLand
          const pulse = since > 0 && since < 1.1 && !reduce ? since / 1.1 : -1
          ctx.globalAlpha = F.dotA
          ctx.translate(dx, dy)
          ctx.scale(F.dotS, F.dotS)
          const boost = pulse >= 0 ? Math.sin(Math.PI * Math.min(1, pulse * 1.6)) : 0
          const R = 17
          const hg = ctx.createRadialGradient(0, 0, 0, 0, 0, R)
          const ha = (a: number) => css(pal.glow, Math.min(1, a * (1 + 0.9 * boost)))
          hg.addColorStop(0, ha(0.5)); hg.addColorStop(0.45, ha(0.42)); hg.addColorStop(0.62, ha(0.22))
          hg.addColorStop(0.8, ha(0.07)); hg.addColorStop(1, ha(0))
          ctx.fillStyle = hg
          ctx.beginPath(); ctx.arc(0, 0, R, 0, Math.PI * 2); ctx.fill()
          if (pulse >= 0) {
            const r = DOT_R + 14 * easeOut(pulse)
            ctx.strokeStyle = css(pal.pulse, 0.55 * (1 - pulse) * (1 - pulse))
            ctx.lineWidth = 1.4 * (1 - pulse) + 0.5
            ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.stroke()
          }
          const bg = ctx.createLinearGradient(0, -DOT_R, 0, DOT_R)
          bg.addColorStop(0, css(pal.dotTop)); bg.addColorStop(0.45, css(pal.dotMid)); bg.addColorStop(1, css(pal.dotBottom))
          ctx.fillStyle = bg
          ctx.beginPath(); ctx.arc(0, 0, DOT_R, 0, Math.PI * 2); ctx.fill()
          ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
          ctx.globalAlpha = 1

          const rd = readRef.current
          if (rd) {
            rd.style.opacity = L.hoverMix.toFixed(3)
            const kiri = Math.min(Math.max(dx, 56), W - 56)
            rd.style.transform = `translate(${kiri.toFixed(1)}px, ${(dy - 14).toFixed(1)}px) translate(-50%, -100%) scale(${(0.94 + 0.06 * L.hoverMix).toFixed(3)})`
            if (L.hoverMix > 0.01 && C) {
              const v = lo + ((box.bottom - curveY(ys, dx)) / (box.bottom - box.top)) * (hi - lo)
              const txt = L.fmt ? L.fmt(v) : `${v.toLocaleString(L.locale, { maximumFractionDigits: L.decimals })}${L.suffix}`
              if (readValRef.current && readValRef.current.textContent !== txt) readValRef.current.textContent = txt
              const idx = Math.round(((Math.max(box.x0, Math.min(box.x1, dx)) - box.x0) / (box.x1 - box.x0)) * (C.n - 1))
              const lab = L.labels[idx] ?? ""
              if (readLabRef.current && readLabRef.current.textContent !== lab) readLabRef.current.textContent = lab
              if (readLabRef.current) readLabRef.current.style.display = lab ? "" : "none"
            }
          }
        }
      }
      ctx.restore()
    }

    const busy = () => {
      if (!started) return false
      if (reduce) return L.morph < 1 || Math.abs(L.hoverMix - (L.hover !== null ? 1 : 0)) > 0.001
      return true
    }
    const tick = () => {
      raf = 0
      const now = performance.now()
      const dt = Math.min(0.1, Math.max(0, (now - last) / 1000))
      last = now
      draw(dt)
      if (visible && !document.hidden && busy()) raf = requestAnimationFrame(tick)
    }
    const kick = () => {
      if (!raf && visible && !document.hidden) {
        last = performance.now()
        raf = requestAnimationFrame(tick)
      }
    }
    L.kick = kick
    draw(0)
    const io = new IntersectionObserver(([e]) => {
      visible = e.isIntersecting
      if (visible) { started = true; kick() }
      else if (raf) { cancelAnimationFrame(raf); raf = 0 }
    })
    io.observe(canvas)
    const onVis = () => { if (!document.hidden) kick() }
    document.addEventListener("visibilitychange", onVis)
    return () => {
      io.disconnect()
      document.removeEventListener("visibilitychange", onVis)
      if (raf) cancelAnimationFrame(raf)
      L.kick = () => {}
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lebar, height, pal, box])

  // tutup daftar periode saat klik di luar atau tekan Escape
  React.useEffect(() => {
    if (!open) return
    const down = (e: PointerEvent) => {
      const t = e.target as Node
      if (menuRef.current?.contains(t) || pillRef.current?.contains(t)) return
      setOpen(false)
    }
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") { setOpen(false); pillRef.current?.focus() }
    }
    window.addEventListener("pointerdown", down)
    window.addEventListener("keydown", key)
    return () => { window.removeEventListener("pointerdown", down); window.removeEventListener("keydown", key) }
  }, [open])

  const onMove = (e: React.PointerEvent) => {
    const r = rootRef.current!.getBoundingClientRect()
    const x = Math.max(box.x0, Math.min(box.x1, e.clientX - r.left))
    if (L.hover === null && L.hoverMix < 0.02) L.hoverX = x
    L.hover = x
    L.kick()
  }
  const onLeave = () => {
    L.hover = null
    L.kick()
  }

  const pilihan = periods?.find((p) => p.value === period) ?? periods?.[0]
  const finalDigits = fmtAngka(nilaiAkhir)
  const warnaPanah = TONE[tone]
  const font = "inherit"

  return (
    <div
      ref={rootRef}
      data-kpi-card=""
      className={className}
      style={{
        position: "relative", width: "100%", height, borderRadius: CR, color: "#fff", fontFamily: font, userSelect: "none", WebkitUserSelect: "none",
        background: "#0f1524", boxShadow: `0 10px 24px -14px ${css(rgbOf(warna), 0.7)}, 0 1px 2px rgba(15,23,42,0.18)`,
      }}
    >
      <canvas ref={canvasRef} aria-hidden style={{ position: "absolute", left: 0, top: 0, borderRadius: CR, pointerEvents: "none" }} />
      <div style={{ position: "absolute", inset: 0, borderRadius: CR, boxShadow: "inset 0 0 0 1px rgba(255,255,255,0.07)", pointerEvents: "none" }} />

      {/* permukaan hover grafik */}
      {adaGaris && (
        <div
          onPointerMove={onMove}
          onPointerDown={onMove}
          onPointerLeave={onLeave}
          onPointerCancel={onLeave}
          style={{ position: "absolute", left: box.x0 - 8, top: box.top - 12, width: box.x1 - box.x0 + 24, height: box.bottom - box.top + 24, touchAction: "pan-y", cursor: "crosshair" }}
        />
      )}

      {/* judul */}
      <p style={{ position: "absolute", left: PAD, top: 15, margin: 0, fontSize: 13, lineHeight: "20px", fontWeight: 500, color: "#e2e8f0", whiteSpace: "nowrap" }}>{title}</p>

      {/* pil periode */}
      {periods && pilihan && (
        <>
          <button
            ref={pillRef}
            type="button"
            aria-haspopup="listbox"
            aria-expanded={open}
            onClick={() => setOpen((o) => !o)}
            style={{
              position: "absolute", right: 12, top: 12, height: 26, borderRadius: 13, border: "1px solid rgba(255,255,255,0.12)", padding: "0 8px 0 10px",
              display: "flex", alignItems: "center", gap: 4, background: "rgba(255,255,255,0.09)", cursor: "pointer", color: "#cbd5e1", fontFamily: font, fontSize: 12, fontWeight: 500, outlineOffset: 2,
            }}
          >
            {pilihan.label}
            <ChevronDown style={{ width: 14, height: 14, color: "#94a3b8", transition: "transform .2s ease", transform: open ? "rotate(180deg)" : "none" }} aria-hidden />
          </button>
          <div
            ref={menuRef}
            role="listbox"
            style={{
              position: "absolute", right: 12, top: 44, minWidth: 120, padding: 4, borderRadius: 12, zIndex: 5,
              background: "rgba(15,23,42,0.82)", border: "1px solid rgba(255,255,255,0.12)", boxShadow: "0 16px 32px -12px rgba(0,0,0,0.6)",
              backdropFilter: "blur(14px) saturate(150%)", WebkitBackdropFilter: "blur(14px) saturate(150%)",
              transformOrigin: "top right", transition: "opacity .16s ease, transform .2s cubic-bezier(.2,.9,.3,1.2), visibility .2s",
              opacity: open ? 1 : 0, transform: open ? "none" : "translateY(-6px) scale(0.96)", visibility: open ? "visible" : "hidden",
            }}
          >
            {periods.map((p) => (
              <button
                key={p.value}
                type="button"
                role="option"
                aria-selected={p.value === period}
                onClick={() => { setOpen(false); if (p.value !== period) onPeriodChange?.(p.value) }}
                onPointerEnter={(e) => { if (p.value !== period) e.currentTarget.style.background = "rgba(255,255,255,0.07)" }}
                onPointerLeave={(e) => { if (p.value !== period) e.currentTarget.style.background = "transparent" }}
                style={{
                  display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, width: "100%", height: 30, padding: "0 8px", border: 0, borderRadius: 8,
                  background: p.value === period ? "rgba(255,255,255,0.1)" : "transparent", cursor: "pointer", color: p.value === period ? "#f1f5f9" : "#b6c2d6", fontFamily: font, fontSize: 12, textAlign: "left",
                }}
              >
                {p.label}
                {p.value === period && <Check style={{ width: 13, height: 13, color: css(pal.soft) }} aria-hidden />}
              </button>
            ))}
          </div>
        </>
      )}

      {/* angka utama */}
      <div ref={numRef} style={{ position: "absolute", left: PAD, top: 42, opacity: 0, display: "flex", alignItems: "baseline", whiteSpace: "nowrap" }}>
        {ada ? (
          <>
            <span style={{ position: "relative", display: "inline-block", fontSize: 30, lineHeight: "36px", fontWeight: 600, letterSpacing: "-0.01em", fontVariantNumeric: "tabular-nums" }}>
              <span style={{ visibility: "hidden" }}>{finalDigits}</span>
              <span ref={digitsRef} style={{ position: "absolute", left: 0, top: 0 }}>{finalDigits}</span>
            </span>
            {valueSuffix && <span style={{ marginLeft: 2, fontSize: 16, fontWeight: 500, color: "#cbd5e1" }}>{valueSuffix}</span>}
          </>
        ) : (
          <span title={reason} style={{ fontSize: 26, lineHeight: "36px", fontWeight: 600, color: "#94a3b8" }}>N/A</span>
        )}
      </div>

      {/* perubahan dan keterangan */}
      <div style={{ position: "absolute", left: PAD, top: 82, right: lebar ? Math.max(PAD, lebar - box.x0 + 8) : "50%", margin: 0, fontSize: 12, lineHeight: "16px", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }} title={ada ? caption : reason}>
        {ada && deltaText ? (
          <span style={{ display: "flex", alignItems: "center", gap: 3, color: warnaPanah, fontWeight: 500 }}>
            {trend !== "none" && (
              <svg ref={arrowRef} viewBox="0 0 8 8" aria-hidden style={{ width: 9, height: 9, overflow: "visible", opacity: 0, transformOrigin: "50% 50%", rotate: trend === "down" ? "90deg" : undefined }}>
                <path d="M0.6 7.4 L7.2 0.8 M2 0.6 L7.4 0.6 L7.4 6" fill="none" stroke={warnaPanah} strokeWidth={1.3} strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
              </svg>
            )}
            {deltaText}
          </span>
        ) : null}
        {caption && <span style={{ display: "block", color: "#94a3b8", overflow: "hidden", textOverflow: "ellipsis" }}>{caption}</span>}
      </div>

      {/* status data */}
      {statusText && (
        <p style={{ position: "absolute", left: PAD, bottom: 12, margin: 0, display: "flex", alignItems: "center", gap: 6, fontSize: 12, lineHeight: "16px", color: "#94a3b8", whiteSpace: "nowrap" }}>
          <span style={{ width: 6, height: 6, borderRadius: 3, background: stale ? "#f59e0b" : "#22c55e", flex: "none" }} />
          {statusText}
        </p>
      )}

      {/* keterangan saat kursor di atas grafik */}
      <div
        ref={readRef}
        aria-hidden
        style={{
          position: "absolute", left: 0, top: 0, opacity: 0, pointerEvents: "none", zIndex: 4, display: "flex", alignItems: "baseline", gap: 6, padding: "4px 8px", borderRadius: 8,
          background: "rgba(15,23,42,0.7)", border: "1px solid rgba(160,195,255,0.18)", backdropFilter: "blur(8px)", WebkitBackdropFilter: "blur(8px)", whiteSpace: "nowrap", fontFamily: font,
        }}
      >
        <span ref={readValRef} style={{ fontSize: 13, fontWeight: 600, color: "#fff" }} />
        <span ref={readLabRef} style={{ fontSize: 12, color: "#94a3b8" }} />
      </div>
    </div>
  )
}

export default KartuKpi