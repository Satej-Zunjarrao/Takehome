import { useEffect, useMemo, useState, type ChangeEvent } from 'react'
import { motion } from 'framer-motion'
import { ArrowUpRight, Filter, Search, Sparkles } from 'lucide-react'
import {
  BarChart,
  Bar,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Separator } from '@/components/ui/separator'

type Subscores = {
  leverage: number
  delivery: number
  quality: number
  ownership: number
  consistency: number
}

type EvidenceItem = {
  type?: string
  title?: string
  pr_title?: string
  url?: string
  pr_url?: string
  number?: number
  pr_number?: number
  review_count?: number
  comment_count?: number
  files_changed?: number
  state?: string
  source?: string
}

type Engineer = {
  login: string
  rank: number
  display_rank?: number
  display_rank_label?: string
  final_score: number
  final_score_display?: number
  subscores: Subscores
  weights?: Subscores
  raw_metrics?: Record<string, number>
  evidence?: EvidenceItem[]
  is_tied_with_previous?: boolean
}

type Top5Item = {
  rank: number
  display_rank?: number
  display_rank_label?: string
  login: string
  final_score: number
  final_score_display?: number
  subscores: Subscores
  explanation: string
  evidence?: EvidenceItem[]
  is_tied_with_previous?: boolean
}

type LoadedData = {
  engineers: Engineer[]
  top5: Top5Item[]
}

const DIMENSIONS: Array<keyof Subscores> = ['leverage', 'delivery', 'quality', 'ownership', 'consistency']
const DIMENSION_LABELS: Record<keyof Subscores, string> = {
  leverage: 'Leverage',
  delivery: 'Delivery',
  quality: 'Quality',
  ownership: 'Ownership',
  consistency: 'Consistency',
}
const DIMENSION_WEIGHTS: Record<keyof Subscores, number> = {
  leverage: 0.3,
  delivery: 0.25,
  quality: 0.2,
  ownership: 0.15,
  consistency: 0.1,
}
const COLORS = ['#2563eb', '#7c3aed', '#0ea5e9', '#10b981', '#f59e0b']

const EMPTY_DATA: LoadedData = { engineers: [], top5: [] }

function formatScore(n: number) {
  return Number.isFinite(n) ? n.toFixed(2) : '0.00'
}

function formatSubscore(n: number) {
  return Number.isFinite(n) ? n.toFixed(1) : '0.0'
}

function excerptEvidence(items?: EvidenceItem[]) {
  const first = items?.find((e) => e.title || e.pr_title)
  return first?.title || first?.pr_title || 'No evidence captured.'
}

function donutData(subscores: Subscores) {
  return DIMENSIONS.map((key, index) => ({
    name: DIMENSION_LABELS[key],
    key,
    value: subscores[key],
    color: COLORS[index],
  }))
}

function whatIfScore(selected: Array<keyof Subscores>, row: Engineer) {
  if (selected.length === 0) return row.final_score

  const weightSum = selected.reduce((sum, dim) => sum + DIMENSION_WEIGHTS[dim], 0)
  const weighted = selected.reduce((sum, dim) => sum + row.subscores[dim] * DIMENSION_WEIGHTS[dim], 0)
  return weightSum > 0 ? weighted / weightSum : row.final_score
}

function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl bg-slate-50 p-3 ring-1 ring-slate-200">
      <div className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-base font-semibold text-slate-950">{value}</div>
    </div>
  )
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start justify-between gap-3 rounded-2xl border border-slate-100 bg-white p-3">
      <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</div>
      <div className="max-w-[70%] text-right text-slate-700">{value}</div>
    </div>
  )
}

function MiniMetric({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-2xl border border-slate-100 bg-white p-3">
      <div className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-base font-semibold text-slate-950">{formatSubscore(value)}</div>
    </div>
  )
}

function TopEngineerCard({ item, rank }: { item: Top5Item; rank: number }) {
  const chartData = donutData(item.subscores)
  const total = item.final_score_display ?? item.final_score

  return (
    <Card className="h-full rounded-3xl border-slate-200 shadow-sm">
      <CardHeader className="pb-3">
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="mb-2 flex items-center gap-2">
              <Badge className="rounded-full bg-slate-900 text-white hover:bg-slate-900">#{rank}</Badge>
              {item.is_tied_with_previous ? <Badge variant="secondary">Tied</Badge> : null}
            </div>
            <CardTitle className="text-lg">{item.login}</CardTitle>
            <CardDescription className="mt-1 line-clamp-3 text-sm">{item.explanation}</CardDescription>
          </div>
          <div className="rounded-2xl bg-slate-50 px-3 py-2 text-right ring-1 ring-slate-200">
            <div className="text-[11px] uppercase tracking-wide text-slate-500">Impact</div>
            <div className="text-xl font-semibold text-slate-950">{formatScore(total)}</div>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        <div className="h-[190px]">
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie
                data={chartData}
                dataKey="value"
                nameKey="name"
                innerRadius={54}
                outerRadius={78}
                paddingAngle={2}
                stroke="none"
              >
                {chartData.map((entry) => (
                  <Cell key={entry.name} fill={entry.color} />
                ))}
              </Pie>
              <Tooltip />
            </PieChart>
          </ResponsiveContainer>
        </div>

        <div className="grid grid-cols-2 gap-2 text-sm">
          <MiniMetric label="Leverage" value={item.subscores.leverage} />
          <MiniMetric label="Delivery" value={item.subscores.delivery} />
          <MiniMetric label="Quality" value={item.subscores.quality} />
          <MiniMetric label="Ownership" value={item.subscores.ownership} />
        </div>

        <div className="rounded-2xl bg-slate-50 p-3 text-xs text-slate-600 ring-1 ring-slate-200">
          <div className="mb-1 font-semibold uppercase tracking-wide text-slate-500">Why this rank</div>
          <div className="line-clamp-3">{item.explanation}</div>
        </div>

        <Button
          variant="ghost"
          className="w-full justify-between rounded-2xl bg-white ring-1 ring-slate-200 hover:bg-slate-50"
          onClick={() => {
            const first = item.evidence?.[0]
            if (first?.url) window.open(first.url, '_blank', 'noopener,noreferrer')
          }}
        >
          <span>Evidence captured</span>
          <ArrowUpRight className="h-4 w-4" />
        </Button>
      </CardContent>
    </Card>
  )
}

export default function App() {
  const [data, setData] = useState<LoadedData>(EMPTY_DATA)
  const [loading, setLoading] = useState(true)
  const [query, setQuery] = useState('')
  const [selectedDims, setSelectedDims] = useState<Array<keyof Subscores>>(['leverage', 'delivery'])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true

    async function load() {
      try {
        const [engRes, topRes] = await Promise.all([fetch('/engineers.json'), fetch('/top5_engineers.json')])
        if (!engRes.ok) throw new Error(`Failed to load engineers.json (${engRes.status})`)
        if (!topRes.ok) throw new Error(`Failed to load top5_engineers.json (${topRes.status})`)
        const [engineers, top5] = await Promise.all([engRes.json(), topRes.json()])
        if (!alive) return
        setData({
          engineers: Array.isArray(engineers) ? engineers : [],
          top5: Array.isArray(top5) ? top5 : [],
        })
      } catch (e) {
        console.error(e)
        if (!alive) return
        setError(e instanceof Error ? e.message : 'Failed to load dashboard data.')
      } finally {
        if (alive) setLoading(false)
      }
    }

    load()
    return () => {
      alive = false
    }
  }, [])

  const overallTop5 = useMemo(() => {
    if (data.top5?.length) return data.top5
    return data.engineers.slice(0, 5).map((e) => ({
      rank: e.rank,
      display_rank: e.display_rank,
      display_rank_label: e.display_rank_label,
      login: e.login,
      final_score: e.final_score,
      final_score_display: e.final_score_display,
      subscores: e.subscores,
      explanation: `Rank #${e.rank} based on the locked weighted model.`,
      evidence: e.evidence,
      is_tied_with_previous: e.is_tied_with_previous,
    }))
  }, [data.engineers, data.top5])

  const filteredRows = useMemo(() => {
    const q = query.trim().toLowerCase()
    const scored = data.engineers.map((row) => ({
      ...row,
      whatIfScore: whatIfScore(selectedDims, row),
    }))

    scored.sort((a, b) => b.whatIfScore - a.whatIfScore || b.final_score - a.final_score || a.login.localeCompare(b.login))

    return scored
      .filter((row) => {
        if (!q) return true
        const evidenceText = excerptEvidence(row.evidence).toLowerCase()
        return row.login.toLowerCase().includes(q) || evidenceText.includes(q)
      })
      .slice(0, 5)
  }, [data.engineers, query, selectedDims])

  const overallBars = useMemo(
    () =>
      overallTop5.map((row) => ({
        name: row.login,
        score: row.final_score_display ?? row.final_score,
      })),
    [overallTop5]
  )

  const summaryStats = useMemo(() => {
    const count = data.engineers.length
    const avg = count ? data.engineers.reduce((sum, e) => sum + e.final_score, 0) / count : 0
    const max = count ? Math.max(...data.engineers.map((e) => e.final_score)) : 0
    const topLogin = data.engineers[0]?.login || overallTop5[0]?.login || '—'
    return { count, avg, max, topLogin }
  }, [data.engineers, overallTop5])

  const toggleDim = (dim: keyof Subscores) => {
    setSelectedDims((current) => {
      if (current.includes(dim)) {
        const next = current.filter((d) => d !== dim)
        return next.length ? next : current
      }
      return [...current, dim].sort((a, b) => DIMENSIONS.indexOf(a) - DIMENSIONS.indexOf(b))
    })
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-950">
      <div className="mx-auto max-w-[1440px] p-4 md:p-6 lg:p-8">
        <div className="mb-6 flex flex-col gap-4 rounded-3xl bg-white p-5 shadow-sm ring-1 ring-slate-200 md:flex-row md:items-center md:justify-between">
          <div>
            <div className="mb-2 inline-flex items-center gap-2 rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
              <Sparkles className="h-3.5 w-3.5" />
              PostHog Engineering Impact Dashboard
            </div>
            <h1 className="text-2xl font-semibold tracking-tight md:text-3xl">Who had the most impact in the last 90 days?</h1>
            <p className="mt-2 max-w-3xl text-sm text-slate-600">
              Multi-dimensional impact ranking built from GitHub activity. The top section shows the final answer. The lower section lets you rebuild the ranking by selecting the qualities you care about most.
            </p>
          </div>

          <div className="grid grid-cols-2 gap-3 md:min-w-[420px] md:grid-cols-4">
            <StatCard label="Engineers" value={summaryStats.count.toString()} />
            <StatCard label="Avg score" value={formatScore(summaryStats.avg)} />
            <StatCard label="Top score" value={formatScore(summaryStats.max)} />
            <StatCard label="#1" value={summaryStats.topLogin} />
          </div>
        </div>

        {loading ? (
          <div className="rounded-3xl bg-white p-8 text-sm text-slate-500 shadow-sm ring-1 ring-slate-200">Loading dashboard data…</div>
        ) : error ? (
          <div className="rounded-3xl bg-white p-8 text-sm text-red-600 shadow-sm ring-1 ring-red-200">{error}</div>
        ) : (
          <section className="space-y-6">
            <div className="overflow-x-auto pb-2">
              <div className="flex min-w-max gap-4">
                {overallTop5.map((engineer, idx) => (
                  <motion.div
                    key={engineer.login}
                    initial={{ opacity: 0, y: 12 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: idx * 0.05 }}
                    className="w-[320px] flex-shrink-0"
                  >
                    <TopEngineerCard item={engineer} rank={idx + 1} />
                  </motion.div>
                ))}
              </div>
            </div>

            <div className="grid gap-6 lg:grid-cols-[1.2fr_0.8fr]">
              <Card className="rounded-3xl border-slate-200 shadow-sm">
                <CardHeader>
                  <CardTitle>Top 5 score composition</CardTitle>
                  <CardDescription>Final score by engineer. Each bar shows the weighted result.</CardDescription>
                </CardHeader>
                <CardContent className="h-[360px]">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={overallBars} margin={{ top: 16, right: 8, left: -12, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" vertical={false} />
                      <XAxis dataKey="name" tick={{ fontSize: 12 }} interval={0} />
                      <YAxis tick={{ fontSize: 12 }} />
                      <Tooltip />
                      <Bar dataKey="score" radius={[12, 12, 0, 0]} fill="#0f172a" />
                    </BarChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>

              <Card className="rounded-3xl border-slate-200 shadow-sm">
                <CardHeader>
                  <CardTitle>Model summary</CardTitle>
                  <CardDescription>What the score means and why it ranks the way it does.</CardDescription>
                </CardHeader>
                <CardContent className="space-y-4 text-sm text-slate-600">
                  <InfoRow label="Leverage" value="Reviews, review comments, issue comments" />
                  <InfoRow label="Delivery" value="Merged PRs and meaningful shipped work" />
                  <InfoRow label="Quality" value="Bug-fix and disciplined change patterns" />
                  <InfoRow label="Ownership" value="Breadth across code areas + sustained activity" />
                  <InfoRow label="Consistency" value="Steady contribution across the 90-day window" />
                  <Separator />
                  <div className="rounded-2xl bg-slate-50 p-4 text-slate-700">
                    <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Tie handling</div>
                    Full-precision internal ranking, then leverage → delivery → quality → ownership → consistency → merged PRs → reviews → login.
                  </div>
                </CardContent>
              </Card>
            </div>

            <Card className="rounded-3xl border-slate-200 shadow-sm">
              <CardHeader>
                <CardTitle>Interactive ranking controls</CardTitle>
                <CardDescription>Select one or more metrics to dynamically rebuild the ranking.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-5">
                <div className="flex flex-wrap gap-3">
                  {DIMENSIONS.map((dim) => (
                    <label key={dim} className="flex cursor-pointer items-center gap-2 rounded-full border border-slate-200 bg-white px-4 py-2 text-sm shadow-sm transition hover:bg-slate-50">
                      <Checkbox checked={selectedDims.includes(dim)} onCheckedChange={() => toggleDim(dim)} />
                      {DIMENSION_LABELS[dim]}
                    </label>
                  ))}
                </div>

                <div className="flex flex-wrap items-center gap-3">
                  <div className="flex items-center gap-2 rounded-xl bg-slate-100 px-3 py-2 text-sm text-slate-600">
                    <Filter className="h-4 w-4" />
                    Active metrics: {selectedDims.map((d) => DIMENSION_LABELS[d]).join(' + ')}
                  </div>
                  <Button variant="outline" onClick={() => setSelectedDims(['leverage', 'delivery'])}>
                    Reset to default
                  </Button>
                </div>
              </CardContent>
            </Card>

            <Card className="rounded-3xl border-slate-200 shadow-sm">
              <CardHeader>
                <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
                  <div>
                    <CardTitle>Interactive ranking table</CardTitle>
                    <CardDescription>Rankings recompute instantly from the selected metrics.</CardDescription>
                  </div>
                  <div className="relative w-full md:w-[340px]">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                    <Input
                      value={query}
                      onChange={(e: ChangeEvent<HTMLInputElement>) => setQuery(e.target.value)}
                      placeholder="Search engineer or evidence…"
                      className="pl-9"
                    />
                  </div>
                </div>
              </CardHeader>

              <CardContent>
                <div className="overflow-hidden rounded-2xl border border-slate-200">
                  <div className="grid grid-cols-[64px_1.2fr_.7fr_.7fr_.7fr_.7fr_.7fr] bg-slate-50 px-4 py-3 text-xs font-semibold uppercase tracking-wide text-slate-500">
                    <div>Rank</div>
                    <div>Engineer</div>
                    <div>Final</div>
                    <div>What-if</div>
                    <div>Leverage</div>
                    <div>Delivery</div>
                    <div>Evidence</div>
                  </div>

                  <div className="divide-y divide-slate-100 bg-white">
                    {filteredRows.map((row, idx) => (
                      <div
                        key={row.login}
                        className={`grid grid-cols-[64px_1.2fr_.7fr_.7fr_.7fr_.7fr_.7fr] items-center px-4 py-3 text-sm ${idx < 5 ? 'bg-slate-50/50' : ''}`}
                      >
                        <div className="font-semibold text-slate-500">#{idx + 1}</div>

                        <div>
                          <div className="font-medium text-slate-950">{row.login}</div>
                          <div className="text-xs text-slate-500">{excerptEvidence(row.evidence)}</div>
                        </div>

                        <div className="font-medium">{formatScore(row.final_score_display ?? row.final_score)}</div>
                        <div className="font-medium text-slate-700">{formatScore(whatIfScore(selectedDims, row))}</div>
                        <div>{formatSubscore(row.subscores.leverage)}</div>
                        <div>{formatSubscore(row.subscores.delivery)}</div>

                        <div>
                          <Badge variant="secondary">{row.evidence?.length ?? 0} items</Badge>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </CardContent>
            </Card>
          </section>
        )}
      </div>
    </div>
  )
}