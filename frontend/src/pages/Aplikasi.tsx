import { useState } from "react"

import { SessionNavBar } from "@/components/ui/sidebar"
import { LanguageSelector } from "@/components/ui/language-selector"
import { PageHeader } from "@/components/ui/page-header"
import ManajemenMesin from "@/pages/ManajemenMesin"
import Overview from "@/pages/Overview"
import PengajuanAkun from "@/pages/PengajuanAkun"
import { useBahasa } from "@/lib/bahasa"
import type { Sesi } from "@/lib/api"

type Props = { sesi: Sesi; onKeluar: () => void; onSesiBerakhir: () => void }

/** Kerangka aplikasi setelah Sign in: sidebar + area halaman. Modul lain ditambahkan di sini nanti. */
export default function Aplikasi({ sesi, onKeluar, onSesiBerakhir }: Props) {
  const { t } = useBahasa()
  const [aktif, setAktif] = useState("overview")

  return (
    <div className="flex h-screen w-screen flex-row">
      <SessionNavBar sesi={sesi} aktif={aktif} onPilih={setAktif} onKeluar={onKeluar} />
      <main className="flex h-screen grow flex-col overflow-auto pl-[3.05rem]">
        {/* Ruang khusus pemilih bahasa di kanan atas, supaya isi halaman tidak pernah tertimpa. Saat dibuka, daftarnya melayang di atas halaman. */}
        <div className="relative h-12 shrink-0">
          <div className="absolute right-4 top-3 z-50">
            <LanguageSelector />
          </div>
        </div>
        {aktif === "overview" ? (
          <Overview token={sesi.token} onSesiBerakhir={onSesiBerakhir} izin={sesi.izin} onBuka={setAktif} />
        ) : aktif === "machine" && sesi.izin.includes("machine.lihat") ? (
          <ManajemenMesin token={sesi.token} onSesiBerakhir={onSesiBerakhir} izin={sesi.izin} />
        ) : aktif === "admin" && sesi.izin.includes("admin.lihat") ? (
          <PengajuanAkun token={sesi.token} onSesiBerakhir={onSesiBerakhir} />
        ) : (
          <>
            <div className="px-6 pt-2">
              <PageHeader halaman={t(`menu.${aktif}`)} judul={t(`menu.${aktif}`)} />
            </div>
            <p className="px-4 py-16 text-center text-muted-foreground">{t("app.belumDibuat", { nama: t(`menu.${aktif}`) })}</p>
          </>
        )}
      </main>
    </div>
  )
}