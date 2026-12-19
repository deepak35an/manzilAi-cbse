import { useEffect, useState } from 'react'
import Modal from './Modal'
import Button from './Button'
import Input from './Input'
import Toggle from './Toggle'
import { formatTokens } from '../../lib/aiUsage'

export interface AiLimitValues {
  ai_enabled: boolean
  /** null = unlimited (or "use default" when a fallback is described) */
  monthly_token_limit: number | null
}

interface AiLimitModalProps {
  isOpen: boolean
  onClose: () => void
  title: string
  description?: string
  initial: AiLimitValues
  monthUsed?: number
  /** Hide the on/off switch (e.g. when editing a default limit). */
  showToggle?: boolean
  /** What an empty limit means, e.g. "Unlimited" or "Use organization default (50,000)". */
  emptyLimitLabel?: string
  saving?: boolean
  onSave: (values: AiLimitValues) => void
}

export default function AiLimitModal({
  isOpen,
  onClose,
  title,
  description,
  initial,
  monthUsed,
  showToggle = true,
  emptyLimitLabel = 'Unlimited',
  saving,
  onSave,
}: AiLimitModalProps) {
  const [enabled, setEnabled] = useState(initial.ai_enabled)
  const [limitText, setLimitText] = useState('')
  const [error, setError] = useState<string>()

  useEffect(() => {
    if (!isOpen) return
    setEnabled(initial.ai_enabled)
    setLimitText(initial.monthly_token_limit != null ? String(initial.monthly_token_limit) : '')
    setError(undefined)
  }, [isOpen, initial.ai_enabled, initial.monthly_token_limit])

  const submit = () => {
    const cleaned = limitText.replace(/[\s,_]/g, '')
    if (cleaned === '') return onSave({ ai_enabled: enabled, monthly_token_limit: null })
    const n = Number(cleaned)
    if (!Number.isInteger(n) || n < 1) {
      setError('Enter a whole number of tokens, or leave empty.')
      return
    }
    onSave({ ai_enabled: enabled, monthly_token_limit: n })
  }

  return (
    <Modal isOpen={isOpen} onClose={onClose} title={title}>
      <div className="space-y-4">
        {description && <p className="text-sm text-gray-500">{description}</p>}

        {showToggle && (
          <div className="flex items-center justify-between gap-3 px-3 py-2.5 rounded-xl border border-gray-200 bg-gray-50">
            <div>
              <p className="text-sm font-medium text-gray-800">AI features</p>
              <p className="text-xs text-gray-500">{enabled ? 'Enabled' : 'Disabled — every AI request is refused'}</p>
            </div>
            <Toggle checked={enabled} onChange={setEnabled} label="AI features" />
          </div>
        )}

        <div>
          <Input
            id="ai-monthly-limit"
            label="Monthly token limit"
            inputMode="numeric"
            placeholder={emptyLimitLabel}
            value={limitText}
            onChange={(e) => {
              setLimitText(e.target.value)
              setError(undefined)
            }}
            error={error}
          />
          <p className="mt-1 text-xs text-gray-400">
            Input + output tokens per calendar month. Leave empty for: {emptyLimitLabel}.
            {monthUsed != null && <> Used this month: <b>{formatTokens(monthUsed)}</b>.</>}
          </p>
        </div>

        <div className="flex gap-2 justify-end">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button loading={saving} onClick={submit}>Save</Button>
        </div>
      </div>
    </Modal>
  )
}
