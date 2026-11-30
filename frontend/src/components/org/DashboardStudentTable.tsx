import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { BookOpen, Download, Plus, Search } from 'lucide-react'
import Card from '../ui/Card'
import type { OrgStudent } from '../../services/orgApi'
import { formatLastActive } from '../../lib/relativeTime'
import { cn } from '../../lib/utils'

interface Props {
  students: OrgStudent[]
  isLoading: boolean
  onAddStudent: () => void
}

function scoreTone(score: number) {
  if (score >= 80) return 'bg-emerald-50 text-emerald-700'
  if (score >= 60) return 'bg-amber-50 text-amber-700'
  return 'bg-red-50 text-red-600'
}

function csvCell(value: string | number) {
  return `"${String(value).replace(/"/g, '""')}"`
}

function exportStudents(rows: OrgStudent[]) {
  const headers = ['Student Name', 'Email', 'Tests Completed', 'Avg Score', 'Last Active', 'Status']
  const lines = rows.map((student) => [
    student.name,
    student.email ?? '',
    student.tests_taken,
    student.tests_taken ? `${student.avg_score}%` : '',
    student.last_active ? formatLastActive(student.last_active) : '',
    student.status,
  ])
  const csv = [headers, ...lines].map((row) => row.map(csvCell).join(',')).join('\n')
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = 'student-performance.csv'
  link.click()
  URL.revokeObjectURL(url)
}

export default function DashboardStudentTable({ students, isLoading, onAddStudent }: Props) {
  const [search, setSearch] = useState('')

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase()
    if (!query) return students
    return students.filter((student) =>
      student.name.toLowerCase().includes(query) ||
      (student.email ?? '').toLowerCase().includes(query)
    )
  }, [students, search])

  return (
    <Card className="overflow-hidden">
      <div className="p-5 sm:p-6 border-b border-gray-100">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <h2 className="text-base font-semibold text-gray-900">Student Performance</h2>
            <p className="text-sm text-gray-400 mt-0.5">Overview of student activity and scores</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Link
              to="/org/question-banks"
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-primary-200 text-primary-700 text-sm font-medium hover:bg-primary-50 transition-colors"
            >
              <BookOpen className="w-4 h-4" />
              Question Bank
            </Link>
            <button
              type="button"
              onClick={() => exportStudents(filtered)}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-gray-200 text-gray-700 text-sm font-medium hover:bg-gray-50 transition-colors"
            >
              <Download className="w-4 h-4" />
              Export
            </button>
            <button
              type="button"
              onClick={onAddStudent}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-gray-900 text-white text-sm font-medium hover:bg-gray-800 transition-colors"
            >
              <Plus className="w-4 h-4" />
              Add Student
            </button>
          </div>
        </div>

        <div className="relative mt-4 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search students by name or email..."
            className="w-full bg-gray-50 border border-gray-200 rounded-xl pl-9 pr-3 py-2 text-sm text-gray-800 placeholder:text-gray-400 focus:outline-none focus:ring-2 focus:ring-primary-500/20 focus:border-primary-500 focus:bg-white"
          />
        </div>
      </div>

      {isLoading ? (
        <div className="text-center py-10 text-gray-400">Loading students...</div>
      ) : filtered.length === 0 ? (
        <div className="text-center py-16 text-gray-400">
          <p className="text-lg font-medium">No students found</p>
          <p className="text-sm mt-1">Try resetting filters or adding a new student.</p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-gray-100 bg-gray-50/60">
                {['Student Name', 'Email', 'Tests Completed', 'Avg Score', 'Last Active', 'Status', 'Actions'].map((header) => (
                  <th key={header} className="px-5 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wide whitespace-nowrap">
                    {header}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {filtered.map((student) => (
                <tr key={student.id} className="border-b border-gray-50 hover:bg-gray-50/80">
                  <td className="px-5 py-3.5 font-medium text-gray-900 whitespace-nowrap">{student.name}</td>
                  <td className="px-5 py-3.5 text-gray-500 whitespace-nowrap">{student.email || '—'}</td>
                  <td className="px-5 py-3.5 text-gray-700">{student.tests_taken}</td>
                  <td className="px-5 py-3.5">
                    {student.tests_taken > 0 ? (
                      <span className={cn('inline-flex px-2 py-0.5 rounded-md text-xs font-semibold tabular-nums', scoreTone(student.avg_score))}>
                        {Math.round(student.avg_score)}%
                      </span>
                    ) : (
                      <span className="text-gray-400">—</span>
                    )}
                  </td>
                  <td className="px-5 py-3.5 text-gray-500 whitespace-nowrap">{formatLastActive(student.last_active)}</td>
                  <td className="px-5 py-3.5">
                    <span
                      className={cn(
                        'inline-flex px-2.5 py-0.5 rounded-full text-xs font-medium',
                        student.status === 'active'
                          ? 'bg-primary-50 text-primary-700'
                          : 'bg-gray-100 text-gray-500'
                      )}
                    >
                      {student.status === 'active' ? 'Active' : 'Inactive'}
                    </span>
                  </td>
                  <td className="px-5 py-3.5 whitespace-nowrap">
                    <Link to={`/org/student/${student.id}`} className="text-primary-600 hover:text-primary-700 font-medium text-sm">
                      View Details
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}
