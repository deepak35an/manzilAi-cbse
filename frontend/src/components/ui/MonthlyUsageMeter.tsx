import { formatTokensCompact } from '../../lib/aiUsage'
import { cn } from '../../lib/utils'

interface MonthlyUsageMeterProps {
  used: number
  /** null = unlimited */
  limit: number | null
  className?: string
}

export default function MonthlyUsageMeter({ used, limit, className }: MonthlyUsageMeterProps) {
  if (limit == null) {
    return (
      <div className={cn('text-xs tabular-nums text-gray-600', className)}>
        {formatTokensCompact(used)} <span className="text-gray-400">/ Unlimited</span>
      </div>
    )
  }
  const pct = limit > 0 ? Math.min((used / limit) * 100, 100) : 100
  const color = pct >= 100 ? 'bg-red-500' : pct >= 80 ? 'bg-amber-500' : 'bg-emerald-500'
  return (
    <div className={cn('min-w-[110px]', className)}>
      <div className="text-xs tabular-nums text-gray-600">
        {formatTokensCompact(used)} <span className="text-gray-400">/ {formatTokensCompact(limit)}</span>
      </div>
      <div className="h-1.5 bg-gray-100 rounded-full mt-1 overflow-hidden">
        <div className={cn('h-full rounded-full', color)} style={{ width: `${Math.max(pct, 2)}%` }} />
      </div>
    </div>
  )
}
