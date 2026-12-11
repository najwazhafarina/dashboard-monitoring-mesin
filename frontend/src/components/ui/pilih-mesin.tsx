import { useEffect, useId, useLayoutEffect, useRef, useState } from "react"
import { createPortal } from "react-dom"
import { AnimatePresence, motion } from "framer-motion"
import { Check, ChevronDown } from "lucide-react"

import { LIME } from "@/components/ui/bento"

/**
 * Dropdown pemilih mesin untuk kartu-kartu gelap di Manajemen Mesin (Tren Health Index, Stabilitas model).
 * Daftar yang terbuka digambar lewat portal ke <body> dengan posisi fixed, supaya tidak terpotong oleh kotak
 * yang memakai overflow-hidden. Bisa dipakai dengan papan ketik: panah, Enter, Esc.
 */

const TEKS = "#e7ecf5"
const TEKS2 = "rgba(231,236,245,.66)"
const TEKS3 = "rgba(231,236,245,.44)"
const LEBAR = 240

export type OpsiMesin = {
  id: number
  kode: string
  nama?: string
  /** Angka di sisi kanan tiap baris (mis. skor kesehatan). Tidak diisi = tidak ditampilkan. */
  nilai?: number | null
  /** Warna titik status. Tidak diisi = tanpa titik. */
  warna?: string
}

type Props = { opsi: OpsiMesin[]; aktifId: number; onPilih: (id: number) => void; label: string; nf?: (v: number) => string }

export function PilihMesin({ opsi, aktifId, onPilih, label, nf = (v) => String(Math.round(v)) }: Props) {
  const [buka, setBuka] = useState(false)
  const [sorot, setSorot] = useState(0)
  const [posisi, setPosisi] = useState<{ left: number; top: number } | null>(null)
  const tombol = useRef<HTMLButtonElement>(null)
  const daftar = useRef<HTMLUListElement>(null)
  const idDaftar = useId()
  const dipilih = opsi.find((o) => o.id === aktifId) ?? opsi[0]

  const ukur = () => {
    const r = tombol.current?.getBoundingClientRect()
    if (!r) return
    setPosisi({ left: Math.max(8, Math.min(r.left, window.innerWidth - LEBAR - 8)), top: r.bottom + 6 })
  }

  useLayoutEffect(() => {
    if (buka) ukur()
  }, [buka])

  useEffect(() => {
    if (!buka) return
    const luar = (e: MouseEvent) => {
      const n = e.target as Node
      if (!tombol.current?.contains(n) && !daftar.current?.contains(n)) setBuka(false)
    }
    // halaman digulir atau diubah ukurannya: tutup saja, lebih aman daripada daftar yang melayang lepas dari tombolnya
    const tutup = (e: Event) => {
      if (e.type === "scroll" && daftar.current?.contains(e.target as Node)) return
      setBuka(false)
    }
    document.addEventListener("mousedown", luar)
    window.addEventListener("scroll", tutup, true)
    window.addEventListener("resize", tutup)
    return () => {
      document.removeEventListener("mousedown", luar)
      window.removeEventListener("scroll", tutup, true)
      window.removeEventListener("resize", tutup)
    }
  }, [buka])

  const bukaDaftar = () => {
    setSorot(Math.max(0, opsi.findIndex((o) => o.id === aktifId)))
    setBuka(true)
  }
  const pilih = (id: number) => {
    onPilih(id)
    setBuka(false)
    tombol.current?.focus()
  }
  const onTombol = (e: React.KeyboardEvent) => {
    if (!buka) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault()
        bukaDaftar()
      }
      return
    }
    if (e.key === "Escape" || e.key === "Tab") {
      if (e.key === "Escape") e.preventDefault()
      setBuka(false)
    } else if (e.key === "ArrowDown") {
      e.preventDefault()
      setSorot((i) => (i + 1) % opsi.length)
    } else if (e.key === "ArrowUp") {
      e.preventDefault()
      setSorot((i) => (i - 1 + opsi.length) % opsi.length)
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault()
      if (opsi[sorot]) pilih(opsi[sorot].id)
    }
  }

  if (!dipilih) return null
  return (
    <>
      <button
        ref={tombol}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={buka}
        aria-controls={idDaftar}
        aria-label={`${label}: ${dipilih.kode}`}
        onClick={() => (buka ? setBuka(false) : bukaDaftar())}
        onKeyDown={onTombol}
        className="flex shrink-0 items-center gap-2 rounded-full py-1.5 pl-3 pr-2.5 outline-none transition-colors hover:brightness-125 focus-visible:ring-2"
        style={{ background: "#18213a", boxShadow: `0 0 0 1px ${buka ? LIME : "rgba(255,255,255,.12)"}` }}
      >
        {dipilih.warna && <span className="size-2 rounded-full" style={{ background: dipilih.warna }} aria-hidden />}
        <span className="font-mono text-[12px] font-semibold" style={{ color: TEKS }}>{dipilih.kode}</span>
        <ChevronDown className="size-3.5 transition-transform" style={{ color: TEKS2, transform: buka ? "rotate(180deg)" : "none" }} aria-hidden />
      </button>
      {createPortal(
        <AnimatePresence>
          {buka && posisi && (
            <motion.ul
              ref={daftar}
              id={idDaftar}
              role="listbox"
              aria-label={label}
              aria-activedescendant={`${idDaftar}-${sorot}`}
              initial={{ opacity: 0, y: -4, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -4, scale: 0.98 }}
              transition={{ duration: 0.14 }}
              className="fixed z-[100] max-h-64 origin-top-left overflow-y-auto rounded-xl p-1 shadow-xl"
              style={{ left: posisi.left, top: posisi.top, width: LEBAR, background: "#121a2e", border: "1px solid rgba(255,255,255,.12)" }}
            >
              <li className="px-2.5 pb-1.5 pt-1 text-[10px] font-semibold uppercase tracking-wider" style={{ color: TEKS3 }} role="presentation">
                {label}
              </li>
              {opsi.map((o, i) => {
                const aktif = o.id === dipilih.id
                return (
                  <li
                    key={o.id}
                    id={`${idDaftar}-${i}`}
                    role="option"
                    aria-selected={aktif}
                    onMouseEnter={() => setSorot(i)}
                    onClick={() => pilih(o.id)}
                    className="flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2"
                    style={{ background: i === sorot ? "rgba(255,255,255,.06)" : "transparent" }}
                  >
                    {o.warna && <span className="size-2 shrink-0 rounded-full" style={{ background: o.warna }} aria-hidden />}
                    <span className="min-w-0 flex-1">
                      <span className="block font-mono text-[12px] font-semibold" style={{ color: aktif ? LIME : TEKS }}>{o.kode}</span>
                      {o.nama && <span className="block truncate text-[10px]" style={{ color: TEKS3 }}>{o.nama}</span>}
                    </span>
                    {o.nilai !== undefined && (
                      <span className="font-mono text-[11px] tabular-nums" style={{ color: o.warna ?? TEKS2 }}>{o.nilai == null ? "–" : nf(o.nilai)}</span>
                    )}
                    <Check className="size-3.5 shrink-0" style={{ color: LIME, opacity: aktif ? 1 : 0 }} aria-hidden />
                  </li>
                )
              })}
            </motion.ul>
          )}
        </AnimatePresence>,
        document.body,
      )}
    </>
  )
}