import type { Sesi } from "@/lib/api"

const KUNCI = "sigap.sesi"

export function bacaSesi(): Sesi | null {
  try {
    const mentah = localStorage.getItem(KUNCI)
    return mentah ? (JSON.parse(mentah) as Sesi) : null
  } catch {
    return null
  }
}

export function simpanSesi(sesi: Sesi) {
  try {
    localStorage.setItem(KUNCI, JSON.stringify(sesi))
  } catch {
    /* penyimpanan tidak tersedia: sesi hanya hidup selama halaman terbuka */
  }
}

export function hapusSesi() {
  try {
    localStorage.removeItem(KUNCI)
  } catch {
    /* abaikan */
  }
}
