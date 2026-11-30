import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { ChevronDown } from 'lucide-react'
import toast from 'react-hot-toast'
import StudentTable from '../../components/org/StudentTable'
import AddStudentModal from '../../components/org/AddStudentModal'
import Card from '../../components/ui/Card'
import Input from '../../components/ui/Input'
import Button from '../../components/ui/Button'
import { getOrgStudents, removeStudent, getOrgAvailableExams } from '../../services/orgApi'

export default function StudentManagement() {
  const queryClient = useQueryClient()
  const { data: students = [], isLoading } = useQuery({
    queryKey: ['org-students'],
    queryFn: getOrgStudents,
  })

  const { data: availableExams = [] } = useQuery({
    queryKey: ['org-available-exams'],
    queryFn: getOrgAvailableExams,
  })

  const [search, setSearch] = useState('')
  const [selectedBatch, setSelectedBatch] = useState<string>('all')
  const [showAdd, setShowAdd] = useState(false)

  const removeMutation = useMutation({
    mutationFn: removeStudent,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['org-students'] })
      queryClient.invalidateQueries({ queryKey: ['org-dashboard'] })
      toast.success('Student removed')
    },
    onError: (error: any) => {
      const message = error.response?.data?.detail || 'Failed to remove student'
      toast.error(message)
    },
  })

  const handleDelete = (student: any) => {
    if (window.confirm(`Are you sure you want to remove ${student.name} from your organization?`)) {
      removeMutation.mutate(student.id)
    }
  }

  const filtered = students.filter((s) => {
    const matchesSearch =
      s.name.toLowerCase().includes(search.toLowerCase()) ||
      s.phone.includes(search)

    if (selectedBatch === 'all') return matchesSearch
    if (selectedBatch === 'none') {
      return matchesSearch && (!s.all_batches || s.all_batches.length === 0)
    }

    const batchNum = parseInt(selectedBatch, 10)
    return matchesSearch && s.all_batches?.includes(batchNum)
  })

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Student Management</h1>
          <p className="text-sm text-gray-500">Monitor and manage student enrollments, batches, and details.</p>
        </div>
      </div>

      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-white p-4 rounded-xl border border-gray-100 shadow-sm">
        <div className="flex flex-1 flex-col sm:flex-row items-stretch sm:items-center gap-3">
          <div className="relative min-w-[210px]">
            <select
              value={selectedBatch}
              onChange={(e) => setSelectedBatch(e.target.value)}
              className="w-full appearance-none bg-gray-50 border border-gray-200 rounded-xl px-4 py-2 pr-10 text-sm font-semibold text-gray-700 hover:border-gray-300 focus:outline-none focus:ring-2 focus:ring-primary-500/20 focus:border-primary-500 transition-all cursor-pointer"
            >
              <option value="all">All Batches</option>
              <option value="3">Batch - 3 Months</option>
              <option value="6">Batch - 6 Months</option>
              <option value="9">Batch - 9 Months</option>
              <option value="12">Batch - 12 Months</option>
              <option value="none">Not Registered in Any Batch</option>
            </select>
            <ChevronDown className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
          </div>

          <div className="flex-1 max-w-md">
            <Input
              placeholder="Search by student name or phone number..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full bg-gray-50 border-gray-200 focus:bg-white"
            />
          </div>
        </div>

        <Button
          onClick={() => setShowAdd(true)}
          className="bg-primary-600 hover:bg-primary-700 text-white rounded-xl px-5 py-2 text-sm font-semibold shadow-sm transition-all"
        >
          Add Student
        </Button>
      </div>

      <Card className="overflow-hidden border border-gray-100 shadow-sm">
        {isLoading ? (
          <div className="text-center py-10 text-gray-400">Loading students...</div>
        ) : filtered.length > 0 ? (
          <StudentTable students={filtered} onDelete={handleDelete} availableExams={availableExams} />
        ) : (
          <div className="text-center py-16 text-gray-400">
            <p className="text-lg font-medium">No students found</p>
            <p className="text-sm mt-1">Try resetting filters or adding a new student.</p>
          </div>
        )}
      </Card>

      <AddStudentModal isOpen={showAdd} onClose={() => setShowAdd(false)} />
    </div>
  )
}
