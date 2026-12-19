import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { ArrowDown, ArrowUp, ArrowUpDown, Pencil, Sparkles } from 'lucide-react'
import Card from '../../components/ui/Card'
import Input from '../../components/ui/Input'
import Spinner from '../../components/ui/Spinner'
import Toggle from '../../components/ui/Toggle'
import MonthlyUsageMeter from '../../components/ui/MonthlyUsageMeter'
import AiLimitModal, { type AiLimitValues } from '../../components/ui/AiLimitModal'
import AiUsageTimeChart, { INPUT_COLOR, OUTPUT_COLOR } from '../../components/admin/AiUsageTimeChart'
import OrgAiUsageDetail from '../../components/admin/OrgAiUsageDetail'
import {
  getAdminAiUsage,
  setOrgAiLimits,
  setPlatformAiEnabled,
  type AdminAiUsageOrg,
} from '../../services/adminApi'
import {
  featureLabel,
  formatCost,
  formatTokens,
  formatTokensCompact,
  USAGE_PERIODS,
} from '../../lib/aiUsage'
import { cn, formatDate } from '../../lib/utils'

type SortKey =
  | 'name'
  | 'students'
  | 'input_tokens'
  | 'output_tokens'
  | 'total_tokens'
  | 'calls'
  | 'cost'
  | 'last_used'
  | 'month_used_tokens'

const FEATURE_COLORS = ['#6366f1', '#f59e0b', '#10b981', '#ec4899', '#0ea5e9', '#8b5cf6', '#94a3b8']

const OrgTooltip = ({ active, payload }: any) => {
  if (!active || !payload?.length) return null
  const o: AdminAiUsageOrg = payload[0].payload
  return (
    <div className="bg-white border border-gray-200 p-3 rounded-lg shadow-md text-xs space-y-1">
      <p className="font-bold text-gray-900">{o.name}</p>
      <p className="text-gray-700">Input: <b>{formatTokens(o.input_tokens)}</b></p>
      <p className="text-gray-700">Output: <b>{formatTokens(o.output_tokens)}</b></p>
      <p className="text-gray-500">{o.share_pct}% of platform total</p>
    </div>
  )
}

export default function AdminAiUsage() {
  const [days, setDays] = useState<number>(30)
  const [search, setSearch] = useState('')
  const [sortKey, setSortKey] = useState<SortKey>('total_tokens')
  const [sortDesc, setSortDesc] = useState(true)
  const [selectedOrg, setSelectedOrg] = useState<string | null>(null)
  const [editingOrg, setEditingOrg] = useState<AdminAiUsageOrg | null>(null)
  const queryClient = useQueryClient()

  const { data, isLoading, isError } = useQuery({
    queryKey: ['admin-ai-usage', days],
    queryFn: () => getAdminAiUsage(days),
  })

  const platformMutation = useMutation({
    mutationFn: setPlatformAiEnabled,
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ['admin-ai-usage'] })
      toast.success(res.ai_enabled ? 'AI enabled for the platform' : 'AI disabled for the platform')
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to update AI setting'),
  })

  const orgLimitMutation = useMutation({
    mutationFn: ({ orgId, values }: { orgId: string; values: AiLimitValues }) => setOrgAiLimits(orgId, values),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['admin-ai-usage'] })
      toast.success('AI limits updated')
      setEditingOrg(null)
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to update AI limits'),
  })

  const costEnabled = !!data?.pricing.configured

  const rows = useMemo(() => {
    const q = search.trim().toLowerCase()
    const filtered = (data?.organizations ?? []).filter((o) => !q || o.name.toLowerCase().includes(q))
    return [...filtered].sort((a, b) => {
      const av = a[sortKey] ?? ''
      const bv = b[sortKey] ?? ''
      const cmp =
        typeof av === 'number' && typeof bv === 'number'
          ? av - bv
          : String(av).localeCompare(String(bv))
      return sortDesc ? -cmp : cmp
    })
  }, [data, search, sortKey, sortDesc])

  const topOrgs = useMemo(
    () => (data?.organizations ?? []).filter((o) => o.total_tokens > 0).slice(0, 8),
    [data],
  )

  const toggleSort = (key: SortKey) => {
    if (key === sortKey) setSortDesc((d) => !d)
    else {
      setSortKey(key)
      setSortDesc(key !== 'name')
    }
  }

  const totals = data?.totals
  const avgPerRequest = totals && totals.calls > 0 ? Math.round(totals.total_tokens / totals.calls) : 0

  const cards = [
    { label: 'Input tokens', value: formatTokens(totals?.input_tokens ?? 0), hint: 'Prompt context sent to the AI' },
    { label: 'Output tokens', value: formatTokens(totals?.output_tokens ?? 0), hint: 'Answer + reasoning generated' },
    { label: 'Total tokens', value: formatTokens(totals?.total_tokens ?? 0), hint: `~${formatTokens(avgPerRequest)} per request` },
    { label: 'AI requests', value: formatTokens(totals?.calls ?? 0), hint: 'Successful calls' },
    ...(costEnabled
      ? [{ label: 'Est. cost', value: formatCost(totals?.cost ?? 0), hint: 'Based on configured token prices' }]
      : []),
  ]

  const SortHeader = ({ k, label, align = 'right' }: { k: SortKey; label: string; align?: 'left' | 'right' }) => {
    const active = sortKey === k
    const Icon = !active ? ArrowUpDown : sortDesc ? ArrowDown : ArrowUp
    return (
      <th className={cn('px-4 py-3 font-semibold', align === 'right' ? 'text-right' : 'text-left')}>
        <button
          type="button"
          onClick={() => toggleSort(k)}
          className={cn(
            'inline-flex items-center gap-1 uppercase tracking-wide text-xs hover:text-gray-900',
            active ? 'text-primary-700' : 'text-gray-500',
          )}
        >
          {label}
          <Icon className="w-3 h-3" />
        </button>
      </th>
    )
  }

  return (
    <div className="space-y-6 pb-8">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <Sparkles className="w-6 h-6 text-primary-600" />
            AI Usage &amp; Expenses
          </h1>
          <p className="text-sm text-gray-500">
            Input and output tokens consumed by each organization&apos;s AI features.
          </p>
        </div>

        <div className="inline-flex rounded-xl border border-gray-200 bg-white p-1 self-start">
          {USAGE_PERIODS.map((p) => (
            <button
              key={p.days}
              type="button"
              onClick={() => setDays(p.days)}
              className={cn(
                'px-3 py-1.5 text-sm font-semibold rounded-lg transition-colors',
                days === p.days ? 'bg-primary-600 text-white' : 'text-gray-600 hover:bg-gray-50',
              )}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      {isLoading ? (
        <div className="flex justify-center py-16"><Spinner /></div>
      ) : isError || !data ? (
        <Card className="p-10 text-center text-gray-400">Couldn&apos;t load AI usage. Please try again.</Card>
      ) : (
        <>
          {/* Platform-wide AI switch */}
          <Card
            className={cn(
              'p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3',
              !data.ai_enabled && 'border-red-200 bg-red-50/50',
            )}
          >
            <div>
              <p className="text-sm font-bold text-gray-900">AI for the whole platform</p>
              <p className="text-xs text-gray-500">
                {data.ai_enabled
                  ? 'On. Organization and student switches and monthly limits still apply.'
                  : 'Off. Every AI request from every organization is refused.'}
                {' '}Monthly limits reset on {formatDate(`${data.limit_resets_on}T00:00:00`)}.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <span className={cn('text-sm font-semibold', data.ai_enabled ? 'text-emerald-600' : 'text-red-600')}>
                {data.ai_enabled ? 'Enabled' : 'Disabled'}
              </span>
              <Toggle
                checked={data.ai_enabled}
                disabled={platformMutation.isPending}
                onChange={(v) => platformMutation.mutate(v)}
                label="AI for the whole platform"
              />
            </div>
          </Card>

          {/* Summary cards */}
          <div className={cn('grid grid-cols-2 gap-3', costEnabled ? 'lg:grid-cols-5' : 'lg:grid-cols-4')}>
            {cards.map((c) => (
              <Card key={c.label} className="p-4">
                <p className="text-xs font-semibold text-gray-400 uppercase tracking-wide">{c.label}</p>
                <p className="text-2xl font-extrabold text-gray-900 mt-1">{c.value}</p>
                <p className="text-xs text-gray-400 mt-1">{c.hint}</p>
              </Card>
            ))}
          </div>

          {/* Usage over time */}
          <Card className="p-5">
            <div className="mb-3">
              <h2 className="text-base font-bold text-gray-900">
                Usage over time
                <span className="ml-2 text-xs font-medium text-gray-400">
                  {data.granularity === 'day' ? 'per day' : 'per month'}
                </span>
              </h2>
              <p className="text-xs text-gray-400 mt-0.5">
                Input vs output tokens across all organizations
                {costEnabled ? '. Switch to Est. cost to see spend.' : '.'}
              </p>
            </div>
            <AiUsageTimeChart series={data.series} costEnabled={costEnabled} />
          </Card>

          {/* Top orgs + feature split */}
          <div className="grid grid-cols-1 lg:grid-cols-5 gap-6">
            <Card className="p-5 lg:col-span-3">
              <h2 className="text-base font-bold text-gray-900 mb-1">Top organizations</h2>
              <p className="text-xs text-gray-400 mb-3">Highest token consumers in the selected period</p>
              {topOrgs.length === 0 ? (
                <div className="h-60 flex items-center justify-center text-sm text-gray-400">
                  No AI usage recorded in this period.
                </div>
              ) : (
                <div style={{ height: Math.max(180, topOrgs.length * 38 + 30) }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={topOrgs} layout="vertical" margin={{ top: 0, right: 16, left: 8, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" horizontal={false} />
                      <XAxis
                        type="number"
                        tick={{ fontSize: 10, fill: '#94a3b8' }}
                        axisLine={false}
                        tickLine={false}
                        tickFormatter={formatTokensCompact}
                      />
                      <YAxis
                        type="category"
                        dataKey="name"
                        width={120}
                        tick={{ fontSize: 11, fill: '#475569' }}
                        axisLine={false}
                        tickLine={false}
                        tickFormatter={(v: string) => (v.length > 16 ? `${v.slice(0, 15)}…` : v)}
                      />
                      <Tooltip content={<OrgTooltip />} cursor={{ fill: '#f8fafc' }} />
                      <Bar dataKey="input_tokens" stackId="o" fill={INPUT_COLOR} />
                      <Bar dataKey="output_tokens" stackId="o" fill={OUTPUT_COLOR} radius={[0, 3, 3, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
              <div className="flex gap-4 text-xs text-gray-500 mt-2 justify-center">
                <span className="inline-flex items-center gap-1.5"><i className="w-2 h-2 rounded-full" style={{ background: INPUT_COLOR }} />Input</span>
                <span className="inline-flex items-center gap-1.5"><i className="w-2 h-2 rounded-full" style={{ background: OUTPUT_COLOR }} />Output</span>
              </div>
            </Card>

            <Card className="p-5 lg:col-span-2">
              <h2 className="text-base font-bold text-gray-900 mb-1">Where the tokens go</h2>
              <p className="text-xs text-gray-400 mb-2">Share of total tokens by feature</p>
              {data.by_feature.length === 0 ? (
                <div className="h-60 flex items-center justify-center text-sm text-gray-400">No usage yet.</div>
              ) : (
                <>
                  <div className="h-44">
                    <ResponsiveContainer width="100%" height="100%">
                      <PieChart>
                        <Pie
                          data={data.by_feature}
                          dataKey="total_tokens"
                          nameKey="feature"
                          innerRadius={45}
                          outerRadius={72}
                          paddingAngle={2}
                        >
                          {data.by_feature.map((f, i) => (
                            <Cell key={f.feature} fill={FEATURE_COLORS[i % FEATURE_COLORS.length]} />
                          ))}
                        </Pie>
                        <Tooltip
                          formatter={(v: number, _n: string, item: any) => [
                            formatTokens(v),
                            featureLabel(item?.payload?.feature),
                          ]}
                        />
                      </PieChart>
                    </ResponsiveContainer>
                  </div>
                  <ul className="space-y-1.5 mt-2">
                    {data.by_feature.map((f, i) => {
                      const pct = totals && totals.total_tokens > 0 ? (f.total_tokens / totals.total_tokens) * 100 : 0
                      return (
                        <li key={f.feature} className="flex items-center justify-between text-sm">
                          <span className="inline-flex items-center gap-2 text-gray-700">
                            <i className="w-2.5 h-2.5 rounded-full" style={{ background: FEATURE_COLORS[i % FEATURE_COLORS.length] }} />
                            {featureLabel(f.feature)}
                          </span>
                          <span className="text-gray-500 tabular-nums">
                            {formatTokensCompact(f.total_tokens)} · {pct.toFixed(0)}%
                          </span>
                        </li>
                      )
                    })}
                  </ul>
                </>
              )}
            </Card>
          </div>

          <AiLimitModal
            isOpen={!!editingOrg}
            onClose={() => setEditingOrg(null)}
            title={`AI limits — ${editingOrg?.name ?? ''}`}
            description="Applies to everyone in this organization. The organization admin can set lower limits for individual students."
            initial={{
              ai_enabled: editingOrg?.ai_enabled ?? true,
              monthly_token_limit: editingOrg?.monthly_token_limit ?? null,
            }}
            monthUsed={editingOrg?.month_used_tokens}
            saving={orgLimitMutation.isPending}
            onSave={(values) => editingOrg && orgLimitMutation.mutate({ orgId: editingOrg.org_id, values })}
          />

          {/* Org detail drill-down */}
          {selectedOrg && (
            <OrgAiUsageDetail orgId={selectedOrg} days={days} onClose={() => setSelectedOrg(null)} />
          )}

          {/* Organizations table */}
          <Card className="overflow-hidden">
            <div className="p-4 border-b border-gray-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-bold text-gray-900">Usage by organization</h2>
                <p className="text-xs text-gray-400">Click a row to see its trend, features and top users</p>
              </div>
              <div className="w-full sm:w-72">
                <Input
                  placeholder="Search organization…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="w-full bg-gray-50 border-gray-200 focus:bg-white"
                />
              </div>
            </div>

            {rows.length === 0 ? (
              <div className="text-center py-14 text-gray-400">
                <p className="font-medium">No organizations found</p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-gray-50 border-b border-gray-100">
                    <tr>
                      <SortHeader k="name" label="Organization" align="left" />
                      <SortHeader k="students" label="Students" />
                      <SortHeader k="input_tokens" label="Input" />
                      <SortHeader k="output_tokens" label="Output" />
                      <SortHeader k="total_tokens" label="Total" />
                      <th className="px-4 py-3 text-right text-xs uppercase tracking-wide font-semibold text-gray-500">Share</th>
                      <SortHeader k="calls" label="Requests" />
                      {costEnabled && <SortHeader k="cost" label="Est. cost" />}
                      <SortHeader k="last_used" label="Last used" />
                      <SortHeader k="month_used_tokens" label="This month / limit" align="left" />
                      <th className="px-4 py-3 text-left text-xs uppercase tracking-wide font-semibold text-gray-500">AI</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-50">
                    {rows.map((o) => (
                      <tr
                        key={o.org_id}
                        onClick={() => setSelectedOrg(o.org_id)}
                        className={cn(
                          'cursor-pointer hover:bg-gray-50/60',
                          selectedOrg === o.org_id && 'bg-primary-50/40',
                        )}
                      >
                        <td className="px-4 py-3">
                          <p className="font-semibold text-primary-700">{o.name}</p>
                          {!o.is_active && <p className="text-xs text-red-500">Inactive</p>}
                        </td>
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{o.students}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{formatTokens(o.input_tokens)}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{formatTokens(o.output_tokens)}</td>
                        <td className="px-4 py-3 text-right tabular-nums font-bold text-gray-900">{formatTokens(o.total_tokens)}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-gray-500">{o.share_pct}%</td>
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{o.calls}</td>
                        {costEnabled && (
                          <td className="px-4 py-3 text-right tabular-nums text-gray-900">{formatCost(o.cost)}</td>
                        )}
                        <td className="px-4 py-3 text-right text-gray-500 whitespace-nowrap">
                          {o.last_used ? formatDate(`${o.last_used}Z`) : '—'}
                        </td>
                        <td className="px-4 py-3">
                          <MonthlyUsageMeter used={o.month_used_tokens} limit={o.monthly_token_limit} />
                        </td>
                        <td className="px-4 py-3" onClick={(e) => e.stopPropagation()}>
                          <div className="flex items-center gap-2">
                            <Toggle
                              checked={o.ai_enabled}
                              disabled={orgLimitMutation.isPending}
                              onChange={(v) =>
                                orgLimitMutation.mutate({
                                  orgId: o.org_id,
                                  values: { ai_enabled: v, monthly_token_limit: o.monthly_token_limit },
                                })
                              }
                              label={`AI for ${o.name}`}
                            />
                            <button
                              type="button"
                              onClick={() => setEditingOrg(o)}
                              className="p-1 rounded-md text-gray-400 hover:text-primary-700 hover:bg-gray-100"
                              title="Edit AI limit"
                            >
                              <Pencil className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                  {data.unattributed.total_tokens > 0 && (
                    <tfoot className="bg-gray-50/70 border-t border-gray-100">
                      <tr>
                        <td className="px-4 py-3">
                          <p className="font-semibold text-gray-700">Platform &amp; removed organizations</p>
                          <p className="text-xs text-gray-400">Usage not tied to a current organization</p>
                        </td>
                        <td className="px-4 py-3" />
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{formatTokens(data.unattributed.input_tokens)}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{formatTokens(data.unattributed.output_tokens)}</td>
                        <td className="px-4 py-3 text-right tabular-nums font-bold text-gray-900">{formatTokens(data.unattributed.total_tokens)}</td>
                        <td className="px-4 py-3" />
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{data.unattributed.calls}</td>
                        {costEnabled && (
                          <td className="px-4 py-3 text-right tabular-nums text-gray-900">{formatCost(data.unattributed.cost)}</td>
                        )}
                        <td className="px-4 py-3" />
                        <td className="px-4 py-3" />
                        <td className="px-4 py-3" />
                      </tr>
                    </tfoot>
                  )}
                </table>
              </div>
            )}
          </Card>

          {/* Models */}
          {data.by_model.length > 0 && (
            <Card className="p-5">
              <h2 className="text-sm font-bold text-gray-900 mb-3">By model</h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                {data.by_model.map((m) => (
                  <div key={m.model} className="rounded-xl border border-gray-100 p-3">
                    <p className="text-sm font-semibold text-gray-800 truncate">{m.model}</p>
                    <p className="text-xs text-gray-500 mt-1 tabular-nums">
                      {formatTokens(m.input_tokens)} in · {formatTokens(m.output_tokens)} out · {m.calls} req
                    </p>
                  </div>
                ))}
              </div>
            </Card>
          )}

          <p className="text-xs text-gray-400">
            Token counts come from the AI provider&apos;s usage metadata for each successful request. Only counts are
            stored — never questions, answers or AI responses.
            {costEnabled
              ? ' Cost is an estimate: tokens × the per-million prices set in the server environment.'
              : ' To see an estimated cost, set GEMINI_INPUT_PRICE_PER_M and GEMINI_OUTPUT_PRICE_PER_M on the server.'}
          </p>
        </>
      )}
    </div>
  )
}
