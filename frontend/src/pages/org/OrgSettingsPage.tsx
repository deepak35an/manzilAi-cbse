import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Clock, Save } from 'lucide-react'
import toast from 'react-hot-toast'
import Spinner from '../../components/ui/Spinner'
import { getOrgSettings, updateOrgSettings } from '../../services/orgApi'

export default function OrgSettingsPage() {
  const queryClient = useQueryClient()
  const { data, isLoading } = useQuery({
    queryKey: ['org-settings'],
    queryFn: getOrgSettings,
  })

  const [defaultMinutes, setDefaultMinutes] = useState(30)
  const [examMinutes, setExamMinutes] = useState<Record<string, number>>({})

  useEffect(() => {
    if (!data) return
    setDefaultMinutes(data.default_test_time_minutes ?? data.test_time_minutes ?? 30)
    const next: Record<string, number> = {}
    for (const exam of data.exams || []) {
      next[exam.exam] = exam.test_time_minutes
    }
    setExamMinutes(next)
  }, [data])

  const saveMutation = useMutation({
    mutationFn: () =>
      updateOrgSettings({
        default_test_time_minutes: defaultMinutes,
        exam_times: examMinutes,
      }),
    onSuccess: (res) => {
      queryClient.setQueryData(['org-settings'], res)
      toast.success('Test timings saved')
    },
    onError: (err: unknown) => {
      const message =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        'Failed to save settings'
      toast.error(typeof message === 'string' ? message : 'Failed to save settings')
    },
  })

  const invalidDefault = !Number.isFinite(defaultMinutes) || defaultMinutes < 1 || defaultMinutes > 180
  const invalidExam = Object.values(examMinutes).some((m) => !Number.isFinite(m) || m < 1 || m > 180)

  const unchanged = useMemo(() => {
    if (!data) return true
    if ((data.default_test_time_minutes ?? data.test_time_minutes) !== defaultMinutes) return false
    for (const exam of data.exams || []) {
      if ((examMinutes[exam.exam] ?? defaultMinutes) !== exam.test_time_minutes) return false
    }
    return true
  }, [data, defaultMinutes, examMinutes])

  if (isLoading) {
    return (
      <div className="flex justify-center py-20">
        <Spinner size="lg" />
      </div>
    )
  }

  const exams = data?.exams || []

  return (
    <div className="max-w-2xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Settings</h1>
        <p className="text-sm text-gray-500 mt-1">
          Set a different time limit for each exam/test your organization offers.
        </p>
      </div>

      <div className="card p-6 space-y-5">
        <div className="flex items-start gap-3">
          <div className="w-10 h-10 rounded-xl bg-primary-50 text-primary-600 flex items-center justify-center shrink-0">
            <Clock className="w-5 h-5" />
          </div>
          <div>
            <h2 className="font-semibold text-gray-900">Default test time</h2>
            <p className="text-sm text-gray-500 mt-0.5">
              Used for any exam that does not have its own value below. Default is 30 minutes.
            </p>
          </div>
        </div>

        <div>
          <label htmlFor="default-test-time" className="block text-sm font-medium text-gray-700 mb-1.5">
            Default minutes
          </label>
          <input
            id="default-test-time"
            type="number"
            min={1}
            max={180}
            value={defaultMinutes}
            onChange={(e) => setDefaultMinutes(parseInt(e.target.value, 10) || 0)}
            className="w-40 rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary-500"
          />
          {invalidDefault && (
            <p className="text-xs text-red-500 mt-1.5">Enter a value between 1 and 180 minutes.</p>
          )}
        </div>
      </div>

      <div className="card p-6 space-y-4">
        <div>
          <h2 className="font-semibold text-gray-900">Time per exam / test</h2>
          <p className="text-sm text-gray-500 mt-0.5">
            Override the default for individual subjects or exams.
          </p>
        </div>

        {exams.length === 0 ? (
          <p className="text-sm text-gray-500">
            No exams are available for your organization yet. Ask the platform admin to grant exam access.
          </p>
        ) : (
          <div className="divide-y divide-gray-100 border border-gray-100 rounded-xl overflow-hidden">
            {exams.map((exam) => (
              <div
                key={exam.exam}
                className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 px-4 py-3 bg-white"
              >
                <div className="min-w-0">
                  <p className="text-sm font-medium text-gray-900 truncate">{exam.label}</p>
                  <p className="text-xs text-gray-400 font-mono truncate">{exam.exam}</p>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <input
                    type="number"
                    min={1}
                    max={180}
                    aria-label={`Minutes for ${exam.label}`}
                    value={examMinutes[exam.exam] ?? defaultMinutes}
                    onChange={(e) => {
                      const value = parseInt(e.target.value, 10) || 0
                      setExamMinutes((prev) => ({ ...prev, [exam.exam]: value }))
                    }}
                    className="w-24 rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary-500"
                  />
                  <span className="text-sm text-gray-500">min</span>
                </div>
              </div>
            ))}
          </div>
        )}

        {invalidExam && (
          <p className="text-xs text-red-500">Each exam time must be between 1 and 180 minutes.</p>
        )}

        <button
          type="button"
          onClick={() => saveMutation.mutate()}
          disabled={invalidDefault || invalidExam || unchanged || saveMutation.isPending}
          className="btn-primary inline-flex items-center gap-2"
        >
          <Save className="w-4 h-4" />
          {saveMutation.isPending ? 'Saving…' : 'Save timings'}
        </button>
      </div>
    </div>
  )
}
