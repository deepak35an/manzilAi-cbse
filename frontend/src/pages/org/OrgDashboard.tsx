import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { BookOpen, TrendingUp, Users } from 'lucide-react'
import ExamFilter from '../../components/org/ExamFilter'
import PerformanceTrendChart from '../../components/org/PerformanceTrendChart'
import CompetencyDonut from '../../components/org/CompetencyDonut'
import TopicScoreChart from '../../components/org/TopicScoreChart'
import DashboardStudentTable from '../../components/org/DashboardStudentTable'
import AddStudentModal from '../../components/org/AddStudentModal'
import Spinner from '../../components/ui/Spinner'
import { getOrgDashboard, getOrgStudents, getOrgTopicBreakdown } from '../../services/orgApi'
import { useAuth } from '../../context/AuthContext'

const EMPTY_COMPETENCY = { beginner: 0, intermediate: 0, advanced: 0, expert: 0 }

function formatCount(value: number) {
  return value.toLocaleString('en-US')
}

export default function OrgDashboard() {
  const { user } = useAuth()
  const [selectedExam, setSelectedExam] = useState<string | undefined>(undefined)
  const [showAdd, setShowAdd] = useState(false)

  const { data, isLoading } = useQuery({
    queryKey: ['org-dashboard', selectedExam],
    queryFn: () => getOrgDashboard(selectedExam),
    placeholderData: keepPreviousData,
  })

  const effectiveExam = selectedExam || data?.selected_exam || undefined
  const examForQueries = effectiveExam && effectiveExam !== 'No exams' ? effectiveExam : undefined

  const { data: topics, isLoading: topicsLoading } = useQuery({
    queryKey: ['org-topic-breakdown', examForQueries ?? 'all'],
    queryFn: () => getOrgTopicBreakdown(examForQueries),
    enabled: !!data,
    placeholderData: keepPreviousData,
  })

  const { data: students = [], isLoading: studentsLoading } = useQuery({
    queryKey: ['org-students'],
    queryFn: getOrgStudents,
  })

  if (isLoading && !data) {
    return (
      <div className="flex justify-center py-20">
        <Spinner size="lg" />
      </div>
    )
  }

  const orgName = user?.org_name || 'Organization'
  const headingExam = data?.selected_exam && data.selected_exam !== 'No exams'
    ? data.selected_exam
    : examForQueries
  const examLabel = headingExam ? headingExam.replace(/_/g, ' ') : null
  const title = examLabel ? `${orgName} - ${examLabel}` : orgName
  const exams = (data?.available_exams || []).filter((exam) => exam !== 'No exams')
  const averageLabel = (data?.tests_this_month || 0) > 0
    ? `${Number(data?.average_score ?? 0).toFixed(1)}%`
    : '—'

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">{title}</h1>
          <p className="text-sm text-gray-500 mt-1">Manage your students and track performance analytics.</p>
        </div>
        {exams.length > 0 && (
          <ExamFilter
            exams={exams}
            selected={selectedExam || examForQueries || exams[0]}
            onChange={(exam) => setSelectedExam(exam)}
          />
        )}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="rounded-2xl bg-gradient-to-br from-violet-500 to-purple-600 text-white p-5 shadow-sm min-h-[148px] flex flex-col">
          <div className="w-10 h-10 rounded-xl bg-white/20 flex items-center justify-center">
            <Users className="w-5 h-5" />
          </div>
          <p className="text-3xl font-bold mt-auto pt-4 tabular-nums">{formatCount(data?.total_students || 0)}</p>
          <p className="text-sm text-white/80 mt-1">Total Students</p>
        </div>

        <div className="rounded-2xl bg-white border border-gray-100 shadow-sm p-5 min-h-[148px] flex flex-col">
          <div className="flex items-start justify-between">
            <p className="text-3xl font-bold text-gray-900 tabular-nums">{formatCount(data?.tests_this_month || 0)}</p>
            <div className="w-10 h-10 rounded-xl bg-emerald-50 flex items-center justify-center">
              <TrendingUp className="w-5 h-5 text-emerald-500" />
            </div>
          </div>
          <p className="text-sm text-gray-500 mt-auto pt-3">Tests This Month</p>
        </div>

        <div className="rounded-2xl bg-white border border-gray-100 shadow-sm p-5 min-h-[148px] flex flex-col">
          <div className="flex items-start justify-between">
            <p className="text-3xl font-bold text-gray-900 tabular-nums">{averageLabel}</p>
            <div className="w-10 h-10 rounded-xl bg-violet-50 flex items-center justify-center">
              <TrendingUp className="w-5 h-5 text-violet-500" />
            </div>
          </div>
          <p className="text-sm text-gray-500 mt-auto pt-3">Average Score</p>
        </div>

        <div className="rounded-2xl bg-white border border-gray-100 shadow-sm p-5 min-h-[148px] flex flex-col">
          <div className="flex items-start justify-between">
            <p className="text-3xl font-bold text-gray-900 tabular-nums">{formatCount(data?.total_tests || 0)}</p>
            <div className="w-10 h-10 rounded-xl bg-sky-50 flex items-center justify-center">
              <BookOpen className="w-5 h-5 text-sky-500" />
            </div>
          </div>
          <p className="text-sm text-gray-500 mt-auto pt-3">Total Given Tests</p>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-5 gap-6">
        <div className="lg:col-span-3">
          <PerformanceTrendChart data={data?.performance_trend || []} />
        </div>
        <div className="lg:col-span-2">
          <CompetencyDonut data={data?.competency || EMPTY_COMPETENCY} />
        </div>
      </div>

      {topicsLoading && !topics ? (
        <div className="h-80 rounded-2xl bg-white border border-gray-100 animate-pulse" />
      ) : (
        <TopicScoreChart topics={topics?.all_topics || []} />
      )}

      <DashboardStudentTable
        students={students}
        isLoading={studentsLoading}
        onAddStudent={() => setShowAdd(true)}
      />

      <AddStudentModal isOpen={showAdd} onClose={() => setShowAdd(false)} />
    </div>
  )
}
