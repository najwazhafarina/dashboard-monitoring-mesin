import { useEffect, useMemo, useRef, useState } from "react"
import { Crosshair } from "lucide-react"

import { LIME, useReducedMotion } from "@/components/ui/bento"
import { PilihMesin } from "@/components/ui/pilih-mesin"
import { GalatApi, ambilStabilitasModel, type StabilitasModel as DataStabilitas } from "@/lib/api"
import { useBahasa } from "@/lib/bahasa"

/**
 * Isi kotak "Stabilitas model": pita PSI yang otomatis memperbesar zona tempat jarum berada (bisa digeser seperti penggaris,
 * dengan minimap skala penuh di bawahnya), deretan batang per detik,
 * status model, dan jadwal pemeriksaan. Dibungkus <Kotak> oleh halaman Manajemen Mesin.
 * PSI = tanda bahaya dini (data live mulai menjauh dari pola saat model dilatih). Ini BUKAN ukuran akurasi model.
 */

const AMBER = "#f59e0b"
const MERAH = "#ef4444"
const ABU = "#64748b"
const TEKS = "#e7ecf5"
const TEKS2 = "rgba(231,236,245,.66)"
const TEKS3 = "rgba(231,236,245,.5)"
const BATANG = "#2b3757"
const EASE = "cubic-bezier(.22,1,.36,1)"
const KEMBALI_MS = 3000      // setelah digeser lalu didiamkan selama ini, pita kembali ke jarum

const JEDA_MS = 1000          // jarak antar permintaan data baru
const JEDA_GAGAL_MS = 3000
const DETIK_SERI = 90         // titik yang diminta dan disimpan
const BATANG_TAMPIL = 48      // batang yang digambar (yang terbaru), supaya tidak menyempit
const TAHAP = ["perlu_latih_ulang", "sedang_dilatih", "kandidat_diuji", "aktif"] as const

const warnaStatus = (s: DataStabilitas["status"] | undefined) => (s === "stabil" ? LIME : s === "waspada" ? AMBER : s === "perlu_latih_ulang" ? MERAH : ABU)
const warnaPsi = (psi: number, d: Pick<DataStabilitas, "batas"> | null) => (psi >= (d?.batas.lewat ?? 0.25) ? MERAH : psi >= (d?.batas.waspada ?? 0.1) ? AMBER : LIME)

type Mesin = { machine_id: number; machine_code: string; machine_name?: string }
type Props = { token: string; mesin: Mesin[]; pilihId: number | null; onPilih: (id: number) => void; onSesiBerakhir: () => void }

type Batas = { waspada: number; lewat: number }

/** Jendela tampilan otomatis: seluruh zona tempat jarum berada, ditambah sedikit zona sebelah supaya jarak ke batas berikutnya terlihat. */
function jendelaZona(psi: number | null, batas: Batas, maks: number) {
  if (psi === null || psi < batas.waspada) return { a: 0, b: batas.waspada * 1.3 }
  if (psi < batas.lewat) return { a: batas.waspada * 0.8, b: batas.lewat * 1.12 }
  return { a: batas.lewat * 0.88, b: maks }
}

const jepit = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v))

/**
 * Pita PSI dengan zoom otomatis dan geser manual. Tiga zona (stabil, waspada, lewat batas) digambar pada skala penuh
 * 0 sampai maks, lalu hanya jendela [a, b] yang terlihat. Geser: seret dengan mouse atau jari, trackpad horizontal
 * (atau Shift + roda), dan tombol panah saat pita difokus. Roda vertikal biasa sengaja dibiarkan untuk menggulir halaman.
 */
function PitaZoom({ psi, batas, tahan, labelAria, labelKembali }: { psi: number | null; batas: Batas; tahan: boolean; labelAria: string; labelKembali: string }) {
  const reduced = useReducedMotion()
  const maks = Math.max(batas.lewat * 1.6, (psi ?? 0) * 1.1)
  const target = jendelaZona(psi, batas, maks)
  const span = target.b - target.a
  const [manual, setManual] = useState<number | null>(null)
  const [seret, setSeret] = useState(false)
  const kotak = useRef<HTMLDivElement>(null)
  const awal = useRef<{ x: number; a: number; pindah: boolean } | null>(null)
  const a = manual === null ? target.a : jepit(manual, 0, maks - span)
  const b = a + span
  const kini = useRef({ a, span, maks })
  kini.current = { a, span, maks }

  // kembali ke jarum setelah didiamkan
  useEffect(() => {
    if (manual === null || seret) return
    const id = setTimeout(() => setManual(null), KEMBALI_MS)
    return () => clearTimeout(id)
  }, [manual, seret])

  // trackpad horizontal / Shift + roda; didaftarkan manual karena React memasang wheel sebagai pasif (preventDefault diabaikan)
  useEffect(() => {
    const el = kotak.current
    if (!el) return
    const roda = (e: WheelEvent) => {
      const dx = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.shiftKey ? e.deltaY : 0
      if (!dx) return
      e.preventDefault()
      const { a, span, maks } = kini.current
      setManual(jepit(a + (dx / el.clientWidth) * span, 0, maks - span))
    }
    el.addEventListener("wheel", roda, { passive: false })
    return () => el.removeEventListener("wheel", roda)
  }, [])

  const onDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return
    awal.current = { x: e.clientX, a, pindah: false }
  }
  const onMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const s = awal.current
    if (!s || !kotak.current) return
    const dx = e.clientX - s.x
    if (!s.pindah) {
      if (Math.abs(dx) < 4) return
      s.pindah = true
      setSeret(true)
      e.currentTarget.setPointerCapture(e.pointerId)
    }
    setManual(jepit(s.a - (dx / kotak.current.clientWidth) * span, 0, maks - span))
  }
  const onUp = () => {
    awal.current = null
    setSeret(false)
  }
  const onKey = (e: React.KeyboardEvent) => {
    const langkah = span * 0.15
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault()
      setManual(jepit(a + (e.key === "ArrowLeft" ? -langkah : langkah), 0, maks - span))
    } else if (e.key === "Home" || e.key === "Escape") {
      e.preventDefault()
      setManual(null)
    }
  }

  const pct = (v: number) => (v / maks) * 100
  const gerak = seret || reduced ? "none" : `left 650ms ${EASE}, width 650ms ${EASE}`
  const garis = (w: string) => `repeating-linear-gradient(135deg, color-mix(in oklch, ${w} 34%, transparent) 0 6px, color-mix(in oklch, ${w} 16%, transparent) 6px 12px)`
  const zona = [
    { dari: 0, ke: batas.waspada, w: LIME },
    { dari: batas.waspada, ke: batas.lewat, w: AMBER },
    { dari: batas.lewat, ke: maks, w: MERAH },
  ]

  // garis skala: makin dekat zoom, makin rapat; label tiap dua garis, kecuali yang menabrak label batas
  const langkah = span <= 0.16 ? 0.01 : 0.02
  const tanda = Array.from({ length: Math.floor(maks / langkah + 1e-9) + 1 }, (_, i) => +(i * langkah).toFixed(4))
  const dekatBatas = (v: number) => Math.abs(v - batas.waspada) < langkah * 0.6 || Math.abs(v - batas.lewat) < langkah * 0.6
  const pudarKiri = a > 1e-4
  const pudarKanan = b < maks - 1e-4
  const topeng = `linear-gradient(to right, ${pudarKiri ? "transparent 0, #000 18px" : "#000 0"}, ${pudarKanan ? "#000 calc(100% - 18px), transparent 100%" : "#000 100%"})`

  return (
    <div className="mt-3" style={{ opacity: tahan ? 0.45 : 1 }}>
      <div className="relative">
        <div
          ref={kotak}
          tabIndex={0}
          role="group"
          aria-label={labelAria}
          onPointerDown={onDown}
          onPointerMove={onMove}
          onPointerUp={onUp}
          onPointerCancel={onUp}
          onKeyDown={onKey}
          onDoubleClick={() => setManual(null)}
          className="relative h-[64px] select-none overflow-hidden rounded-[10px] outline-none focus-visible:ring-2"
          style={{ touchAction: "pan-y", cursor: seret ? "grabbing" : "grab", overscrollBehaviorX: "contain", WebkitMaskImage: topeng, maskImage: topeng }}
        >
          <div aria-hidden className="absolute inset-y-0" style={{ left: `${(-a / span) * 100}%`, width: `${(maks / span) * 100}%`, transition: gerak }}>
            {zona.map((z, i) => (
              <div
                key={i}
                className="absolute top-[6px] h-[36px]"
                style={{
                  left: `${pct(z.dari)}%`,
                  width: `${pct(z.ke) - pct(z.dari)}%`,
                  background: garis(z.w),
                  boxShadow: `inset 0 0 0 1px color-mix(in oklch, ${z.w} 55%, transparent)`,
                  borderRadius: i === 0 ? "8px 0 0 8px" : i === 2 ? "0 8px 8px 0" : 0,
                }}
              />
            ))}
            {tanda.map((v) => {
              const besar = Math.round(v / langkah) % 2 === 0
              return (
                <span key={v} className="absolute top-[42px] w-px -translate-x-1/2" style={{ left: `${pct(v)}%`, height: besar ? 6 : 3, background: "rgba(231,236,245,.28)" }}>
                  {besar && !dekatBatas(v) && (
                    <span className="absolute left-1/2 top-[7px] -translate-x-1/2 font-mono text-[9px] tabular-nums" style={{ color: TEKS3 }}>
                      {v.toFixed(2)}
                    </span>
                  )}
                </span>
              )
            })}
            {[
              { v: batas.waspada, w: AMBER },
              { v: batas.lewat, w: MERAH },
            ].map((x) => (
              <span key={x.v} className="absolute top-[42px] h-[6px] w-[1.5px] -translate-x-1/2" style={{ left: `${pct(x.v)}%`, background: x.w }}>
                <span className="absolute left-1/2 top-[7px] -translate-x-1/2 font-mono text-[9px] font-semibold tabular-nums" style={{ color: x.w }}>
                  {x.v.toFixed(2)}
                </span>
              </span>
            ))}
            {psi !== null && (
              <span
                className="absolute top-0 h-[48px] w-[3px] -translate-x-1/2 rounded-full"
                style={{ left: `${pct(psi)}%`, background: TEKS, boxShadow: "0 0 0 3px rgba(15,21,36,.85)", transition: reduced ? "none" : `left 700ms ${EASE}` }}
              />
            )}
          </div>
        </div>
        {manual !== null && (
          <button
            type="button"
            onClick={() => setManual(null)}
            className="absolute right-1.5 top-[10px] flex items-center gap-1 rounded-full px-2 py-[3px] text-[9px] font-semibold outline-none focus-visible:ring-2"
            style={{ background: "rgba(15,21,36,.85)", color: TEKS, border: "1px solid rgba(255,255,255,.18)" }}
          >
            <Crosshair className="size-3" aria-hidden />
            {labelKembali}
          </button>
        )}
      </div>

      {/* minimap skala penuh: kotak terang = bagian yang sedang terlihat; klik untuk melompat ke sana */}
      <div
        aria-hidden
        className="relative mt-1.5 flex h-4 cursor-pointer items-center"
        onPointerDown={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          const v = ((e.clientX - r.left) / r.width) * maks
          setManual(jepit(v - span / 2, 0, maks - span))
        }}
      >
        <div className="relative h-[6px] w-full overflow-hidden rounded-full">
          {zona.map((z, i) => (
            <span key={i} className="absolute inset-y-0" style={{ left: `${pct(z.dari)}%`, width: `${pct(z.ke) - pct(z.dari)}%`, background: `color-mix(in oklch, ${z.w} 40%, transparent)` }} />
          ))}
        </div>
        {psi !== null && <span className="absolute top-1/2 h-[10px] w-[2px] -translate-x-1/2 -translate-y-1/2 rounded-full" style={{ left: `${pct(psi)}%`, background: TEKS, transition: reduced ? "none" : `left 700ms ${EASE}` }} />}
        <span
          className="absolute top-1/2 h-[12px] -translate-y-1/2 rounded-[4px]"
          style={{ left: `${pct(a)}%`, width: `${pct(span)}%`, border: `1.5px solid ${TEKS}`, background: "rgba(231,236,245,.08)", transition: gerak }}
        />
      </div>
    </div>
  )
}

export function StabilitasModel({ token, mesin, pilihId, onPilih, onSesiBerakhir }: Props) {
  const { t, locale } = useBahasa()
  const [data, setData] = useState<DataStabilitas | null>(null)
  const [seri, setSeri] = useState<{ t: number; psi: number }[]>([])
  const [putus, setPutus] = useState(false)
  const berakhir = useRef(onSesiBerakhir)
  berakhir.current = onSesiBerakhir

  // mesin yang dipantau: yang sedang dipilih di halaman bila ada di daftar, jika tidak mesin pertama
  const aktifId = mesin.some((m) => m.machine_id === pilihId) ? pilihId : (mesin[0]?.machine_id ?? null)

  useEffect(() => {
    if (aktifId === null) return
    let batal = false
    let timer: ReturnType<typeof setTimeout> | undefined
    let terakhir: number | undefined
    setData(null)
    setSeri([])
    setPutus(false)

    const putar = async () => {
      if (batal) return
      let jeda = JEDA_MS
      try {
        if (document.hidden) throw new Error("tab-tersembunyi")
        const d = await ambilStabilitasModel(token, aktifId, DETIK_SERI, terakhir)
        if (batal) return
        setData(d)
        setPutus(false)
        if (d.seri.length) {
          terakhir = d.seri[d.seri.length - 1].t
          setSeri((lama) => {
            const kunci = new Set(lama.map((p) => p.t))
            return [...lama, ...d.seri.filter((p) => !kunci.has(p.t))].slice(-DETIK_SERI)
          })
        }
      } catch (e) {
        if (batal) return
        if (e instanceof GalatApi && e.status === 401) return berakhir.current()
        if (!(e instanceof Error && e.message === "tab-tersembunyi")) {
          setPutus(true)
          jeda = JEDA_GAGAL_MS
        }
      }
      timer = setTimeout(putar, jeda)
    }
    putar()
    return () => {
      batal = true
      if (timer) clearTimeout(timer)
    }
  }, [token, aktifId])

  const tgl = (s: string | null | undefined) => (s ? new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date(s)) : "–")
  const status = data?.status
  const tahan = data !== null && data.status === "ditahan"
  const psiTampil = data ? (data.psi ?? data.psi_terakhir ?? null) : null
  const labelStatus = !data ? "…" : tahan ? t("mm.stab.s.ditahan") : t(`mm.stab.s.${data.status}`)
  const alasan = data?.alasan_tahan ? t(`mm.stab.h.${data.alasan_tahan}`) : null
  const warna = warnaStatus(status)
  const batas = data?.batas ?? { waspada: 0.1, lewat: 0.25 }
  const teratas = data?.sinyal?.[0]
  const tahap = data?.alur.tahap ?? "aktif"
  const barisBatang = useMemo(() => seri.slice(-BATANG_TAMPIL), [seri])
  /* Skala batang mengikuti rentang data terbaru: terendah di bawah, tertinggi di atas. Rentang terlalu sempit
     (data stabil) dilebarkan sedikit di sekitar tengah supaya gerak kecil tetap terlihat tanpa dilebih-lebihkan. */
  const skala = useMemo(() => {
    const v = barisBatang.map((p) => p.psi)
    if (!v.length) return { bawah: 0, lebar: 1 }
    const lo = Math.min(...v)
    const hi = Math.max(...v)
    const lebar = Math.max(hi - lo, (data?.batas.waspada ?? 0.1) * 0.2, 1e-6)
    return { bawah: lo - (lebar - (hi - lo)) / 2, lebar }
  }, [barisBatang, data?.batas.waspada])

  if (aktifId === null) {
    return (
      <p className="m-auto text-center text-[13px]" style={{ color: TEKS3 }}>
        {t("mm.stab.kosong")}
      </p>
    )
  }

  return (
    <div className="mt-2 flex min-h-0 flex-1 flex-col">
      {/* pilihan mesin (tiap mesin punya modelnya sendiri) dan status */}
      <div className="flex items-center justify-between gap-2">
        <PilihMesin opsi={mesin.map((m) => ({ id: m.machine_id, kode: m.machine_code, nama: m.machine_name }))} aktifId={aktifId} onPilih={onPilih} label={t("mm.stab.pilihMesin")} />
        <span className="flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-[3px] font-mono text-[10px] font-semibold" style={{ background: `color-mix(in oklch, ${warna} 18%, transparent)`, color: warna }} role="status">
          <i className={`h-1.5 w-1.5 rounded-full ${!tahan && !putus && data ? "animate-pulse" : ""}`} style={{ background: putus ? ABU : warna }} />
          {putus ? t("mm.stab.putus") : labelStatus}
        </span>
      </div>

      <div className="mt-3 flex items-baseline gap-1.5">
        <span className="font-mono text-[28px] font-semibold leading-none tabular-nums" style={{ color: tahan ? TEKS3 : TEKS }} aria-label={t("mm.stab.psi")}>
          {psiTampil === null ? "–" : psiTampil.toFixed(3)}
        </span>
        <span className="truncate text-[10px]" style={{ color: TEKS3 }}>
          {tahan && data?.psi_terakhir != null ? t("mm.stab.terakhir") : "PSI"}
        </span>
      </div>
      {alasan && (
        <p className="mt-1 line-clamp-2 text-[10px] leading-snug" style={{ color: TEKS2 }} title={alasan}>
          {alasan}
        </p>
      )}

      <PitaZoom psi={psiTampil} batas={batas} tahan={tahan} labelAria={t("mm.stab.pitaAria")} labelKembali={t("mm.stab.kembali")} />

      {/* deretan batang: satu batang per detik, yang terbaru di kanan; mengisi sisa tinggi kotak */}
      <div className="mt-3 flex min-h-[40px] flex-1 items-end gap-[2px] overflow-hidden" role="img" aria-label={t("mm.stab.deretAria", { n: barisBatang.length })}>
        {barisBatang.map((p, i) => {
          const urutan = i / Math.max(1, barisBatang.length - 1)
          return (
            <span
              key={p.t}
              title={p.psi.toFixed(3)}
              className="min-w-0 flex-1 rounded-[2px]"
              style={{ height: `${14 + Math.max(0, Math.min(1, (p.psi - skala.bawah) / skala.lebar)) * 86}%`, background: warnaPsi(p.psi, data), opacity: 0.4 + urutan * 0.6, transition: "height 500ms cubic-bezier(.22,1,.36,1)" }}
            />
          )
        })}
        {barisBatang.length === 0 && <span className="w-full text-center text-[10px]" style={{ color: TEKS3 }}>{data && tahan ? "" : t("mm.stab.menunggu")}</span>}
      </div>

      {/* alur model: Perlu latih ulang, Sedang dilatih, Kandidat diuji, Aktif */}
      <ol className="mt-3 grid grid-cols-4 gap-1" aria-label={t("mm.stab.alur")}>
        {TAHAP.map((k) => {
          const on = k === tahap
          const c = k === "perlu_latih_ulang" ? MERAH : k === "aktif" ? LIME : AMBER
          return (
            <li key={k} aria-current={on ? "step" : undefined} className="min-w-0">
              <span className="block h-[3px] rounded-full" style={{ background: on ? c : BATANG }} />
              <span className="mt-1 block break-words text-[9px] leading-[1.15]" style={{ color: on ? TEKS : TEKS3, fontWeight: on ? 600 : 400 }} title={t(`mm.stab.t.${k}`)}>
                {t(`mm.stab.t.${k}`)}
              </span>
            </li>
          )
        })}
      </ol>

      <p className="truncate pt-2.5 text-[10px]" style={{ color: TEKS2 }} title={teratas ? t("mm.stab.paling", { nama: teratas.nama, psi: teratas.psi.toFixed(2) }) : undefined}>
        {data?.model ? (
          <>
            {t("mm.stab.dilatih", { tgl: tgl(data.model.dilatih_pada), n: data.model.umur_hari })}
            <span style={{ color: TEKS3 }}> · </span>
            {data.alur.pemeriksaan_berikutnya ? t("mm.stab.cekNanti", { tgl: tgl(data.alur.pemeriksaan_berikutnya) }) : data.alur.pemeriksaan_terakhir ? t("mm.stab.cekLalu", { tgl: tgl(data.alur.pemeriksaan_terakhir) }) : t("mm.stab.belumCek")}
          </>
        ) : data ? (
          t("mm.stab.tanpaModel")
        ) : (
          "…"
        )}
      </p>
    </div>
  )
}