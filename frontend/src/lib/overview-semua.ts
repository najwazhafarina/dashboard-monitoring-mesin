import { ambilOverview, type DataOverview } from "@/lib/api"

/** Periode (hari) untuk grafik yang membandingkan semua mesin: Pareto Downtime. */
export const PERIODE_HARI = 7

const UMUR_CACHE_MS = 15_000
let cache: { token: string; waktu: number; janji: Promise<DataOverview> } | null = null

/**
 * Ringkasan SEMUA mesin (tanpa filter mesin) untuk periode PERIODE_HARI.
 * Beberapa grafik di Overview (Matriks Health vs Risk, Pareto Downtime) memerlukannya, jadi panggilan yang
 * berdekatan memakai satu permintaan yang sama supaya tidak membebani /api/overview dua kali.
 */
export function ambilOverviewSemua(token: string): Promise<DataOverview> {
  if (cache && cache.token === token && Date.now() - cache.waktu < UMUR_CACHE_MS) return cache.janji
  const janji = ambilOverview(token, { hari: PERIODE_HARI })
  cache = { token, waktu: Date.now(), janji }
  janji.catch(() => {
    if (cache?.janji === janji) cache = null
  })
  return janji
}