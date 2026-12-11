import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react"
import { LOCALE, terjemah } from "@/lib/teks"

export type KodeBahasa = "id" | "en" | "ja"
export type Terjemah = (kunci: string, nilai?: Record<string, string | number>) => string

const KUNCI = "sigap.bahasa"
const BAWAAN: KodeBahasa = "id"

function baca(): KodeBahasa {
  try {
    const v = localStorage.getItem(KUNCI)
    return v === "id" || v === "en" || v === "ja" ? v : BAWAAN
  } catch {
    return BAWAAN
  }
}

/** Bahasa yang sedang aktif, untuk kode di luar komponen (mis. pesan galat dari lib/api.ts). */
let bahasaSekarang: KodeBahasa = baca()
export const tSekarang: Terjemah = (kunci, nilai) => terjemah(bahasaSekarang, kunci, nilai)

type Nilai = { bahasa: KodeBahasa; setBahasa: (b: KodeBahasa) => void; t: Terjemah; locale: string }

const BahasaContext = createContext<Nilai>({
  bahasa: BAWAAN,
  setBahasa: () => {},
  t: (kunci, nilai) => terjemah(BAWAAN, kunci, nilai),
  locale: LOCALE[BAWAAN],
})

/** Menyimpan bahasa pilihan pengguna, mengingatnya setelah halaman dimuat ulang, dan menyediakan fungsi terjemahan t(). */
export function BahasaProvider({ children }: { children: ReactNode }) {
  const [bahasa, setBahasaState] = useState<KodeBahasa>(baca)
  bahasaSekarang = bahasa

  useEffect(() => {
    document.documentElement.lang = bahasa
  }, [bahasa])

  const setBahasa = useCallback((b: KodeBahasa) => {
    setBahasaState(b)
    try {
      localStorage.setItem(KUNCI, b)
    } catch {
      /* penyimpanan tidak tersedia: pilihan hanya berlaku selama halaman terbuka */
    }
  }, [])

  const t = useCallback<Terjemah>((kunci, nilai) => terjemah(bahasa, kunci, nilai), [bahasa])
  const nilai = useMemo(() => ({ bahasa, setBahasa, t, locale: LOCALE[bahasa] }), [bahasa, setBahasa, t])

  return <BahasaContext.Provider value={nilai}>{children}</BahasaContext.Provider>
}

export const useBahasa = () => useContext(BahasaContext)
