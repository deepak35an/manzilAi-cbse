import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Copy, GraduationCap } from 'lucide-react'
import toast from 'react-hot-toast'
import Modal from '../ui/Modal'
import Input from '../ui/Input'
import Button from '../ui/Button'
import { addStudent, getOrgAvailableExams, type OrgStudent } from '../../services/orgApi'

function CredentialsModal({ student, onClose }: { student: OrgStudent; onClose: () => void }) {
  const [copiedUser, setCopiedUser] = useState(false)
  const [copiedPass, setCopiedPass] = useState(false)

  const copy = (text: string, setDone: (v: boolean) => void) => {
    navigator.clipboard.writeText(text)
    setDone(true)
    setTimeout(() => setDone(false), 2000)
  }

  return (
    <Modal isOpen onClose={onClose} title="Student Added Successfully">
      <div className="space-y-4">
        <p className="text-sm text-gray-600">
          <span className="font-semibold text-gray-900">{student.name}</span> has been registered.
          Share these credentials with the student — the password won't be shown again.
        </p>

        <div className="bg-gray-50 rounded-xl border border-gray-200 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-xs text-gray-400 uppercase font-semibold tracking-wide">Username</p>
              <p className="text-lg font-bold text-gray-900 font-mono mt-0.5">{student.username}</p>
            </div>
            <button
              onClick={() => copy(student.username!, setCopiedUser)}
              className="flex items-center gap-1.5 text-xs text-primary-600 hover:text-primary-700 font-medium px-3 py-1.5 rounded-lg hover:bg-primary-50 transition-all"
            >
              {copiedUser ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
              {copiedUser ? 'Copied!' : 'Copy'}
            </button>
          </div>

          <div className="border-t border-gray-200 pt-3 flex items-center justify-between">
            <div>
              <p className="text-xs text-gray-400 uppercase font-semibold tracking-wide">Password</p>
              <p className="text-lg font-bold text-gray-900 font-mono mt-0.5">{student.plain_password}</p>
            </div>
            <button
              onClick={() => copy(student.plain_password!, setCopiedPass)}
              className="flex items-center gap-1.5 text-xs text-primary-600 hover:text-primary-700 font-medium px-3 py-1.5 rounded-lg hover:bg-primary-50 transition-all"
            >
              {copiedPass ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
              {copiedPass ? 'Copied!' : 'Copy'}
            </button>
          </div>
        </div>

        <p className="text-xs text-amber-600 bg-amber-50 border border-amber-100 rounded-lg px-3 py-2">
          ⚠️ Save the password now — it cannot be recovered. You can reset it later from the student's detail page.
        </p>

        <Button className="w-full" onClick={onClose}>
          Done
        </Button>
      </div>
    </Modal>
  )
}

interface AddStudentModalProps {
  isOpen: boolean
  onClose: () => void
}

export default function AddStudentModal({ isOpen, onClose }: AddStudentModalProps) {
  const queryClient = useQueryClient()
  const { data: availableExams = [] } = useQuery({
    queryKey: ['org-available-exams'],
    queryFn: getOrgAvailableExams,
    enabled: isOpen,
  })

  const [newStudent, setNewStudent] = useState<OrgStudent | null>(null)
  const [phone, setPhone] = useState('')
  const [firstName, setFirstName] = useState('')
  const [lastName, setLastName] = useState('')
  const [email, setEmail] = useState('')
  const [className, setClassName] = useState('')
  const [section, setSection] = useState('')
  const [allocatedExams, setAllocatedExams] = useState<string[]>([])

  const resetForm = () => {
    setPhone('')
    setFirstName('')
    setLastName('')
    setEmail('')
    setClassName('')
    setSection('')
    setAllocatedExams([])
  }

  const closeForm = () => {
    resetForm()
    onClose()
  }

  const toggleExam = (exam: string) => {
    setAllocatedExams((prev) =>
      prev.includes(exam) ? prev.filter((e) => e !== exam) : [...prev, exam]
    )
  }

  const addMutation = useMutation({
    mutationFn: addStudent,
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ['org-students'] })
      queryClient.invalidateQueries({ queryKey: ['org-dashboard'] })
      closeForm()
      setNewStudent(data)
    },
    onError: (error: any) => {
      toast.error(error.response?.data?.detail || 'Failed to add student')
    },
  })

  const emailInvalid = email.length > 0 && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())

  return (
    <>
      <Modal isOpen={isOpen} onClose={closeForm} title="Add Student">
        <div className="space-y-4">
          <Input
            label="Phone"
            placeholder="10-digit phone number"
            value={phone}
            maxLength={10}
            onChange={(e) => setPhone(e.target.value.replace(/\D/g, '').slice(0, 10))}
          />
          {phone.length > 0 && phone.length !== 10 && (
            <p className="text-xs text-red-500 -mt-2">Phone number must be exactly 10 digits.</p>
          )}

          <div className="grid grid-cols-2 gap-3">
            <Input label="First Name" placeholder="e.g. John" value={firstName} onChange={(e) => setFirstName(e.target.value)} />
            <Input label="Last Name" placeholder="e.g. Smith" value={lastName} onChange={(e) => setLastName(e.target.value)} />
          </div>

          <Input
            label="Email (optional — for receiving credentials)"
            type="email"
            placeholder="student@example.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          {emailInvalid && (
            <p className="text-xs text-red-500 -mt-2">Please enter a valid email address.</p>
          )}

          <div className="grid grid-cols-2 gap-3">
            <Input label="Class (optional)" placeholder="e.g. 11, 12, UG" value={className} onChange={(e) => setClassName(e.target.value)} />
            <Input label="Section (optional)" placeholder="e.g. A, B" value={section} onChange={(e) => setSection(e.target.value)} />
          </div>

          {availableExams.length === 0 && (
            <p className="text-xs text-amber-700 bg-amber-50 border border-amber-100 rounded-lg px-3 py-2">
              Your organization has no tests enabled yet. Contact the platform admin to get test access.
            </p>
          )}
          {availableExams.length > 0 && (
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-2">
                Allocate Tests
                <span className="ml-1 text-xs text-gray-400 font-normal">(leave empty to allow all of your organization's tests)</span>
              </label>
              <div className="grid grid-cols-2 gap-2">
                {availableExams.map((exam) => (
                  <label
                    key={exam}
                    className={`flex items-center gap-2 px-3 py-2 rounded-lg border cursor-pointer transition-all text-sm ${
                      allocatedExams.includes(exam)
                        ? 'border-primary-500 bg-primary-50 text-primary-700 font-medium'
                        : 'border-gray-200 bg-gray-50 text-gray-600 hover:border-gray-300'
                    }`}
                  >
                    <input
                      type="checkbox"
                      className="w-3.5 h-3.5 accent-primary-600"
                      checked={allocatedExams.includes(exam)}
                      onChange={() => toggleExam(exam)}
                    />
                    <GraduationCap className="w-3.5 h-3.5 shrink-0" />
                    <span className="truncate">{exam.replace(/_/g, ' ')}</span>
                  </label>
                ))}
              </div>
            </div>
          )}

          <Button
            className="w-full"
            loading={addMutation.isPending}
            disabled={phone.length !== 10 || !firstName.trim() || emailInvalid}
            onClick={() => addMutation.mutate({
              phone,
              first_name: firstName.trim(),
              last_name: lastName.trim() || undefined,
              email: email.trim() || undefined,
              class_name: className || undefined,
              section: section || undefined,
              allocated_exams: allocatedExams.length > 0 ? allocatedExams : undefined,
            })}
          >
            Add Student
          </Button>
        </div>
      </Modal>

      {newStudent && (
        <CredentialsModal student={newStudent} onClose={() => setNewStudent(null)} />
      )}
    </>
  )
}
