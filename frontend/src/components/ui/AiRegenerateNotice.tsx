import { AlertCircle, Loader2, RefreshCw } from 'lucide-react'

interface Props {
  onRegenerate: () => void
  loading?: boolean
  message?: string
}

/** Shown when an AI generation failed. Gemini is only called again on click. */
export default function AiRegenerateNotice({
  onRegenerate,
  loading = false,
  message = "We couldn't generate this right now.",
}: Props) {
  return (
    <div className="flex flex-col sm:flex-row sm:items-center gap-3 p-4 rounded-xl border border-warning-100 bg-warning-50">
      <div className="flex items-start gap-2 text-sm text-gray-700 flex-1">
        <AlertCircle className="w-4 h-4 text-warning-600 shrink-0 mt-0.5" />
        <span>{message} Your result is saved — you can try again.</span>
      </div>
      <button
        type="button"
        onClick={onRegenerate}
        disabled={loading}
        className="btn-outline flex items-center justify-center gap-2 px-4 py-2 text-sm disabled:opacity-60"
      >
        {loading ? (
          <Loader2 className="w-4 h-4 animate-spin" />
        ) : (
          <RefreshCw className="w-4 h-4" />
        )}
        {loading ? 'Regenerating…' : 'Regenerate'}
      </button>
    </div>
  )
}
