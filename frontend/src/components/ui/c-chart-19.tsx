"use client"

/**
 * Donut chart (recharts) dengan gaya template c-chart-19: potongan membulat, jarak antar potongan, gradasi halus, dan bayangan lembut.
 * Dua bentuk:
 *  - DonutKondisi: versi kecil yang bisa dipakai ulang (dipakai KondisiMesinDonut di Overview), warna dikirim lewat data.
 *  - Pattern (default export): contoh dari template, memakai palet --chart-1 sampai --chart-5 di index.css.
 */
import * as React from "react"
import { Cell, Label, Pie, PieChart } from "recharts"

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { cn } from "@/lib/utils"

export type SegmenDonut = { label: string; value: number; color: string }

type DonutKondisiProps<T extends SegmenDonut> = {
  data: T[]
  /** Diameter donut dalam piksel. */
  size?: number
  /** Label segmen yang sedang disorot (dari luar, mis. legenda). Segmen lain diredupkan. */
  activeLabel?: string | null
  /** Dipanggil saat kursor masuk ke sebuah potongan (T) atau keluar (null). */
  onSegmentHover?: (segment: T | null) => void
  /** Isi tengah donut (angka total, dsb.). */
  centerContent?: React.ReactNode
  className?: string
}

export function DonutKondisi<T extends SegmenDonut>({ data, size = 112, activeLabel = null, onSegmentHover, centerContent, className }: DonutKondisiProps<T>) {
  const uid = React.useId().replace(/:/g, "")
  const rows = React.useMemo(() => data.filter((d) => d.value > 0), [data])
  const config = React.useMemo(
    () => Object.fromEntries(rows.map((d, i) => [`s${i}`, { label: d.label, color: d.color }])) as ChartConfig,
    [rows],
  )
  const outer = Math.round(size * 0.43)
  const inner = Math.round(size * 0.31)

  return (
    <div className={cn("relative", className)} style={{ width: size, height: size }} onMouseLeave={() => onSegmentHover?.(null)}>
      <ChartContainer config={config} className="aspect-square h-full w-full">
        <PieChart accessibilityLayer>
          <defs>
            <filter id={`${uid}-bayangan`} x="-20%" y="-20%" width="140%" height="140%">
              <feDropShadow dx="0" dy="3" stdDeviation="2.5" floodOpacity="0.18" />
            </filter>
            {rows.map((d, i) => (
              <linearGradient key={i} id={`${uid}-g${i}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={d.color} stopOpacity={1} />
                <stop offset="100%" stopColor={d.color} stopOpacity={1} />
              </linearGradient>
            ))}
          </defs>
          <Pie
            data={rows}
            dataKey="value"
            nameKey="label"
            startAngle={90}
            endAngle={-270}
            innerRadius={inner}
            outerRadius={outer}
            cornerRadius={5}
            paddingAngle={3}
            stroke="hsl(var(--card))"
            strokeWidth={2}
            style={{ filter: `url(#${uid}-bayangan)` }}
            onMouseEnter={(_: unknown, i: number) => onSegmentHover?.(rows[i])}
            onMouseLeave={() => onSegmentHover?.(null)}
          >
            {rows.map((d, i) => (
              <Cell
                key={d.label}
                fill={`url(#${uid}-g${i})`}
                opacity={activeLabel && activeLabel !== d.label ? 0.35 : 1}
                style={{ transition: "opacity .2s ease-out", cursor: "pointer" }}
              />
            ))}
          </Pie>
        </PieChart>
      </ChartContainer>
      {centerContent && (
        <div
          className="pointer-events-none absolute left-1/2 top-1/2 flex -translate-x-1/2 -translate-y-1/2 flex-col items-center justify-center"
          style={{ width: inner * 2 - 4, height: inner * 2 - 4 }}
        >
          {centerContent}
        </div>
      )}
    </div>
  )
}

/* ---------- Contoh dari template (Traffic Sources) ---------- */

const chartData = [
  { source: "direct", visits: 4200 },
  { source: "search", visits: 3600 },
  { source: "social", visits: 2800 },
  { source: "email", visits: 1900 },
  { source: "referral", visits: 1400 },
]
const total = chartData.reduce((s, d) => s + d.visits, 0)

const chartConfig = {
  visits: { label: "Visits" },
  direct: { label: "Direct", color: "hsl(var(--chart-1))" },
  search: { label: "Search", color: "hsl(var(--chart-2))" },
  social: { label: "Social", color: "hsl(var(--chart-3))" },
  email: { label: "Email", color: "hsl(var(--chart-4))" },
  referral: { label: "Referral", color: "hsl(var(--chart-5))" },
} satisfies ChartConfig

export function Pattern() {
  return (
    <Card className="w-full max-w-xs">
      <CardHeader className="items-center pb-0">
        <CardTitle>Traffic Sources</CardTitle>
        <CardDescription>Where your visitors come from</CardDescription>
      </CardHeader>
      <CardContent className="flex-1 pb-0">
        <ChartContainer config={chartConfig} className="mx-auto aspect-square max-h-[280px]">
          <PieChart accessibilityLayer>
            <defs>
              <filter id="chart19-3d" x="-20%" y="-20%" width="140%" height="140%">
                <feDropShadow dx="0" dy="8" stdDeviation="5" floodOpacity="0.2" />
              </filter>
              {chartData.map((d, i) => (
                <linearGradient key={d.source} id={`gradient-${d.source}`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={`hsl(var(--chart-${i + 1}))`} stopOpacity={1} />
                  <stop offset="100%" stopColor={`hsl(var(--chart-${i + 1}))`} stopOpacity={0.8} />
                </linearGradient>
              ))}
            </defs>
            <ChartTooltip
              content={
                <ChartTooltipContent
                  className="min-w-40 gap-2.5"
                  formatter={(value, name) => (
                    <div className="flex w-full items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <div className="h-2.5 w-2.5 shrink-0 rounded-[2px]" style={{ background: `var(--color-${name})` }} />
                        <span className="text-muted-foreground">{chartConfig[name as keyof typeof chartConfig]?.label || name}</span>
                      </div>
                      <span className="font-semibold tabular-nums text-foreground">{Number(value).toLocaleString()}</span>
                    </div>
                  )}
                />
              }
            />
            <Pie
              data={chartData}
              dataKey="visits"
              nameKey="source"
              innerRadius={65}
              outerRadius={95}
              cornerRadius={8}
              paddingAngle={4}
              stroke="hsl(var(--background))"
              strokeWidth={4}
              style={{ filter: "url(#chart19-3d)" }}
            >
              {chartData.map((entry) => (
                <Cell key={entry.source} fill={`url(#gradient-${entry.source})`} />
              ))}
              <Label
                content={({ viewBox }) => {
                  if (viewBox && "cx" in viewBox && "cy" in viewBox) {
                    return (
                      <text x={viewBox.cx} y={viewBox.cy} textAnchor="middle" dominantBaseline="middle">
                        <tspan x={viewBox.cx} y={viewBox.cy} className="fill-foreground text-3xl font-bold tabular-nums">
                          {(total / 1000).toFixed(1)}k
                        </tspan>
                        <tspan x={viewBox.cx} y={(viewBox.cy || 0) + 22} className="fill-muted-foreground text-xs">
                          Total Visits
                        </tspan>
                      </text>
                    )
                  }
                  return null
                }}
              />
            </Pie>
          </PieChart>
        </ChartContainer>
      </CardContent>
    </Card>
  )
}

export default Pattern