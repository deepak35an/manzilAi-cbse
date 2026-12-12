import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ExternalLink, X } from 'lucide-react'
import Card from '../ui/Card'
import Spinner from '../ui/Spinner'
import AiUsageTimeChart from './AiUsageTimeChart'
import { getAdminOrgAiUsage } from '../../services/adminApi'
import { featureLabel, formatCost, formatTokens } from '../../lib/aiUsage'
import { formatDate } from '../../lib/utils'

/** Drill-down for one organization: trend, feature split and its heaviest users. */
export default function OrgAiUsageDetail({
  orgId,
  days,
  onClose,
}: {
  orgId: string
  days: number
  onClose: () => void
}) {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['admin-org-ai-usage', orgId, days],
    queryFn: () => getAdminOrgAiUsage(orgId, days),
  })

  const costEnabled = !!data?.pricing.configured

  return (
    <Card className="p-5 space-y-5 border-primary-100">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-bold text-gray-900">{data?.name ?? 'Organization'} — usage detail</h2>
          {data && (
            <p className="text-xs text-gray-500 mt-1">
              {formatTokens(data.totals.input_tokens)} input · {formatTokens(data.totals.output_tokens)} output ·{' '}
              {data.totals.calls} requests
              {costEnabled && <> · est. {formatCost(data.totals.cost)}</>}
            </p>
          )}
        </div>
        <div className="flex items-center gap-2">
          <Link
            to={`/admin/org/${orgId}`}
            className="inline-flex items-center gap-1 text-xs font-semibold text-primary-700 hover:text-primary-800"
          >
            Open org <ExternalLink className="w-3 h-3" />
          </Link>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-gray-100 text-gray-500"
            aria-label="Close detail"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {isLoading ? (
        <div className="flex justify-center py-10"><Spinner /></div>
      ) : isError || !data ? (
        <p className="text-center text-gray-400 py-8">Couldn't load this organization's usage.</p>
      ) : (
        <>
          <AiUsageTimeChart series={data.series} costEnabled={costEnabled} height={240} />

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <div>
              <h3 className="text-sm font-bold text-gray-900 mb-3">Where the tokens go</h3>
              {data.by_feature.length === 0 ? (
                <p className="text-sm text-gray-400">No usage yet.</p>
              ) : (
                <div className="space-y-2.5">
                  {data.by_feature.map((f) => {
                    const pct = data.totals.total_tokens ? (f.total_tokens / data.totals.total_tokens) * 100 : 0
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
              )}
            </div>

            <div>
              <h3 className="text-sm font-bold text-gray-900 mb-3">Top users</h3>
              {data.users.length === 0 ? (
                <p className="text-sm text-gray-400">No per-user usage yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-xs uppercase tracking-wide text-gray-400">
                        <th className="text-left py-1.5 font-semibold">User</th>
                        <th className="text-right py-1.5 font-semibold">Input</th>
                        <th className="text-right py-1.5 font-semibold">Output</th>
                        <th className="text-right py-1.5 font-semibold">Last used</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-50">
                      {data.users.slice(0, 10).map((u) => (
                        <tr key={u.user_id}>
                          <td className="py-2">
                            <p className="font-semibold text-gray-800">{u.name || u.phone || '—'}</p>
                            <p className="text-xs text-gray-400">{u.phone}</p>
                          </td>
                          <td className="py-2 text-right tabular-nums text-gray-700">{formatTokens(u.input_tokens)}</td>
                          <td className="py-2 text-right tabular-nums text-gray-700">{formatTokens(u.output_tokens)}</td>
                          <td className="py-2 text-right text-gray-500 whitespace-nowrap">
                            {u.last_used ? formatDate(`${u.last_used}Z`) : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                    {data.other.total_tokens > 0 && (
                      <tfoot>
                        <tr className="border-t border-gray-100 text-gray-500">
                          <td className="py-2 text-xs">Admin &amp; removed users / others</td>
                          <td className="py-2 text-right tabular-nums">{formatTokens(data.other.input_tokens)}</td>
                          <td className="py-2 text-right tabular-nums">{formatTokens(data.other.output_tokens)}</td>
                          <td />
                        </tr>
                      </tfoot>
                    )}
                  </table>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </Card>
  )
}
