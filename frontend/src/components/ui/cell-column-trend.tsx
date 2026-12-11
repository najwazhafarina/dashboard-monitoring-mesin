"use client"
import { useEffect, useMemo, useRef, useState } from "react"
import type { KeyboardEvent } from "react"

/**
 * Cell Column Trend — a performance chart built from stacked cells, like a
 * ledger of tiles. Each column is a period and fills with cells up to its
 * value. The KPI tiles underneath are tabs: picking one flips the whole board
 * over in a diagonal wave to the new metric, and the y-axis rolls to its new
 * scale. Hovering a column inks it, drops a hairline and floats a tooltip.
 * Every position is a percentage; nothing reads layout.
 *
 * Desain dan CSS dipakai persis seperti template. Tambahan untuk dashboard ini (data asli):
 *  - values boleh null (hari tanpa data): kolom kosong, tooltip N/A.
 *  - domain: rentang sumbu-y (mis. persen mengikuti rentang data).
 *  - change: teks perubahan dari backend, menggantikan "% vs last year".
 *  - activeKey / onActiveChange: pilihan tab bisa disinkronkan dengan kartu KPI.
 *  - fit: grafik mengisi tinggi box induknya (box tidak ikut membesar).
 */

export type TrendChange = {
  /** Teks perubahan sudah diformat, mis. "1,6 poin". Tanda +/− ditambahkan dari direction. */
  text: string
  direction: "up" | "down" | "none"
  tone: "good" | "bad" | "flat"
  /** Keterangan lengkap, ditampilkan sebagai tooltip tab. */
  note?: string
}

export type TrendMetric = {
  key: string
  label: string
  /** One value per column. null = tidak ada data. */
  values: (number | null)[]
  /** Label per kolom khusus metrik ini (bila berbeda dari labels). */
  labels?: string[]
  /** Headline number for the tile, already formatted. */
  summary: string
  change?: TrendChange
  /** Formats axis ticks and the tooltip. */
  format?: (n: number) => string
  /** Format khusus angka sumbu-y. */
  axisFormat?: (n: number) => string
  /** [bawah, atas] sumbu-y. Kosong: 0 sampai angka bulat di atas nilai tertinggi. */
  domain?: [number, number]
  /** Pesan bila belum ada data untuk digambar. */
  emptyText?: string
  /** Warna sel dan penanda untuk metrik ini (ikut warna kartu KPI-nya). Kosong: memakai prop accent. */
  accent?: string
}

export interface CellColumnTrendProps {
  metrics: TrendMetric[]
  /** One label per column, e.g. a date. */
  labels?: string[]
  /** Labels printed under the axis. Teks biasa disebar rata; { index, label } tepat di kolomnya. Kosong: otomatis. */
  ticks?: Array<string | { index: number; label: string }>
  title?: string
  caption?: string
  /** Keterangan tambahan, ditampilkan sebagai tooltip caption (mis. "Data terakhir ..."). */
  status?: string
  /** Peringatan setelah caption (amber), mis. "Data sudah lama". */
  notice?: string
  rows?: number
  /** Cell colour. */
  accent?: string
  className?: string
  activeKey?: string
  onActiveChange?: (key: string) => void
  tabsLabel?: string
  /** Mengisi tinggi box induk (induk harus punya tinggi pasti). */
  fit?: boolean
}

// #region scale
/** A round axis maximum at or above `max` whose quarters are also round. */
export function niceMax(max: number) {
  if (!(max > 0)) return 1
  const p = Math.pow(10, Math.floor(Math.log10(max)))
  for (const m of [1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8, 10]) if (m * p >= max) return m * p
  return 10 * p
}
export function fill(values: (number | null)[], top: number, rows: number, bottom = 0) {
  const span = top - bottom || 1
  return values.map((v) => (v === null || (bottom === 0 && v <= 0) ? 0 : Math.min(rows, Math.max(1, Math.round(((v - bottom) / span) * rows)))))
}
function tickOtomatis(labels: string[]) {
  const n = labels.length
  const want = Math.min(n, 4)
  return Array.from({ length: want }, (_, j) => {
    const index = want === 1 ? 0 : Math.round((j * (n - 1)) / (want - 1))
    return { index, label: labels[index] }
  })
}
// #endregion

const SPRING =
  "linear(0,0.009,0.035 2.1%,0.141,0.281 6.7%,0.723 12.9%,0.938 16.7%,1.017,1.077,1.121,1.149 24.3%,1.159,1.163,1.161,1.154 29.9%,1.129 32.8%,1.051 39.6%,1.017 43.1%,0.991,0.977 51%,0.974 53.8%,0.975 57.1%,0.997 69.8%,1.003 76.9%,1)"
const MONO = "'JetBrains Mono','SF Mono',ui-monospace,monospace"

const COMPACT =
  ".cct-head,.cct-chart{padding-left:16px;padding-right:16px}.cct-chart{grid-template-columns:34px minmax(0,1fr);gap:0 6px}.cct-plot,.cct-col{gap:2px}.cct-cell{border-radius:2px}" +
  ".cct-tab{padding:14px 16px}.cct-tv{font-size:21px}.cct-badge{display:none}"

const CSS = [
  ".cct-root{--cct-accent:#b4f24e;--cct-ink:#e7ecf5;position:relative;width:100%;max-width:980px;border-radius:16px;color:var(--cct-ink);overflow:hidden;",
  "font-family:'Inter Tight','Inter',ui-sans-serif,system-ui,sans-serif;background:var(--card,#fff);border:1px solid var(--bd,rgba(0,0,0,.08));",
  "box-shadow:var(--shadow,0 1px 2px rgba(0,0,0,.04),0 6px 20px -8px rgba(0,0,0,.08))}",
  ".cct-head{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;padding:22px 24px 0}",
  ".cct-title{font-size:15px;font-weight:600;letter-spacing:-.02em;display:flex;align-items:center;gap:8px}",
  ".cct-cap{font-size:12.5px;color:rgba(255,255,255,.52);margin-top:3px}",
  ".cct-badge{font:600 11px/1 " + MONO + ";padding:6px 9px;border-radius:8px;background:rgba(255,255,255,.05);color:rgba(255,255,255,.6);white-space:nowrap}",
  ".cct-chart{display:grid;grid-template-columns:44px minmax(0,1fr);gap:0 10px;padding:22px 24px 8px}",
  ".cct-y{position:relative;height:var(--h)}",
  ".cct-y>span{position:absolute;right:0;transform:translateY(-50%);font:500 11px/1 " + MONO + ";color:rgba(255,255,255,.42);animation:cct-tick .6s " + SPRING + " both}",
  ".cct-plot{position:relative;height:var(--h);display:flex;gap:3px;outline:none;border-radius:6px}",
  ".cct-plot:focus-visible{box-shadow:0 0 0 2px var(--cct-accent);outline-offset:4px}",
  ".cct-grid{position:absolute;left:0;right:0;height:1px;background:repeating-linear-gradient(90deg,rgba(255,255,255,.12) 0 3px,transparent 3px 7px);pointer-events:none}",
  ".cct-col{position:relative;flex:1;display:flex;flex-direction:column-reverse;gap:3px;cursor:crosshair;transition:opacity .25s}",
  ".cct-cell{flex:1;border-radius:3px;background:rgba(231,236,245,.06);transform-origin:50% 100%;",
  "animation:var(--flip) .55s " + SPRING + " both;animation-delay:calc(var(--c)*11ms + var(--r)*16ms);transition:background .25s}",
  ".cct-on{background:var(--cct-accent)}",
  ".cct-cap1{background:var(--cct-accent)}",
  ".cct-hot .cct-col{opacity:.38}",
  ".cct-hot .cct-col.cct-act{opacity:1}",
  ".cct-act .cct-on{background:var(--cct-accent);filter:saturate(1.15) brightness(.92)}",
  ".cct-act .cct-cell:not(.cct-on){background:color-mix(in srgb,var(--cct-accent) 14%,transparent)}",
  ".cct-line{position:absolute;top:-6px;bottom:-6px;width:0;border-left:1px dashed rgba(255,255,255,.55);pointer-events:none;opacity:0;transition:left .4s " + SPRING + ",opacity .2s}",
  ".cct-tip{position:absolute;z-index:2;pointer-events:none;opacity:0;transform:translate(14px,-50%) scale(.92);transform-origin:0 50%;",
  "transition:left .4s " + SPRING + ",top .4s " + SPRING + ",opacity .2s,transform .35s " + SPRING + ";",
  "background:#fff;border-radius:12px;padding:8px 12px;white-space:nowrap;box-shadow:0 0 0 1px rgba(255,255,255,.08),0 12px 28px -10px rgba(255,255,255,.35)}",
  ".cct-flipx{transform:translate(calc(-100% - 14px),-50%) scale(.92);transform-origin:100% 50%}",
  ".cct-hot .cct-tip{opacity:1;transform:translate(14px,-50%) scale(1)}",
  ".cct-hot .cct-tip.cct-flipx{transform:translate(calc(-100% - 14px),-50%) scale(1)}",
  ".cct-hot .cct-line{opacity:1}",
  ".cct-tip-d{font-size:11px;color:rgba(255,255,255,.5)}",
  ".cct-tip-v{font:650 15px/1.1 " + MONO + ";margin-top:3px;display:flex;align-items:center;gap:6px}",
  ".cct-tip-v i{width:8px;height:8px;border-radius:2px;background:var(--cct-accent)}",
  ".cct-x{position:relative;height:28px;grid-column:2}",
  ".cct-x>span{position:absolute;top:8px;transform:translateX(-50%);font-size:11px;color:rgba(255,255,255,.42);white-space:nowrap}",
  ".cct-x>.cct-pin{position:absolute;top:4px;color:#fff;transform:translateX(-50%) scale(.8);opacity:0;font:600 10.5px/1 " + MONO + ";color:#fff;background:var(--cct-accent);padding:5px 8px;border-radius:999px;",
  "transition:left .4s " + SPRING + ",opacity .2s,transform .3s " + SPRING + ";z-index:1;white-space:nowrap}",
  ".cct-hot .cct-x>.cct-pin{opacity:1;transform:translateX(-50%) scale(1)}",
  ".cct-tabs{position:relative;display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));border-top:1px solid rgba(255,255,255,.08)}",
  ".cct-ind{position:absolute;top:-1px;left:0;height:2px;width:calc(100% / var(--n));background:var(--cct-accent);transform:translateX(calc(var(--k)*100%));transition:transform .5s " + SPRING + "}",
  ".cct-tab{appearance:none;border:0;background:transparent;text-align:left;cursor:pointer;padding:16px 20px 18px;font:inherit;color:inherit;position:relative;transition:background .2s}",
  ".cct-tab+.cct-tab{box-shadow:-1px 0 0 rgba(255,255,255,.08)}",
  ".cct-tab:hover{background:rgba(255,255,255,.025)}",
  ".cct-tab:focus-visible{outline:2px solid var(--cct-accent);outline-offset:-2px}",
  ".cct-tl{display:flex;align-items:center;gap:8px;font-size:12px;color:rgba(255,255,255,.55);font-weight:500}",
  ".cct-ic{width:22px;height:22px;border-radius:7px;display:grid;place-items:center;background:rgba(255,255,255,.06);color:rgba(255,255,255,.6);transition:background .3s,color .3s}",
  ".cct-tab[aria-selected=true] .cct-ic{background:var(--cct-accent);color:#fff}",
  ".cct-tv{font:600 26px/1 " + MONO + ";letter-spacing:-.04em;margin-top:12px;color:rgba(255,255,255,.4);transition:color .3s}",
  ".cct-tab[aria-selected=true] .cct-tv{color:var(--cct-ink)}",
  ".cct-td{font:500 11.5px/1.3 " + MONO + ";margin-top:8px;color:rgba(255,255,255,.45);font-variant-numeric:tabular-nums}",
  ".cct-good{color:#22c55e;font-weight:600}",
  ".cct-bad{color:#ef4444;font-weight:600}",
  ".cct-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}",
  "@keyframes cct-a{0%{transform:scaleY(.15) rotateX(80deg);opacity:0}100%{transform:none;opacity:1}}",
  "@keyframes cct-b{0%{transform:scaleY(.15) rotateX(80deg);opacity:0}100%{transform:none;opacity:1}}",
  "@keyframes cct-tick{0%{transform:translateY(0);opacity:0}100%{transform:translateY(-50%);opacity:1}}",
  // Versi ringkas dari template (nilai yang sama dengan blok @media 640px aslinya), tapi mengikuti ukuran kartu, bukan ukuran layar
  "@container (max-width:420px){" + COMPACT + "}",
  "@container (max-height:420px){" + COMPACT + "}",
  // Tambahan untuk data asli
  ".cct-empty{position:absolute;inset:0;display:grid;place-items:center;text-align:center;padding:0 16px;font-size:13px;color:rgba(255,255,255,.45)}",
  ".cct-warn{color:#fbbf24;font-weight:600}",
  ".cct-tv{white-space:nowrap}",
  // Mode fit: grafik mengisi tinggi box induk, jadi tinggi box tidak berubah
  ".cct-root{container-type:inline-size}",
  ".cct-fit{height:100%;max-width:none;display:flex;flex-direction:column;container-type:size}",
  ".cct-fit .cct-head,.cct-fit .cct-tabs{flex:none}",
  ".cct-fit .cct-chart{flex:1;min-height:0;grid-template-rows:minmax(0,1fr) auto}",
  ".cct-fit .cct-y,.cct-fit .cct-plot{height:auto;min-height:0}",
  "@media (prefers-reduced-motion:reduce){.cct-root *{animation:none!important;transition:none!important}}",
].join("")

function Icon({ i }: { i: number }) {
  const d = ["M4 18l5-6 4 3 7-9", "M12 8v5l3 2M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z", "M12 9v4M12 17h.01M10.3 3.9L2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z", "M4 7h16M4 12h10M4 17h6"][i % 4]
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  )
}

export default function CellColumnTrend({
  metrics,
  labels = [],
  ticks,
  title = "Performance",
  caption = "Weekly, last 12 months",
  status,
  notice,
  rows = 12,
  accent = "#b4f24e",
  className = "",
  activeKey,
  onActiveChange,
  tabsLabel = "Metric",
  fit = false,
}: CellColumnTrendProps) {
  const root = useRef(null as HTMLDivElement | null)
  const [seen, setSeen] = useState(false)
  const [kSendiri, setKSendiri] = useState(0)
  const [active, setActive] = useState(-1)

  // Pilihan tab: dari luar (activeKey) bila ada, selain itu dikelola sendiri
  const kLuar = activeKey === undefined ? -1 : metrics.findIndex((x) => x.key === activeKey)
  const k = Math.max(0, Math.min(kLuar >= 0 ? kLuar : kSendiri, metrics.length - 1))
  const pilih = (i: number) => {
    setKSendiri(i)
    onActiveChange?.(metrics[i].key)
  }
  // Tiap pergantian tab menaikkan hitungan ini supaya animasi balik sel selalu diulang
  const [balik, setBalik] = useState({ k, n: 0 })
  if (balik.k !== k) setBalik({ k, n: balik.n + 1 })

  const m = metrics[k]
  const vals = useMemo(() => (m ? m.values : []), [m])
  const n = vals.length
  const nums = useMemo(() => vals.filter((v): v is number => v !== null), [vals])
  const kosong = n < 2 || nums.length === 0
  const [bawah, atas]: [number, number] = useMemo(() => m?.domain ?? [0, niceMax(Math.max(0, ...nums))], [m, nums])
  const fmt = m?.format || ((v: number) => Math.round(v).toLocaleString("en-US"))
  const fmtSumbu = m?.axisFormat || fmt
  const lv = useMemo(() => (kosong ? [] : fill(vals, atas, rows, bawah)), [kosong, vals, atas, rows, bawah])
  const namaKolom = m?.labels ?? labels

  useEffect(() => {
    const el = root.current
    if (!el) return
    const io = new IntersectionObserver(
      ([e]) => {
        if (e.isIntersecting) {
          setSeen(true)
          io.disconnect()
        }
      },
      { threshold: 0.25 },
    )
    io.observe(el)
    return () => io.disconnect()
  }, [])

  if (!m) return null
  const namaDi = (i: number) => namaKolom[i] ?? ""
  const a = !kosong && active >= 0 && active < n ? active : -1
  const pct = ((Math.max(a, 0) + 0.5) / Math.max(n, 1)) * 100
  const tipTop = (1 - (a >= 0 ? lv[a] : 0) / rows) * 100
  const tandaX = (ticks ?? tickOtomatis(namaKolom)).map((t, i, arr) =>
    typeof t === "string" ? { left: ((i + 0.5) / arr.length) * 100, label: t } : { left: ((t.index + 0.5) / Math.max(n, 1)) * 100, label: t.label },
  )

  const onPlotKey = (e: KeyboardEvent) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return e.key === "Escape" && setActive(-1)
    e.preventDefault()
    const step = e.key === "ArrowRight" ? 1 : -1
    setActive((i) => Math.min(n - 1, Math.max(0, i < 0 || i >= n ? (step > 0 ? 0 : n - 1) : i + step)))
  }
  const onTabKey = (e: KeyboardEvent) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return
    e.preventDefault()
    pilih((k + (e.key === "ArrowRight" ? 1 : metrics.length - 1)) % metrics.length)
  }

  return (
    <div
      ref={root}
      className={"cct-root " + (fit ? "cct-fit " : "") + (a >= 0 ? "cct-hot " : "") + className}
      style={{ ["--cct-accent" as string]: m.accent ?? accent, ["--h" as string]: "clamp(170px,26vw,236px)" }}
    >
      <style>{CSS}</style>
      <div className="cct-head">
        <div>
          <div className="cct-title">{title}</div>
          <div className="cct-cap" title={status}>
            {caption}
            {notice && <span className="cct-warn">{" · " + notice}</span>}
          </div>
        </div>
        <span className="cct-badge">{m.label}</span>
      </div>

      <div className="cct-chart">
        <div className="cct-y" aria-hidden="true">
          {!kosong &&
            [1, 0.75, 0.5, 0.25].map((f) => (
              <span key={m.key + f} style={{ top: (1 - f) * 100 + "%" }}>
                {fmtSumbu(bawah + (atas - bawah) * f)}
              </span>
            ))}
        </div>
        <div
          className="cct-plot"
          tabIndex={kosong ? -1 : 0}
          role="img"
          aria-label={kosong ? m.label + ", " + (m.emptyText ?? "") : m.label + ", " + vals.map((v, i) => namaDi(i) + " " + (v === null ? "N/A" : fmt(v))).join(", ")}
          onKeyDown={onPlotKey}
          onPointerLeave={() => setActive(-1)}
          onBlur={() => setActive(-1)}
        >
          {[0.25, 0.5, 0.75, 1].map((f) => (
            <span key={f} className="cct-grid" style={{ top: (1 - f) * 100 + "%" }} aria-hidden="true" />
          ))}
          {kosong ? (
            <div className="cct-empty">{m.emptyText ?? "No data"}</div>
          ) : (
            <>
              {seen &&
                lv.map((level, c) => (
                  <div key={c} className={"cct-col" + (c === a ? " cct-act" : "")} onPointerEnter={() => setActive(c)} onPointerDown={() => setActive(c)}>
                    {Array.from({ length: rows }, (_, r) => (
                      <span
                        key={r}
                        className={"cct-cell" + (r < level ? " cct-on" : "")}
                        style={{ ["--c" as string]: c, ["--r" as string]: r, ["--flip" as string]: balik.n % 2 ? "cct-b" : "cct-a" }}
                      />
                    ))}
                  </div>
                ))}
              <span className="cct-line" style={{ left: pct + "%" }} aria-hidden="true" />
              <div className={"cct-tip" + (pct > 66 ? " cct-flipx" : "")} style={{ left: pct + "%", top: "clamp(26px," + tipTop + "%,calc(100% - 26px))" }} aria-live="polite">
                <div className="cct-tip-d">{a >= 0 ? namaDi(a) : ""}</div>
                <div className="cct-tip-v">
                  <i aria-hidden="true" />
                  {a >= 0 ? (vals[a] === null ? "N/A" : fmt(vals[a] as number)) : ""}
                </div>
              </div>
            </>
          )}
        </div>
        <div className="cct-x" aria-hidden="true">
          {!kosong &&
            tandaX.map((t, i) => (
              <span key={t.label + i} style={{ left: t.left + "%" }}>
                {t.label}
              </span>
            ))}
          <span className="cct-pin" style={{ left: pct + "%" }}>
            {a >= 0 ? namaDi(a) : ""}
          </span>
        </div>
      </div>

      <div className="cct-tabs" role="tablist" aria-label={tabsLabel} onKeyDown={onTabKey} style={{ ["--n" as string]: metrics.length, ["--k" as string]: k }}>
        <span className="cct-ind" aria-hidden="true" />
        {metrics.map((x, i) => {
          const c = x.change
          const tanda = !c || c.direction === "none" ? "" : c.direction === "up" ? "+" : "−"
          return (
            <button
              key={x.key}
              type="button"
              role="tab"
              aria-selected={i === k}
              tabIndex={i === k ? 0 : -1}
              className="cct-tab"
              title={c ? tanda + c.text + (c.note ? " " + c.note : "") : undefined}
              onClick={() => pilih(i)}
            >
              <span className="cct-tl">
                <span className="cct-ic">
                  <Icon i={i} />
                </span>
                {x.label}
              </span>
              <span className="cct-tv" style={{ display: "block" }}>
                {x.summary}
              </span>
              <span className="cct-td" style={{ display: "block" }}>
                {c ? <span className={c.tone === "good" ? "cct-good" : c.tone === "bad" ? "cct-bad" : ""}>{tanda + c.text}</span> : "\u00a0"}
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}