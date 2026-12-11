import * as React from "react"
import { useState } from "react"
import { CheckCircle2, Loader2 } from "lucide-react"

import AnimatedDropdown from "@/components/ui/animated-dropdown"
import { Button, Card, CardContent, Input, Kolom, Logo } from "@/components/ui/form-kit"
import { ajukanAkun } from "@/lib/api"
import { useBahasa, type Terjemah } from "@/lib/bahasa"
import { roleItems } from "@/lib/roles"

/* ---------- form Request an Account ---------- */

type Isian = {
  nama: string
  email: string
  departemen: string
  jabatan: string
  role: string
  password: string
  konfirmasi: string
}
type Galat = Partial<Record<keyof Isian, string>>

const AWAL: Isian = { nama: "", email: "", departemen: "", jabatan: "", role: "", password: "", konfirmasi: "" }

function periksa(v: Isian, t: Terjemah): Galat {
  const g: Galat = {}
  if (v.nama.trim().length < 2) g.nama = t("galat.nama")
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v.email.trim())) g.email = t("galat.email")
  if (!v.departemen.trim()) g.departemen = t("galat.departemen")
  if (!v.jabatan.trim()) g.jabatan = t("galat.jabatan")
  if (!v.role) g.role = t("galat.role")
  if (v.password.length < 8) g.password = t("galat.password")
  if (v.konfirmasi !== v.password) g.konfirmasi = t("galat.konfirmasi")
  return g
}

export default function Signup({ onMasuk }: { onMasuk?: () => void }) {
  const { t } = useBahasa()
  const [isian, setIsian] = useState<Isian>(AWAL)
  const [galat, setGalat] = useState<Galat>({})
  const [mengirim, setMengirim] = useState(false)
  const [galatServer, setGalatServer] = useState<string | null>(null)
  const [terkirim, setTerkirim] = useState(false)

  const isi = (k: keyof Isian, nilai: string) => {
    setIsian((s) => ({ ...s, [k]: nilai }))
    setGalat((s) => ({ ...s, [k]: undefined }))
  }
  const ubah = (k: keyof Isian) => (e: React.ChangeEvent<HTMLInputElement>) => isi(k, e.target.value)

  async function kirim(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const g = periksa(isian, t)
    setGalat(g)
    if (Object.keys(g).length > 0) return
    setMengirim(true)
    setGalatServer(null)
    try {
      await ajukanAkun({
        full_name: isian.nama.trim(),
        email: isian.email.trim(),
        department: isian.departemen.trim(),
        job_title: isian.jabatan.trim(),
        requested_role: isian.role,
        password: isian.password,
      })
      setTerkirim(true)
    } catch (err) {
      setGalatServer(err instanceof Error ? err.message : t("daftar.gagalKirim"))
    } finally {
      setMengirim(false)
    }
  }

  if (terkirim) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="flex flex-1 flex-col justify-center px-4 py-10 lg:px-6">
          <div className="sm:mx-auto sm:w-full sm:max-w-md">
            <Logo className="mx-auto h-10 w-10 text-primary" aria-hidden={true} />
            <h3 className="mt-2 text-center text-base font-bold text-foreground dark:text-foreground">
              {t("daftar.terkirim")}
            </h3>
          </div>
          <Card className="mt-4 sm:mx-auto sm:w-full sm:max-w-md">
            <CardContent className="space-y-4 px-6 text-center">
              <CheckCircle2 className="mx-auto h-10 w-10 text-primary" aria-hidden={true} />
              <p className="text-sm text-muted-foreground dark:text-muted-foreground">
                {t("daftar.terkirimIsi", { email: isian.email.trim() })}
              </p>
              <Button type="button" className="w-full py-2 font-medium" onClick={onMasuk}>
                {t("daftar.keMasuk")}
              </Button>
            </CardContent>
          </Card>
        </div>
      </div>
    )
  }

  return (
    <div className="flex items-center justify-center min-h-screen">
      <div className="flex flex-1 flex-col justify-center px-4 py-6 lg:px-6">
        <div className="sm:mx-auto sm:w-full sm:max-w-2xl">
          <Logo className="mx-auto h-10 w-10 text-primary" aria-hidden={true} />
          <h3 className="mt-2 text-center text-base font-bold text-foreground dark:text-foreground">
            {t("daftar.judul")}
          </h3>
        </div>

        <Card className="mt-4 sm:mx-auto sm:w-full sm:max-w-2xl">
          <CardContent>
            <form onSubmit={kirim} noValidate className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-2">
<Kolom id="nama-daftar" label={t("daftar.nama")} galat={galat.nama}>
                <Input
                  type="text"
                  id="nama-daftar"
                  name="nama"
                  autoComplete="name"
                  placeholder={t("daftar.nama")}
                  className="mt-2"
                  value={isian.nama}
                  onChange={ubah("nama")}
                  aria-invalid={!!galat.nama}
                />
              </Kolom>
<Kolom id="email-daftar" label={t("daftar.email")} galat={galat.email}>
                <Input
                  type="email"
                  id="email-daftar"
                  name="email"
                  autoComplete="email"
                  placeholder={t("masuk.contohEmail")}
                  className="mt-2"
                  value={isian.email}
                  onChange={ubah("email")}
                  aria-invalid={!!galat.email}
                />
              </Kolom>
</div>

<div className="grid gap-4 sm:grid-cols-2">
<Kolom id="departemen-daftar" label={t("daftar.departemen")} galat={galat.departemen}>
                <Input
                  type="text"
                  id="departemen-daftar"
                  name="departemen"
                  autoComplete="organization"
                  placeholder={t("daftar.departemen")}
                  className="mt-2"
                  value={isian.departemen}
                  onChange={ubah("departemen")}
                  aria-invalid={!!galat.departemen}
                />
              </Kolom>
<Kolom id="jabatan-daftar" label={t("daftar.jabatan")} galat={galat.jabatan}>
                <Input
                  type="text"
                  id="jabatan-daftar"
                  name="jabatan"
                  autoComplete="organization-title"
                  placeholder={t("daftar.jabatan")}
                  className="mt-2"
                  value={isian.jabatan}
                  onChange={ubah("jabatan")}
                  aria-invalid={!!galat.jabatan}
                />
              </Kolom>
</div>

<Kolom id="role-daftar" label={t("daftar.role")} galat={galat.role}>
                <div className="mt-2">
                  <AnimatedDropdown
                    id="role-daftar"
                    fullWidth
                    items={roleItems(t)}
                    text={t("daftar.pilihRole")}
                    value={isian.role}
                    onChange={(v) => isi("role", v)}
                    invalid={!!galat.role}
                    buttonClassName="h-9 px-3 font-normal"
                  />
                </div>
              </Kolom>

<div className="grid gap-4 sm:grid-cols-2">
<Kolom id="password-daftar" label={t("daftar.password")} galat={galat.password}>
                <Input
                  type="password"
                  id="password-daftar"
                  name="password"
                  autoComplete="new-password"
                  placeholder={t("daftar.minPassword")}
                  className="mt-2"
                  value={isian.password}
                  onChange={ubah("password")}
                  aria-invalid={!!galat.password}
                />
              </Kolom>
<Kolom id="konfirmasi-daftar" label={t("daftar.konfirmasi")} galat={galat.konfirmasi}>
                <Input
                  type="password"
                  id="konfirmasi-daftar"
                  name="konfirmasi"
                  autoComplete="new-password"
                  placeholder={t("daftar.ulangi")}
                  className="mt-2"
                  value={isian.konfirmasi}
                  onChange={ubah("konfirmasi")}
                  aria-invalid={!!galat.konfirmasi}
                />
              </Kolom>
</div>

{galatServer && (
                <p role="alert" className="text-sm text-destructive">
                  {galatServer}
                </p>
              )}

              <Button type="submit" disabled={mengirim} className="mt-4 w-full py-2 font-medium">
                {mengirim && <Loader2 className="animate-spin" aria-hidden={true} />}
                {mengirim ? t("daftar.mengirim") : t("daftar.kirim")}
              </Button>

              <p className="text-center text-xs text-muted-foreground dark:text-muted-foreground">
                {t("daftar.catatan")}
              </p>
            </form>
          </CardContent>
        </Card>

        <p className="mt-6 text-center text-sm text-muted-foreground dark:text-muted-foreground">
          {t("daftar.sudahPunya")}{" "}
          <button
            type="button"
            onClick={onMasuk}
            className="font-medium text-primary hover:text-primary/90 dark:text-primary hover:dark:text-primary/90"
          >
            {t("masuk.judul")}
          </button>
        </p>
      </div>
    </div>
  )
}