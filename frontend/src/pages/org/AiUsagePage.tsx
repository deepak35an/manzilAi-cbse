import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowDown, ArrowUp, ArrowUpDown, Sparkles } from 'lucide-react'
import Card from '../../components/ui/Card'
import Input from '../../components/ui/Input'
import Spinner from '../../components/ui/Spinner'
import { getOrgAiUsage, type OrgAiUsageStudent } from '../../services/orgApi'
import { featureLabel, formatTokens, USAGE_PERIODS } from '../../lib/aiUsage'
import { cn, formatDate } from '../../lib/utils'

type SortKey = 'name' | 'input_tokens' | 'output_tokens' | 'total_tokens' | 'calls' | 'last_used'

export default function AiUsagePage() {
  const [days, setDays] = useState<number>(30)
  const [search, setSearch] = useState('')
  const [sortKey, setSortKey] = useState<SortKey>('total_tokens')
  const [sortDesc, setSortDesc] = useState(true)

  const { data, isLoading, isError } = useQuery({
    queryKey: ['org-ai-usage', days],
    queryFn: () => getOrgAiUsage(days),
  })

  const rows = useMemo(() => {
    const q = search.trim().toLowerCase()
    const filtered = (data?.students ?? []).filter(
      (s) => !q || s.name.toLowerCase().includes(q) || s.phone.includes(q),
    )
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

  const toggleSort = (key: SortKey) => {
    if (key === sortKey) setSortDesc((d) => !d)
    else {
      setSortKey(key)
      setSortDesc(key !== 'name')
    }
  }

  const totals = data?.totals
  const other = data?.other
  const hasOther = !!other && other.total_tokens > 0

  const cards = [
    { label: 'Input tokens', value: totals?.input_tokens, hint: 'Prompt context sent to the AI' },
    { label: 'Output tokens', value: totals?.output_tokens, hint: 'Answer + reasoning generated' },
    { label: 'Total tokens', value: totals?.total_tokens, hint: 'Input + output' },
    { label: 'AI requests', value: totals?.calls, hint: 'Successful calls' },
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
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <Sparkles className="w-6 h-6 text-primary-600" />
            AI Usage
          </h1>
          <p className="text-sm text-gray-500">
            Context length (input and output tokens) consumed by each student's AI features.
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
        <Card className="p-10 text-center text-gray-400">Couldn't load AI usage. Please try again.</Card>
      ) : (
        <>
          {/* Summary cards */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            {cards.map((c) => (
              <Card key={c.label} className="p-4">
                <p className="text-xs font-semibold text-gray-400 uppercase tracking-wide">{c.label}</p>
                <p className="text-2xl font-extrabold text-gray-900 mt-1">{formatTokens(c.value ?? 0)}</p>
                <p className="text-xs text-gray-400 mt-1">{c.hint}</p>
              </Card>
            ))}
          </div>

          {/* By feature */}
          {data.by_feature.length > 0 && (
            <Card className="p-5">
              <h2 className="text-sm font-bold text-gray-900 mb-3">Where the tokens go</h2>
              <div className="space-y-2.5">
                {data.by_feature.map((f) => {
                  const pct = totals && totals.total_tokens > 0 ? (f.total_tokens / totals.total_tokens) * 100 : 0
                  return (
                    <div key={f.feature}>
                      <div className="flex items-center justify-between text-sm">
                        <span className="font-medium text-gray-700">{featureLabel(f.feature)}</span>
                        <span className="text-gray-500 tabular-nums">
                          {formatTokens(f.total_tokens)} <span className="text-gray-300">·</span> {f.calls} req
                        </span>
                      </div>
                      <div className="h-1.5 bg-gray-100 rounded-full mt-1 overflow-hidden">
                        <div className="h-full bg-primary-500 rounded-full" style={{ width: `${Math.max(pct, 1)}%` }} />
                      </div>
                    </div>
                  )
                })}
              </div>
            </Card>
          )}

          {/* Students */}
          <Card className="overflow-hidden">
            <div className="p-4 border-b border-gray-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <h2 className="text-sm font-bold text-gray-900">Usage by student</h2>
              <div className="w-full sm:w-72">
                <Input
                  placeholder="Search by name or phone…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="w-full bg-gray-50 border-gray-200 focus:bg-white"
                />
              </div>
            </div>

            {rows.length === 0 ? (
              <div className="text-center py-14 text-gray-400">
                <p className="font-medium">No students found</p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-gray-50 border-b border-gray-100">
                    <tr>
                      <SortHeader k="name" label="Student" align="left" />
                      <SortHeader k="input_tokens" label="Input" />
                      <SortHeader k="output_tokens" label="Output" />
                      <SortHeader k="total_tokens" label="Total" />
                      <SortHeader k="calls" label="Requests" />
                      <SortHeader k="last_used" label="Last used" />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-50">
                    {rows.map((s: OrgAiUsageStudent) => (
                      <tr key={s.student_id} className="hover:bg-gray-50/60">
                        <td className="px-4 py-3">
                          <Link
                            to={`/org/student/${s.student_id}`}
                            className="font-semibold text-primary-700 hover:text-primary-800"
                          >
                            {s.name || s.phone}
                          </Link>
                          <p className="text-xs text-gray-400">
                            {s.phone}
                            {s.class_name ? ` · Class ${s.class_name}${s.section ? `-${s.section}` : ''}` : ''}
                          </p>
                        </td>
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{formatTokens(s.input_tokens)}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{formatTokens(s.output_tokens)}</td>
                        <td className="px-4 py-3 text-right tabular-nums font-bold text-gray-900">{formatTokens(s.total_tokens)}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{s.calls}</td>
                        <td className="px-4 py-3 text-right text-gray-500 whitespace-nowrap">
                          {s.last_used ? formatDate(`${s.last_used}Z`) : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                  {hasOther && other && (
                    <tfoot className="bg-gray-50/70 border-t border-gray-100">
                      <tr>
                        <td className="px-4 py-3">
                          <p className="font-semibold text-gray-700">Admin &amp; removed students</p>
                          <p className="text-xs text-gray-400">Question bank generation and usage from removed accounts</p>
                        </td>
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{formatTokens(other.input_tokens)}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{formatTokens(other.output_tokens)}</td>
                        <td className="px-4 py-3 text-right tabular-nums font-bold text-gray-900">{formatTokens(other.total_tokens)}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-gray-700">{other.calls}</td>
                        <td className="px-4 py-3" />
                      </tr>
                    </tfoot>
                  )}
                </table>
              </div>
            )}
          </Card>

          <p className="text-xs text-gray-400">
            Token counts are reported by the AI provider for each request. Only counts are stored — never questions,
            answers or AI responses.
          </p>
        </>
      )}
    </div>
  )
}
