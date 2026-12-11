import { useState } from "react"
import { Hero } from "@/components/ui/animated-hero"
import SignIn from "@/components/ui/signin"
import Signup from "@/components/ui/signup"
import Aplikasi from "@/pages/Aplikasi"
import type { Sesi } from "@/lib/api"
import { bacaSesi, hapusSesi, simpanSesi } from "@/lib/sesi"
import { BahasaProvider, useBahasa } from "@/lib/bahasa"
import { LanguageSelector } from "@/components/ui/language-selector"

type Halaman = "beranda" | "daftar" | "masuk"

function Isi() {
  const { t } = useBahasa()
  const [halaman, setHalaman] = useState<Halaman>("beranda")
  const [sesi, setSesi] = useState<Sesi | null>(() => bacaSesi())
  const [sesiBerakhir, setSesiBerakhir] = useState(false)

  function berhasilMasuk(s: Sesi) {
    simpanSesi(s)
    setSesiBerakhir(false)
    setSesi(s)
  }

  function keluar(berakhir = false) {
    hapusSesi()
    setSesi(null)
    setHalaman(berakhir ? "masuk" : "beranda")
    setSesiBerakhir(berakhir)
  }

  // Di dalam aplikasi (setelah Sign in), pemilih bahasa punya tempat sendiri di Aplikasi.tsx.
  if (sesi) return <Aplikasi sesi={sesi} onKeluar={() => keluar()} onSesiBerakhir={() => keluar(true)} />

  let halamanAktif
  if (halaman === "daftar") halamanAktif = <Signup onMasuk={() => setHalaman("masuk")} />
  else if (halaman === "masuk")
    halamanAktif = (
      <SignIn
        onBerhasil={berhasilMasuk}
        onDaftar={() => setHalaman("daftar")}
        pesan={sesiBerakhir ? t("sesi.berakhir") : undefined}
      />
    )
  else
    halamanAktif = (
      <div className="flex h-screen items-center overflow-hidden">
        <Hero onDaftar={() => setHalaman("daftar")} onMasuk={() => setHalaman("masuk")} />
      </div>
    )

  return (
    <>
      <div className="fixed right-4 top-4 z-50">
        <LanguageSelector />
      </div>
      {halamanAktif}
    </>
  )
}

function App() {
  return (
    <BahasaProvider>
      <Isi />
    </BahasaProvider>
  )
}

export default App
