import { useState, useEffect, useCallback, useRef } from 'react'
import api from '../api/client'
import { useToast } from '../context/ToastContext'

function timeAgo(ts) {
  if (!ts) return ''
  let t = parseFloat(ts)
  if (t > 1e12) t = t / 1000          // ClickUp + Postgres mirror send epoch ms
  const seconds = Math.floor(Date.now() / 1000 - t)
  if (seconds < 60) return `${seconds}s ago`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  const days = Math.floor(hours / 24)
  return `${days}d ago`
}

const PRIORITY_COLORS = {
  urgent: 'bg-red-100 text-red-700 border border-red-200',
  high: 'bg-orange-100 text-orange-700 border border-orange-200',
  normal: 'bg-blue-100 text-blue-700 border border-blue-200',
  low: 'bg-slate-100 text-slate-600 border border-slate-200',
}

const STATUS_STYLE = {
  'to do': 'bg-slate-100 text-slate-600',
  'to-do': 'bg-slate-100 text-slate-600',
  'in progress': 'bg-amber-100 text-amber-700',
  'implementation': 'bg-amber-100 text-amber-700',
  'client review': 'bg-purple-100 text-purple-700',
  done: 'bg-green-100 text-green-700',
  'not required': 'bg-gray-100 text-gray-500',
}

function Spinner() {
  return (
    <div className="inline-block w-3.5 h-3.5 border-2 border-slate-200 border-t-blue-500 rounded-full animate-spin" />
  )
}

function DraftCard({ draft, tenantId, onApproved, onDeleted }) {
  const { success: toastSuccess, error: toastError } = useToast()
  const [title, setTitle] = useState(draft.title || '')
  const [description, setDescription] = useState(draft.description || '')
  const [priority, setPriority] = useState(draft.priority || 'normal')
  const [saving, setSaving] = useState(false)
  const [approving, setApproving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [approveConfirm, setApproveConfirm] = useState(false)
  const [deleteConfirm, setDeleteConfirm] = useState(false)
  const [approved, setApproved] = useState(false)
  const [approvedUrl, setApprovedUrl] = useState(null)
  const [error, setError] = useState(null)
  const [visible, setVisible] = useState(true)

  const autoSave = async (field, value) => {
    setSaving(true)
    setError(null)
    try {
      await api.put(`/api/clickup/drafts/${draft.draft_id}`, { [field]: value })
    } catch (e) {
      const msg = e.response?.data?.detail || 'Auto-save failed.'
      setError(msg)
      toastError(msg)
    } finally {
      setSaving(false)
    }
  }

  const handleApprove = async () => {
    setApproving(true)
    setError(null)
    try {
      const params = tenantId ? `?tenant_id=${tenantId}` : ''
      const res = await api.post(`/api/clickup/drafts/${draft.draft_id}/approve${params}`)
      setApproved(true)
      setApprovedUrl(res.data?.clickup_url || null)
      setTimeout(() => {
        setVisible(false)
        toastSuccess('Task created in ClickUp')
      onApproved(draft.draft_id)
      }, 2500)
    } catch (e) {
      const msg = e.response?.data?.detail || 'Failed to approve draft.'
      setError(msg)
      toastError(msg)
      setApproving(false)
      setApproveConfirm(false)
    }
  }

  const handleDelete = async () => {
    setDeleting(true)
    setError(null)
    try {
      const params = tenantId ? `?tenant_id=${tenantId}` : ''
      await api.delete(`/api/clickup/drafts/${draft.draft_id}${params}`)
      setVisible(false)
      toastSuccess('Draft deleted')
      onDeleted(draft.draft_id)
    } catch (e) {
      const msg = e.response?.data?.detail || 'Failed to delete draft.'
      setError(msg)
      toastError(msg)
      setDeleting(false)
      setDeleteConfirm(false)
    }
  }

  if (!visible) return null

  const sourceIds = draft.source_message_ids || []

  return (
    <div className={`bg-white border border-slate-200 rounded-xl p-4 shadow-sm transition-all ${approved ? 'opacity-60' : ''}`}>
      {approved ? (
        <div className="flex items-center gap-2 text-green-700">
          <span className="text-lg">✓</span>
          <span className="text-sm font-medium">Created in ClickUp</span>
          {approvedUrl && (
            <a href={approvedUrl} target="_blank" rel="noreferrer" className="text-xs text-blue-600 hover:underline ml-1">
              Open ↗
            </a>
          )}
        </div>
      ) : (
        <>
          {/* Editable title */}
          <input
            className="w-full text-sm font-semibold text-slate-900 border-0 border-b border-transparent hover:border-slate-200 focus:border-blue-400 focus:outline-none pb-1 mb-2 bg-transparent transition-colors"
            value={title}
            onChange={e => setTitle(e.target.value)}
            onBlur={() => autoSave('title', title)}
            placeholder="Task title"
          />

          {/* Editable description */}
          <textarea
            className="w-full text-xs text-slate-600 border border-slate-100 hover:border-slate-200 focus:border-blue-400 focus:outline-none rounded-lg p-2 bg-slate-50 resize-none transition-colors mb-3"
            rows={3}
            value={description}
            onChange={e => setDescription(e.target.value)}
            onBlur={() => autoSave('description', description)}
            placeholder="Task description"
          />

          {/* Priority + source */}
          <div className="flex items-center gap-2 flex-wrap mb-3">
            <span className="text-xs text-slate-500">Priority:</span>
            {['urgent', 'high', 'normal', 'low'].map(p => (
              <button
                key={p}
                onClick={() => { setPriority(p); autoSave('priority', p) }}
                className={`text-[11px] font-medium px-2 py-0.5 rounded transition-colors ${priority === p ? (PRIORITY_COLORS[p] || 'bg-slate-200 text-slate-700') : 'bg-slate-100 text-slate-400 hover:bg-slate-200'}`}
              >
                {p}
              </button>
            ))}
            {saving && <span className="text-[11px] text-slate-400 flex items-center gap-1"><Spinner /> Saving</span>}
          </div>

          {sourceIds.length > 0 && (
            <div className="flex items-center gap-1 flex-wrap mb-3">
              <span className="text-[11px] text-slate-400">Source:</span>
              {sourceIds.map(id => (
                <span key={id} className="text-[10px] bg-blue-50 text-blue-600 border border-blue-100 px-1.5 py-0.5 rounded font-mono">
                  {id}
                </span>
              ))}
            </div>
          )}

          {error && (
            <div className="text-red-600 text-xs bg-red-50 border border-red-200 rounded-lg px-3 py-2 mb-3">
              ⚠ {error}
            </div>
          )}

          {/* Approve/Delete actions */}
          {approveConfirm ? (
            <div className="flex items-center gap-2">
              <span className="text-xs text-slate-600">Create this task in ClickUp?</span>
              <button
                onClick={handleApprove}
                disabled={approving}
                className="text-xs bg-green-600 hover:bg-green-700 text-white px-3 py-1 rounded-lg font-medium transition-colors disabled:opacity-50 flex items-center gap-1"
              >
                {approving && <Spinner />} Confirm
              </button>
              <button
                onClick={() => setApproveConfirm(false)}
                className="text-xs text-slate-500 hover:text-slate-700 px-2 py-1"
              >
                Cancel
              </button>
            </div>
          ) : deleteConfirm ? (
            <div className="flex items-center gap-2">
              <span className="text-xs text-slate-600">Delete this draft?</span>
              <button
                onClick={handleDelete}
                disabled={deleting}
                className="text-xs bg-red-600 hover:bg-red-700 text-white px-3 py-1 rounded-lg font-medium transition-colors disabled:opacity-50 flex items-center gap-1"
              >
                {deleting && <Spinner />} Delete
              </button>
              <button
                onClick={() => setDeleteConfirm(false)}
                className="text-xs text-slate-500 hover:text-slate-700 px-2 py-1"
              >
                Cancel
              </button>
            </div>
          ) : (
            <div className="flex gap-2">
              <button
                onClick={() => setApproveConfirm(true)}
                className="text-xs bg-green-600 hover:bg-green-700 text-white px-3 py-1.5 rounded-lg font-medium transition-colors"
              >
                ✓ Approve
              </button>
              <button
                onClick={() => setDeleteConfirm(true)}
                className="text-xs text-red-500 hover:text-red-700 border border-red-200 hover:border-red-300 hover:bg-red-50 px-3 py-1.5 rounded-lg font-medium transition-colors"
              >
                ✕ Delete
              </button>
            </div>
          )}
        </>
      )}
    </div>
  )
}

export default function ClickUpBoard({ tenantId, focusCluster, onFocusConsumed, focusTaskId, onFocusTaskConsumed }) {
  const { success: toastSuccess, error: toastError } = useToast()
  const [drafts, setDrafts] = useState([])
  const [tasks, setTasks] = useState([])
  const [draftsLoading, setDraftsLoading] = useState(true)
  const [tasksLoading, setTasksLoading] = useState(true)
  const [error, setError] = useState(null)
  const [resolvingTaskIds, setResolvingTaskIds] = useState(new Set())
  const [focusBanner, setFocusBanner] = useState(null)

  // When arriving from OperationsHub "Draft Task" action, show context banner
  useEffect(() => {
    if (focusCluster) {
      setFocusBanner(`Creating draft task from cluster: "${focusCluster.title}"`)
      if (typeof onFocusConsumed === 'function') onFocusConsumed()
    }
  }, [focusCluster, onFocusConsumed])

  const [focusedTaskId, setFocusedTaskId] = useState(null)
  useEffect(() => {
    if (!focusTaskId) return
    setFocusedTaskId(focusTaskId)
    setTimeout(() => {
      const el = document.getElementById(`cu-task-${focusTaskId}`)
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }, 200)
    if (typeof onFocusTaskConsumed === 'function') onFocusTaskConsumed()
  }, [focusTaskId])

  const loadDrafts = useCallback(async () => {
    setDraftsLoading(true)
    try {
      const res = await api.get('/api/clickup/drafts', {
        params: tenantId ? { tenant_id: tenantId } : {}
      })
      setDrafts(res.data.drafts || [])
    } catch (e) {
      const msg = e.response?.data?.detail || 'Failed to load drafts.'
      setError(msg)
      toastError(msg)
    } finally {
      setDraftsLoading(false)
    }
  }, [tenantId])

  const loadTasks = useCallback(async () => {
    setTasksLoading(true)
    try {
      const res = await api.get('/api/clickup/open-tasks', {
        params: tenantId ? { tenant_id: tenantId } : {}
      })
      setTasks(res.data.tasks || [])
    } catch (e) {
      const msg = e.response?.data?.detail || 'Failed to load open tasks.'
      setError(msg)
      toastError(msg)
    } finally {
      setTasksLoading(false)
    }
  }, [tenantId])

  useEffect(() => {
    loadDrafts()
    loadTasks()
  }, [loadDrafts, loadTasks])

  const handleApproved = (draftId) => {
    setDrafts(prev => prev.filter(d => d.draft_id !== draftId))
  }

  const handleDeleted = (draftId) => {
    setDrafts(prev => prev.filter(d => d.draft_id !== draftId))
  }

  const handleTaskResolve = async (taskId) => {
    setResolvingTaskIds(prev => new Set(prev).add(taskId))
    // Optimistic removal
    setTasks(prev => prev.filter(t => (t.task_id || t.id) !== taskId))
    try {
      const params = tenantId ? `?tenant_id=${tenantId}` : ''
      await api.post(`/api/clickup/tasks/${taskId}/resolve${params}`)
    } catch {
      // If it fails, reload tasks to restore state
      loadTasks()
    } finally {
      setResolvingTaskIds(prev => {
        const next = new Set(prev)
        next.delete(taskId)
        return next
      })
    }
  }

  // Sort tasks: stale first, then by date_updated desc
  const sortedTasks = [...tasks].sort((a, b) => {
    if (a.is_stale && !b.is_stale) return -1
    if (!a.is_stale && b.is_stale) return 1
    return (parseFloat(b.date_updated) || 0) - (parseFloat(a.date_updated) || 0)
  })

  return (
    <div className="h-full overflow-y-auto bg-slate-50">
      <div className="p-5 max-w-3xl mx-auto space-y-8">
        {focusBanner && (
          <div className="bg-blue-50 border border-blue-200 text-blue-700 text-sm px-4 py-3 rounded-xl flex items-center justify-between">
            <span>💡 {focusBanner}</span>
            <button onClick={() => setFocusBanner(null)} className="text-blue-400 hover:text-blue-600 ml-3 text-xs">✕</button>
          </div>
        )}
        {error && (
          <div className="bg-red-50 border border-red-200 text-red-700 text-sm px-4 py-3 rounded-xl">
            ⚠ {error}
          </div>
        )}

        {/* Section 1: Drafts */}
        <div>
          <div className="flex items-center gap-3 mb-3">
            <h2 className="text-sm font-bold text-slate-800">Pending Approval</h2>
            {!draftsLoading && (
              <span className="text-xs bg-amber-100 text-amber-700 border border-amber-200 px-2 py-0.5 rounded-full font-medium">
                {drafts.length} drafts
              </span>
            )}
          </div>

          {draftsLoading ? (
            <div className="space-y-3">
              {[...Array(3)].map((_, i) => (
                <div key={i} className="bg-white border border-slate-200 rounded-xl p-4 animate-pulse">
                  <div className="h-3 bg-slate-100 rounded w-2/5 mb-2" />
                  <div className="h-16 bg-slate-100 rounded mb-2" />
                  <div className="flex gap-2">
                    <div className="h-6 bg-slate-100 rounded w-20" />
                    <div className="h-6 bg-slate-100 rounded w-16" />
                  </div>
                </div>
              ))}
            </div>
          ) : drafts.length === 0 ? (
            <div className="text-center py-10 bg-white border border-dashed border-slate-300 rounded-xl">
              <p className="text-slate-500 text-sm">No pending drafts</p>
            </div>
          ) : (
            <div className="space-y-3">
              {drafts.map(draft => (
                <DraftCard
                  key={draft.draft_id}
                  draft={draft}
                  tenantId={tenantId}
                  onApproved={handleApproved}
                  onDeleted={handleDeleted}
                />
              ))}
            </div>
          )}
        </div>

        {/* Section 2: Open Tasks */}
        <div>
          <div className="flex items-center gap-3 mb-1">
            <h2 className="text-sm font-bold text-slate-800">Open Tasks</h2>
            {!tasksLoading && (
              <span className="text-xs bg-slate-200 text-slate-600 px-2 py-0.5 rounded-full font-medium">
                {tasks.length}
              </span>
            )}
          </div>
          <p className="text-xs text-slate-400 mb-3">(read-only — edit in ClickUp)</p>

          {tasksLoading ? (
            <div className="space-y-2">
              {[...Array(5)].map((_, i) => (
                <div key={i} className="bg-white border border-slate-200 rounded-xl p-3.5 animate-pulse">
                  <div className="h-2.5 bg-slate-100 rounded w-3/5 mb-2" />
                  <div className="flex gap-2">
                    <div className="h-2 bg-slate-100 rounded w-16" />
                    <div className="h-2 bg-slate-100 rounded w-20" />
                  </div>
                </div>
              ))}
            </div>
          ) : sortedTasks.length === 0 ? (
            <div className="text-center py-10 bg-white border border-dashed border-slate-300 rounded-xl">
              <p className="text-slate-500 text-sm">No open tasks</p>
            </div>
          ) : (
            <div className="space-y-2">
              {sortedTasks.map(task => {
                const st = (task.status || '').toLowerCase()
                const statusStyle = STATUS_STYLE[st] || 'bg-slate-100 text-slate-600'
                const priorityStyle = PRIORITY_COLORS[(task.priority || '').toLowerCase()] || ''

                return (
                  <div
                    key={task.task_id || task.id}
                    id={`cu-task-${task.task_id || task.id}`}
                    className={`bg-white border border-slate-200 rounded-xl p-3.5 flex items-center justify-between gap-3 hover:border-slate-300 transition-colors ${task.is_stale ? 'border-l-4 border-l-red-400' : ''} ${focusedTaskId === (task.task_id || task.id) ? 'ring-2 ring-blue-400' : ''}`}
                  >
                    <div className="flex items-center gap-2.5 min-w-0 flex-1">
                      {/* Priority dot */}
                      <div className={`w-2 h-2 rounded-full shrink-0 ${(task.priority || '').toLowerCase() === 'urgent' ? 'bg-red-500' : (task.priority || '').toLowerCase() === 'high' ? 'bg-orange-400' : (task.priority || '').toLowerCase() === 'normal' ? 'bg-blue-400' : 'bg-slate-300'}`} />
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-slate-800 truncate">{task.name || task.title}</p>
                        <div className="flex items-center gap-2 mt-0.5 flex-wrap">
                          <span className={`text-[10px] px-1.5 py-0.5 rounded font-medium ${statusStyle}`}>
                            {st || 'unknown'}
                          </span>
                          {task.list?.name && (
                            <span className="text-[11px] text-slate-400">📁 {task.list.name}</span>
                          )}
                          {task.is_stale && (
                            <span className="text-[11px] text-red-500 font-medium">🔴 Stale</span>
                          )}
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {task.date_updated && (
                        <span className="text-[11px] text-slate-400 hidden sm:block">
                          {timeAgo(task.date_updated)}
                        </span>
                      )}
                      {(task.url || task.clickup_url) && (
                        <a
                          href={task.url || task.clickup_url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-blue-500 hover:text-blue-700 text-sm"
                          title="Open in ClickUp"
                        >
                          ↗
                        </a>
                      )}
                      <button
                        onClick={() => handleTaskResolve(task.task_id || task.id)}
                        disabled={resolvingTaskIds.has(task.task_id || task.id)}
                        className="text-xs text-slate-500 hover:text-green-600 border border-slate-200 hover:border-green-300 rounded px-2 py-1 transition-colors flex items-center gap-1 disabled:opacity-50"
                        title="Resolve task"
                      >
                        {resolvingTaskIds.has(task.task_id || task.id)
                          ? <div className="w-3 h-3 border-2 border-slate-200 border-t-green-500 rounded-full animate-spin" />
                          : '✓ Resolve'
                        }
                      </button>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
