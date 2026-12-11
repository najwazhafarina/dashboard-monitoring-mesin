import { RefreshCw } from "lucide-react"
import type { ReactNode } from "react"

import { useBahasa } from "@/lib/bahasa"
import { cn } from "@/lib/utils"

/** Status data halaman: pil "Langsung / Offline", waktu pembaruan terakhir, dan tombol muat ulang. */
export type StatusData = { live: boolean; diperbarui: Date | null; memuat: boolean; onMuat: () => void }

function formatWaktu(d: Date, locale: string) {
  const tgl = new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", year: "numeric" }).format(d)
  return `${tgl}, ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`
}

/**
 * Kepala halaman yang sama di semua halaman.
 * Selalu ada: breadcrumb (Dasbor / nama halaman), judul, dan subjudul. Pemilih bahasa ada di kerangka aplikasi (Aplikasi.tsx).
 * Opsional per halaman: `status` (halaman yang datanya diambil dan diperbarui berkala) dan `children`
 * (kontrol khusus halaman di kanan, mis. pemilih mesin untuk halaman yang isinya bergantung pada satu mesin).
 */
export function PageHeader({ halaman, judul, sub, status, className, children }: { halaman: string; judul: string; sub?: string; status?: StatusData; className?: string; children?: ReactNode }) {
  const { t, locale } = useBahasa()
  return (
    <div className={cn("flex flex-wrap items-end justify-between gap-x-4 gap-y-4", className)}>
      {/* Di layar lebar, blok judul naik ke baris pemilih bahasa (kiri), sementara tombol-tombol tetap di bawah pemilih bahasa (kanan). */}
      <div className="lg:-mt-11">
        <nav className="text-sm">
          <span className="font-medium text-primary">{t("ov.dashboard")}</span>
          <span className="mx-1.5 text-muted-foreground">/</span>
          <span className="text-foreground">{halaman}</span>
        </nav>
        <h1 className="mt-2 text-lg font-bold text-foreground">{judul}</h1>
        {sub && <p className="mt-1 text-sm text-muted-foreground">{sub}</p>}
      </div>

      {(status || children) && (
        <div className="flex flex-wrap items-center gap-3">
          {status && (
            <div className="rounded-full border border-gray-200/80 bg-white/80 p-0.5 shadow-md backdrop-blur-xl dark:border-neutral-700/80 dark:bg-neutral-900/85">
              <div className="flex h-6 items-center gap-2.5 px-2.5">
                <span className="flex items-center gap-1.5 text-xs font-medium">
                  <span className={cn("h-1.5 w-1.5 rounded-full", status.live ? "bg-[#22c55e]" : "bg-[#ef4444]")} />
                  {status.live ? t("ov.live") : t("ov.offline")}
                </span>
                {status.diperbarui && (
                  <span className="whitespace-nowrap text-xs text-muted-foreground">
                    {t("ov.diperbarui")} <span className="font-mono">{formatWaktu(status.diperbarui, locale)}</span>
                  </span>
                )}
                <button type="button" onClick={status.onMuat} disabled={status.memuat} aria-label={t("peng.muatUlang")} className="text-muted-foreground transition-colors hover:text-foreground disabled:opacity-60">
                  <RefreshCw className={cn("h-3.5 w-3.5", status.memuat && "animate-spin")} />
                </button>
              </div>
            </div>
          )}
          {children}
        </div>
      )}
    </div>
  )
}