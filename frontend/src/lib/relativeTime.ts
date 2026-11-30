/** Compact relative time such as "2 hours ago" or "3 days ago". */
export function formatLastActive(iso: string | null | undefined): string {
  if (!iso) return '—'
  const hasZone = /(?:[zZ]|[+-]\d{2}:?\d{2})$/.test(iso)
  const then = new Date(hasZone ? iso : `${iso}Z`)
  if (Number.isNaN(then.getTime())) return '—'

  const seconds = Math.max(0, Math.floor((Date.now() - then.getTime()) / 1000))
  if (seconds < 60) return 'just now'

  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return minutes === 1 ? '1 minute ago' : `${minutes} minutes ago`

  const hours = Math.floor(minutes / 60)
  if (hours < 24) return hours === 1 ? '1 hour ago' : `${hours} hours ago`

  const days = Math.floor(hours / 24)
  if (days < 30) return days === 1 ? '1 day ago' : `${days} days ago`

  const months = Math.floor(days / 30)
  if (months < 12) return months === 1 ? '1 month ago' : `${months} months ago`

  const years = Math.floor(days / 365)
  return years === 1 ? '1 year ago' : `${years} years ago`
}
