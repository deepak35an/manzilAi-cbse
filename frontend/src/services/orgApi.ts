import api from './api'
import { ContentRegistryItem } from '../types/admin'

export const requestQuestionBank = (formData: FormData) =>
  api.post('/org/request-question-bank', formData, { headers: { 'Content-Type': 'multipart/form-data' } }).then((r) => r.data)

export const getGeneratedJson = (taskId: string) =>
  api.get(`/org/generated-json/${taskId}`).then((r) => r.data)

export const reviewQuestionBank = (data: { task_id: string; questions: Record<string, unknown>[] }) =>
  api.post('/org/review-question-bank', data).then((r) => r.data)

export const confirmQuestionBank = (data: { task_id: string }) =>
  api.post('/org/confirm-question-bank', data).then((r) => r.data)

export interface OrgStudent {
  id: string
  name: string
  phone: string
  email: string | null
  tests_taken: number
  avg_score: number
  avg_marks?: number
  avg_max_marks?: number
  status: string
  last_active?: string | null
  duration_months?: number | null
  started_at?: string | null
  all_batches?: number[]
  class_name?: string | null
  section?: string | null
  allocated_exams?: string[]
  username?: string | null
  plain_password?: string | null  // Only present once at creation
}

export interface StudentPlanInfo {
  duration_months: number | null
  started_at: string | null
  current_week: number | null
}

export interface CuetBatchInfo {
  duration_months: number | null
  subjects: string[]
  started_at: string | null
  current_week: number | null
}

export interface EnrolledBatchInfo {
  exam: string
  is_cuet: boolean
  subjects: string[]
  duration_months: number | null
  started_at: string | null
  current_week: number | null
  plan_id?: string | null
  plan_ids?: string[]
}

export interface StudentDetail {
  id: string
  name: string
  phone: string
  email: string | null
  duration_months: number | null
  started_at: string | null
  current_week: number | null
  tests_taken: number
  avg_score: number
  avg_marks?: number
  avg_max_marks?: number
  recent_tests: {
    id: string
    total_score: number
    max_score: number
    marks?: number
    max_marks?: number
    theta_final: number
    created_at: string
    test_name: string
  }[]
  all_batches: number[]
  exam?: string | null
  plans?: StudentPlanInfo[]
  cuet_batches?: CuetBatchInfo[]   // populated for CUET students
  enrolled_batches?: EnrolledBatchInfo[]  // All enrolled batches (CUET & non-CUET)
  class_name?: string | null
  section?: string | null
  allocated_exams?: string[]
  username?: string | null  // student's login username
}

export const getOrgStudents = () =>
  api.get<OrgStudent[]>('/org/students').then((r) => r.data)

export const getOrgStudentDetail = (studentId: string, params?: { plan_id?: string; duration_months?: number }) =>
  api.get<StudentDetail>(`/org/students/${studentId}`, { params }).then((r) => r.data)

export const addStudent = (data: { phone: string; first_name: string; last_name?: string; email?: string; class_name?: string; section?: string; allocated_exams?: string[] }) =>
  api.post<OrgStudent>('/org/students', data).then((r) => r.data)

export const bulkAddStudents = (data: { students: Record<string, string>[] }) =>
  api.post<OrgStudent[]>('/org/students/bulk', data).then((r) => r.data)

export const removeStudent = (studentId: string) =>
  api.delete(`/org/students/${studentId}`).then((r) => r.data)

export const updateStudent = (studentId: string, data: { phone?: string; email?: string; class_name?: string; section?: string; allocated_exams?: string[] }) =>
  api.patch<OrgStudent>(`/org/students/${studentId}`, data).then((r) => r.data)

export const resetStudentCredentials = (studentId: string) =>
  api.post<{ message: string; username: string; new_password: string }>(`/org/students/${studentId}/reset-credentials`).then((r) => r.data)

export const revealStudentPassword = (studentId: string) =>
  api.post<{ username: string; password: string }>(`/org/students/${studentId}/reveal-password`).then((r) => r.data)



export const getOrgAvailableExams = () =>
  api.get<string[]>('/org/available-exams').then((r) => r.data)



// ── Dashboard types ───────────────────────────────────────────────────────

export interface BatchCount {
  batch: string
  count: number
}

export interface BatchAvgScore {
  batch: string
  avg_score: number
}

/** One marks range (out of TOPIC_TEST_MAX_MARKS); remaining keys are batch series ('topic_wise', legacy 'N_months'). */
export interface ScoreDistBucket {
  marks: string
  [batchKey: string]: string | number
}

export const TOPIC_TEST_MAX_MARKS = 20

export interface WeeklyActiveUser {
  week: string
  active_users: number
}

export interface PerformanceTrendPoint {
  month: string
  avg_score: number
}

export interface CompetencyDistribution {
  beginner: number
  intermediate: number
  advanced: number
  expert: number
}

export interface OrgDashboardData {
  total_students: number
  total_tests: number
  completion_rate: number
  tests_this_month: number
  average_score: number
  performance_trend: PerformanceTrendPoint[]
  competency: CompetencyDistribution
  available_exams: string[]
  selected_exam: string | null
  students_per_batch: BatchCount[]
  avg_score_per_batch: BatchAvgScore[]
  score_distribution: ScoreDistBucket[]
  weekly_active_users: WeeklyActiveUser[]
}

export const getOrgDashboard = (exam?: string) =>
  api.get<OrgDashboardData>('/org/dashboard', { params: exam ? { exam } : {} }).then((r) => r.data)

export interface QuestionBankFolder {
  root_folder: string
  subfolder: string
  bank_count: number
  total_questions: number
}

export const getOrgQuestionBankFolders = () =>
  api.get<QuestionBankFolder[]>('/org/question-bank-folders').then((r) => r.data)

export const getOrgQuestionBanks = (subfolder?: string) =>
  api.get<ContentRegistryItem[]>('/org/question-banks', { params: subfolder ? { subfolder } : {} }).then((r) => r.data)

export interface SyllabusSubtopic {
  name: string
  count: number
}

export interface SyllabusTopic {
  topic: string
  question_count: number
  subtopics: SyllabusSubtopic[]
  source_papers: string[]
}

export interface SyllabusSubject {
  subject: string
  total_questions: number
  total_topics: number
  topics: SyllabusTopic[]
}

export interface OrgSyllabusData {
  exam_folder: string
  last_updated: string
  processed_files_count: number
  processed_papers: string[]
  total_subjects: number
  subjects: SyllabusSubject[]
}

export const getOrgSyllabus = (subfolder: string) =>
  api.get<OrgSyllabusData>(`/org/syllabus/${subfolder}`).then((r) => r.data)


export interface OrgStudentHistory {
  total: number
  results: any[]
}

export const getOrgStudentHistory = (studentId: string, limit = 20, offset = 0, params?: { plan_id?: string; duration_months?: number }) =>
  api.get<OrgStudentHistory>(`/org/students/${studentId}/history`, { params: { limit, offset, ...params } }).then((r) => r.data)

export interface OrgStudentPerformanceReport {
  top_strengths: string[]
  top_weaknesses: string[]
  strengths: any[]
  weaknesses: any[]
  all_topics: any[]
  ai_summary: string | null
}

export const getOrgStudentPerformanceReport = (studentId: string, params?: { plan_id?: string; duration_months?: number }) =>
  api.get<OrgStudentPerformanceReport>(`/org/students/${studentId}/performance-report`, { params }).then((r) => r.data)

// ── AI usage (LLM context length: input + output tokens) ─────────────────────

export interface AiUsageTotals {
  input_tokens: number
  output_tokens: number
  total_tokens: number
  calls: number
}

export interface AiUsageByFeature extends AiUsageTotals {
  feature: string
}

export interface OrgAiUsageStudent extends AiUsageTotals {
  student_id: string
  name: string
  phone: string
  class_name: string | null
  section: string | null
  last_used: string | null
  ai_enabled: boolean
  /** The student's own cap; null = uses the organization default. */
  monthly_token_limit: number | null
  /** Cap actually applied (own cap or org default); null = unlimited. */
  effective_limit: number | null
  /** Tokens used since the 1st of the current month (UTC). */
  month_used_tokens: number
}

export interface OrgAiUsage {
  /** null = all time */
  period_days: number | null
  totals: AiUsageTotals
  by_feature: AiUsageByFeature[]
  students: OrgAiUsageStudent[]
  /** Usage not tied to a current student (admin question-bank generation, removed students). */
  other: AiUsageTotals
}

/** days = 0 means all time. */
export const getOrgAiUsage = (days = 30) =>
  api.get<OrgAiUsage>('/org/ai-usage', { params: { days } }).then((r) => r.data)

export interface OrgStudentAiUsage {
  student_id: string
  name: string
  period_days: number | null
  totals: AiUsageTotals
  by_feature: AiUsageByFeature[]
  recent: {
    created_at: string
    feature: string
    model: string
    input_tokens: number
    output_tokens: number
    total_tokens: number
  }[]
}

export const getOrgStudentAiUsage = (studentId: string, days = 30) =>
  api.get<OrgStudentAiUsage>(`/org/students/${studentId}/ai-usage`, { params: { days } }).then((r) => r.data)

export interface OrgAiLimits {
  platform_ai_enabled: boolean
  /** Set by the super admin. */
  ai_enabled: boolean
  /** Organization's monthly cap set by the super admin; null = unlimited. */
  monthly_token_limit: number | null
  /** Cap for students without their own cap; null = unlimited. */
  default_student_limit: number | null
  month_used_tokens: number
  /** YYYY-MM-DD (UTC) when monthly limits reset. */
  limit_resets_on: string
}

export const getOrgAiLimits = () => api.get<OrgAiLimits>('/org/ai-limits').then((r) => r.data)

export const setOrgDefaultStudentAiLimit = (default_student_limit: number | null) =>
  api.put<OrgAiLimits>('/org/ai-limits', { default_student_limit }).then((r) => r.data)

export const setStudentAiLimits = (
  studentId: string,
  body: { ai_enabled: boolean; monthly_token_limit: number | null },
) => api.put(`/org/students/${studentId}/ai-limits`, body).then((r) => r.data)

export interface OrgTopicItem {
  topic: string
  subject: string
  avg_score: number
  attempts: number
  student_count: number
  level: 'strong' | 'moderate' | 'weak'
  /** Mean percentage across tests that included this topic. */
  avg_score_pct?: number
  highest_score?: number
  lowest_score?: number
  /** Correct answers among attempted questions, as a percentage. */
  accuracy?: number
  test_count?: number
}

export interface OrgTopicBreakdownData {
  strengths: OrgTopicItem[]
  weaknesses: OrgTopicItem[]
  all_topics: OrgTopicItem[]
  total_students_with_data: number
}

export const getOrgTopicBreakdown = (exam?: string) =>
  api.get<OrgTopicBreakdownData>('/org/topic-breakdown', { params: exam ? { exam } : {} }).then((r) => r.data)

export interface ExamTestTimeSetting {
  exam: string
  label: string
  test_time_minutes: number
  is_custom: boolean
}

export interface OrgSettings {
  default_test_time_minutes: number
  test_time_minutes: number
  exams: ExamTestTimeSetting[]
}

export const getOrgSettings = () =>
  api.get<OrgSettings>('/org/settings').then((r) => r.data)

export const updateOrgSettings = (data: {
  default_test_time_minutes?: number
  exam_times?: Record<string, number>
  test_time_minutes?: number
}) => api.patch<OrgSettings>('/org/settings', data).then((r) => r.data)


