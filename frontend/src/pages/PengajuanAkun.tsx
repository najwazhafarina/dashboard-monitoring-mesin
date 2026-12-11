import { useCallback, useEffect, useRef, useState } from "react"
import { Loader2, RefreshCw } from "lucide-react"

import { PageHeader } from "@/components/ui/page-header"
import AnimatedDropdown from "@/components/ui/animated-dropdown"
import { Button, Card, Input } from "@/components/ui/form-kit"
import { GalatApi, daftarPengajuan, setujuiPengajuan, tolakPengajuan, type Pengajuan, type StatusPengajuan } from "@/lib/api"
import { useBahasa } from "@/lib/bahasa"
import { roleItems, namaRoleT } from "@/lib/roles"
import { cn } from "@/lib/utils"

type Filter = StatusPengajuan | "semua"

const TAB: Filter[] = ["pending", "approved", "rejected", "semua"]

const GAYA: Record<StatusPengajuan, string> = {
  pending: "bg-orange-100 text-orange-700 dark:bg-orange-950 dark:text-orange-300",
  approved: "bg-green-100 text-green-700 dark:bg-green-950 dark:text-green-300",
  rejected: "bg-red-600 text-white dark:bg-red-600 dark:text-white",
}

function tanggal(iso: string | null, locale: string) {
  if (!iso) return ""
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" })
}

type Props = { token: string; onSesiBerakhir: () => void }

export default function PengajuanAkun({ token, onSesiBerakhir }: Props) {
  const { t, locale } = useBahasa()
  const items = roleItems(t)
  const namaRole = (k: string | null | undefined) => namaRoleT(k, t)
  const [filter, setFilter] = useState<Filter>("pending")
  const [data, setData] = useState<{ pending: number; items: Pengajuan[] } | null>(null)
  const [memuat, setMemuat] = useState(true)
  const [galat, setGalat] = useState<string | null>(null)
  const [info, setInfo] = useState<string | null>(null)
  const [sibuk, setSibuk] = useState<number | null>(null)
  const [peran, setPeran] = useState<Record<number, string>>({})
  const [tolakId, setTolakId] = useState<number | null>(null)
  const [alasan, setAlasan] = useState("")
  const [galatAlasan, setGalatAlasan] = useState<string | null>(null)

  const berakhir = useRef(onSesiBerakhir)
  berakhir.current = onSesiBerakhir

  /** Mengembalikan pesan galat, atau null bila sesi berakhir (token ditolak backend, pengguna dikembalikan ke Sign in). */
  const tangani = useCallback((e: unknown) => {
    if (e instanceof GalatApi && e.status === 401) {
      berakhir.current()
      return null
    }
    return e instanceof Error ? e.message : t("peng.galatUmum")
  }, [t])

  const muat = useCallback(async () => {
    setMemuat(true)
    setGalat(null)
    try {
      setData(await daftarPengajuan(token, filter === "semua" ? undefined : filter))
    } catch (e) {
      const m = tangani(e)
      if (m) setGalat(m)
    } finally {
      setMemuat(false)
    }
  }, [token, filter, tangani])

  useEffect(() => {
    void muat()
  }, [muat])

  async function setujui(p: Pengajuan) {
    const role = peran[p.request_id] ?? p.requested_role
    setSibuk(p.request_id)
    setGalat(null)
    setInfo(null)
    try {
      const r = await setujuiPengajuan(token, p.request_id, role)
      setInfo(t("peng.infoDisetujui", { nama: p.full_name, username: r.username, role: r.role_tampil }))
      await muat()
    } catch (e) {
      const m = tangani(e)
      if (m) setGalat(m)
    } finally {
      setSibuk(null)
    }
  }

  async function tolak(p: Pengajuan) {
    if (alasan.trim().length < 3) {
      setGalatAlasan(t("peng.alasanWajib"))
      return
    }
    setSibuk(p.request_id)
    setGalat(null)
    setInfo(null)
    try {
      await tolakPengajuan(token, p.request_id, alasan.trim())
      setInfo(t("peng.infoDitolak", { nama: p.full_name }))
      setTolakId(null)
      setAlasan("")
      await muat()
    } catch (e) {
      const m = tangani(e)
      if (m) setGalat(m)
    } finally {
      setSibuk(null)
    }
  }

  const jumlahPending = data?.pending ?? 0

  return (
    <>
    <div className="px-6 pt-2">
      <PageHeader halaman={t("menu.admin")} judul={t("peng.judul")} sub={t("peng.petunjuk")} />
    </div>
    <div className="mx-auto w-full max-w-3xl px-4 py-6">
      <div className="flex flex-wrap items-start justify-end gap-3">
        <div className="flex items-center gap-2">
          <span className={cn("rounded-full px-3 py-1 text-xs font-medium", jumlahPending > 0 ? GAYA.pending : "bg-muted text-muted-foreground")}>
            {t("peng.pending", { n: jumlahPending })}
          </span>
          <Button variant="outline" size="icon" onClick={() => void muat()} disabled={memuat} aria-label={t("peng.muatUlang")}>
            <RefreshCw className={cn(memuat && "animate-spin")} />
          </Button>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap gap-2">
        {TAB.map((nilai) => (
          <Button key={nilai} size="sm" variant={filter === nilai ? "default" : "ghost"} onClick={() => setFilter(nilai)}>
            {t(`tab.${nilai}`)}
          </Button>
        ))}
      </div>

      {info && (
        <p role="status" className="mt-4 rounded-md bg-green-100 px-3 py-2 text-sm text-green-700 dark:bg-green-950 dark:text-green-300">
          {info}
        </p>
      )}
      {galat && (
        <p role="alert" className="mt-4 text-sm text-destructive">
          {galat}
        </p>
      )}

      <Card className="mt-4 gap-0 py-0">
        {memuat && !data && (
          <p className="flex items-center gap-2 px-6 py-6 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> {t("peng.memuat")}
          </p>
        )}
        {data && data.items.length === 0 && <p className="px-6 py-6 text-sm text-muted-foreground">{t("peng.kosong")}</p>}

        {data?.items.map((p) => {
          const rolePilih = peran[p.request_id] ?? p.requested_role
          return (
            <div key={p.request_id} className="border-b px-6 py-4 last:border-b-0">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="font-semibold text-foreground">{p.full_name}</p>
                  <p className="mt-0.5 text-sm text-muted-foreground">
                    {p.department} · {p.job_title} · {t("peng.requested")} {namaRole(p.requested_role)}
                  </p>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    {p.email} · {t("peng.diajukan")} {tanggal(p.created_at, locale)}
                  </p>
                </div>
                <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-medium", GAYA[p.status])}>{t(`tab.${p.status}`)}</span>
              </div>

              {p.status === "pending" && (
                <>
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <span className="text-sm text-muted-foreground">{t("peng.roleDisetujui")}</span>
                    <AnimatedDropdown
                      items={items}
                      value={rolePilih}
                      onChange={(v) => setPeran((s) => ({ ...s, [p.request_id]: v }))}
                      buttonClassName="h-9 px-3 font-normal"
                    />
                    <div className="ml-auto flex gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={sibuk !== null}
                        onClick={() => {
                          setTolakId(p.request_id)
                          setAlasan("")
                          setGalatAlasan(null)
                        }}
                      >
                        {t("peng.reject")}
                      </Button>
                      <Button size="sm" disabled={sibuk !== null} onClick={() => void setujui(p)}>
                        {sibuk === p.request_id && tolakId !== p.request_id && <Loader2 className="animate-spin" />}
                        {t("peng.approve")}
                      </Button>
                    </div>
                  </div>
                  {rolePilih !== p.requested_role && (
                    <p className="mt-2 text-xs text-orange-700 dark:text-orange-300">
                      {t("peng.berbeda", { diajukan: namaRole(p.requested_role), dipilih: namaRole(rolePilih) })}
                    </p>
                  )}
                  {tolakId === p.request_id && (
                    <div className="mt-3 space-y-2">
                      <Input
                        value={alasan}
                        onChange={(e) => {
                          setAlasan(e.target.value)
                          setGalatAlasan(null)
                        }}
                        placeholder={t("peng.alasanContoh")}
                        aria-invalid={!!galatAlasan}
                      />
                      {galatAlasan && (
                        <p role="alert" className="text-xs text-destructive">
                          {galatAlasan}
                        </p>
                      )}
                      <div className="flex gap-2">
                        <Button variant="destructive" size="sm" disabled={sibuk !== null} onClick={() => void tolak(p)}>
                          {sibuk === p.request_id && <Loader2 className="animate-spin" />}
                          {t("peng.kirimTolak")}
                        </Button>
                        <Button variant="ghost" size="sm" disabled={sibuk !== null} onClick={() => setTolakId(null)}>
                          {t("peng.batal")}
                        </Button>
                      </div>
                    </div>
                  )}
                </>
              )}

              {p.status === "approved" && (
                <p className="mt-2 text-sm text-muted-foreground">
                  {t("peng.disetujuiSebagai", { role: p.approved_role_tampil ?? namaRole(p.approved_role) })}
                  {p.approved_role !== p.requested_role && ` ${t("peng.diajukanSebagai", { role: namaRole(p.requested_role) })}`} · username {p.created_username} ·{" "}
                  {tanggal(p.reviewed_at, locale)} {t("peng.oleh")} {p.reviewed_by_username}
                </p>
              )}
              {p.status === "rejected" && (
                <p className="mt-2 text-sm text-muted-foreground">
                  {t("peng.alasan")} {p.reject_reason} · {tanggal(p.reviewed_at, locale)} {t("peng.oleh")} {p.reviewed_by_username}
                </p>
              )}
            </div>
          )
        })}
      </Card>
    </div>
    </>
  )
}