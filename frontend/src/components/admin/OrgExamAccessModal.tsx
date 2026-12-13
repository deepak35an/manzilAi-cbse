import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import Modal from '../ui/Modal'
import Button from '../ui/Button'
import Spinner from '../ui/Spinner'
import { cn } from '../../lib/utils'
import { getExamCatalog, setOrgExamAccess } from '../../services/adminApi'
import type { ExamCatalogItem, Organization } from '../../types/org'

interface OrgExamAccessModalProps {
  org: Organization | null
  onClose: () => void
}

export default function OrgExamAccessModal({ org, onClose }: OrgExamAccessModalProps) {
  const queryClient = useQueryClient()
  const { data: catalog = [], isLoading, isError } = useQuery({
    queryKey: ['admin-exam-catalog'],
    queryFn: getExamCatalog,
    enabled: !!org,
  })

  const [allowAll, setAllowAll] = useState(true)
  const [selected, setSelected] = useState<string[]>([])

  useEffect(() => {
    if (!org) return
    setAllowAll(org.allowed_exams == null)
    setSelected(org.allowed_exams ?? [])
  }, [org])

  const groups = useMemo(() => {
    const byGroup = new Map<string, ExamCatalogItem[]>()
    for (const item of catalog) {
      byGroup.set(item.group, [...(byGroup.get(item.group) ?? []), item])
    }
    return Array.from(byGroup.entries())
  }, [catalog])

  const saveMutation = useMutation({
    mutationFn: () => setOrgExamAccess(org!.id, allowAll ? null : selected),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['organizations'] })
      toast.success('Test access updated')
      onClose()
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to update test access'),
  })

  const toggle = (key: string) =>
    setSelected((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]))

  const toggleGroup = (items: ExamCatalogItem[]) => {
    const keys = items.map((i) => i.key)
    const allOn = keys.every((k) => selected.includes(k))
    setSelected((prev) => (allOn ? prev.filter((k) => !keys.includes(k)) : Array.from(new Set([...prev, ...keys]))))
  }

  return (
    <Modal isOpen={!!org} onClose={onClose} title={`Test Access — ${org?.name ?? ''}`} className="max-w-2xl">
      <div className="space-y-4">
        <p className="text-sm text-gray-500">
          Choose which tests this organization can use. The organization admin can then assign these tests to
          individual students.
        </p>

        <label className="flex items-center justify-between gap-3 px-3 py-2.5 rounded-xl border border-gray-200 bg-gray-50 cursor-pointer">
          <span className="text-sm font-medium text-gray-800">Allow all tests (including tests added later)</span>
          <input
            type="checkbox"
            className="w-4 h-4 accent-primary-600"
            checked={allowAll}
            onChange={(e) => setAllowAll(e.target.checked)}
          />
        </label>

        {!allowAll && (
          <div className="space-y-4">
            {isLoading && (
              <div className="flex justify-center py-6">
                <Spinner />
              </div>
            )}
            {isError && <p className="text-sm text-red-600">Could not load the test list.</p>}
            {groups.map(([group, items]) => {
              const allOn = items.every((i) => selected.includes(i.key))
              return (
                <div key={group}>
                  <div className="flex items-center justify-between mb-2">
                    <h4 className="text-xs font-semibold uppercase tracking-wide text-gray-500">{group}</h4>
                    <button
                      type="button"
                      className="text-xs font-medium text-primary-600 hover:text-primary-700"
                      onClick={() => toggleGroup(items)}
                    >
                      {allOn ? 'Clear' : 'Select all'}
                    </button>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {items.map((item) => {
                      const checked = selected.includes(item.key)
                      return (
                        <label
                          key={item.key}
                          className={cn(
                            'flex items-center gap-2 px-3 py-2 rounded-lg border cursor-pointer transition-all text-sm',
                            checked
                              ? 'border-primary-500 bg-primary-50 text-primary-700 font-medium'
                              : 'border-gray-200 bg-white text-gray-600 hover:border-gray-300'
                          )}
                        >
                          <input
                            type="checkbox"
                            className="w-3.5 h-3.5 accent-primary-600"
                            checked={checked}
                            onChange={() => toggle(item.key)}
                          />
                          <span className="truncate">{item.label}</span>
                        </label>
                      )
                    })}
                  </div>
                </div>
              )
            })}
            {selected.length === 0 && !isLoading && (
              <p className="text-xs text-amber-700 bg-amber-50 border border-amber-100 rounded-lg px-3 py-2">
                No tests selected. Students in this organization will not be able to start any test.
              </p>
            )}
          </div>
        )}

        <Button className="w-full" loading={saveMutation.isPending} onClick={() => saveMutation.mutate()}>
          Save Test Access
        </Button>
      </div>
    </Modal>
  )
}
