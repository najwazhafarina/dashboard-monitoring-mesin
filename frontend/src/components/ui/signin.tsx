import { useState } from "react"
import { Loader2 } from "lucide-react"

import { Button, Card, CardContent, Input, Kolom, Logo } from "@/components/ui/form-kit"
import { masuk, type Sesi } from "@/lib/api"
import { useBahasa } from "@/lib/bahasa"

type Props = {
  onBerhasil: (sesi: Sesi) => void
  onDaftar?: () => void
  /** Pesan informasi di atas form, mis. sesi berakhir. */
  pesan?: string
}

export default function SignIn({ onBerhasil, onDaftar, pesan }: Props) {
  const { t } = useBahasa()
  const [identitas, setIdentitas] = useState("")
  const [password, setPassword] = useState("")
  const [galat, setGalat] = useState<string | null>(null)
  const [mengirim, setMengirim] = useState(false)

  async function kirim(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!identitas.trim() || !password) {
      setGalat(t("masuk.isiSemua"))
      return
    }
    setMengirim(true)
    setGalat(null)
    try {
      onBerhasil(await masuk(identitas, password))
    } catch (err) {
      setGalat(err instanceof Error ? err.message : t("masuk.gagal"))
      setMengirim(false)
    }
  }

  return (
    <div className="flex items-center justify-center min-h-screen">
      <div className="flex flex-1 flex-col justify-center px-4 py-10 lg:px-6">
        <div className="sm:mx-auto sm:w-full sm:max-w-md">
          <Logo className="mx-auto h-10 w-10 text-primary" aria-hidden={true} />
          <h3 className="mt-2 text-center text-base font-bold text-foreground dark:text-foreground">{t("masuk.judul")}</h3>
        </div>

        <Card className="mt-4 sm:mx-auto sm:w-full sm:max-w-md">
          <CardContent>
            <form onSubmit={kirim} noValidate className="space-y-4">
              {pesan && <p className="text-sm text-muted-foreground dark:text-muted-foreground">{pesan}</p>}

              <Kolom id="identitas-masuk" label={t("masuk.identitas")}>
                <Input
                  type="text"
                  id="identitas-masuk"
                  name="username"
                  autoComplete="username"
                  placeholder={t("masuk.contohEmail")}
                  className="mt-2"
                  value={identitas}
                  onChange={(e) => setIdentitas(e.target.value)}
                  aria-invalid={!!galat}
                />
              </Kolom>

              <Kolom id="password-masuk" label={t("masuk.password")}>
                <Input
                  type="password"
                  id="password-masuk"
                  name="password"
                  autoComplete="current-password"
                  placeholder={t("masuk.password")}
                  className="mt-2"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  aria-invalid={!!galat}
                />
              </Kolom>

              {galat && (
                <p role="alert" className="text-sm text-destructive">
                  {galat}
                </p>
              )}

              <Button type="submit" disabled={mengirim} className="mt-4 w-full py-2 font-medium">
                {mengirim && <Loader2 className="animate-spin" aria-hidden={true} />}
                {mengirim ? t("masuk.memeriksa") : t("masuk.judul")}
              </Button>
            </form>
          </CardContent>
        </Card>

        <p className="mt-6 text-center text-sm text-muted-foreground dark:text-muted-foreground">
          {t("masuk.belumPunya")}{" "}
          <button
            type="button"
            onClick={onDaftar}
            className="font-medium text-primary hover:text-primary/90 dark:text-primary hover:dark:text-primary/90"
          >
            {t("hero.daftar")}
          </button>
        </p>
      </div>
    </div>
  )
}