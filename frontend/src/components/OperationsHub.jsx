import { useState, useEffect, useRef, useCallback } from 'react'
import api from '../api/client'
import { useAuth } from '../context/AuthContext'
import { useWebSocket } from '../hooks/useWebSocket'

function timeAgo(ts) {
  if (!ts) return ''
  const seconds = Math.floor(Date.now() / 1000 - parseFloat(ts))
  if (seconds < 60) return `${seconds}s ago`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  const days = Math.floor(hours / 24)
  return `${days}d ago`
}

const PRIORITY_STYLE = {
  P0: 'bg-red-100 text-red-700 border border-red-200',
  P1: 'bg-orange-100 text-orange-700 border border-orange-200',
  P2: 'bg-yellow-100 text-yellow-700 border border-yellow-200',
}

const INTENT_STYLE = {
  // current intent names
  report_issue:    'bg-red-100 text-red-700',
  ask_question:    'bg-purple-100 text-purple-700',
  status_check:    'bg-blue-100 text-blue-700',
  request_change:  'bg-amber-100 text-amber-700',
  // legacy names (pre-migration clusters)
  issue:           'bg-red-100 text-red-700',
  update_request:  'bg-amber-100 text-amber-700',
  process_blocker: 'bg-orange-100 text-orange-700',
  question:        'bg-purple-100 text-purple-700',
  noise:           'bg-gray-100 text-gray-500',
}

const INTENT_LABEL = {
  report_issue:   '🐛 Issue',
  ask_question:   '❓ Question',
  status_check:   '📋 Status',
  request_change: '🔄 Request',
}

// ── Confirmation modal ────────────────────────────────────────────────────────
function ConfirmModal({ title, message, confirmLabel = 'Confirm', confirmClass = 'bg-blue-600 hover:bg-blue-700', onConfirm, onCancel }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-sm mx-4 overflow-hidden">
        <div className="px-6 pt-6 pb-4">
          <h3 className="text-base font-bold text-slate-800 mb-1">{title}</h3>
          <p className="text-sm text-slate-500 leading-relaxed">{message}</p>
        </div>
        <div className="px-6 pb-5 flex gap-3 justify-end">
          <button
            onClick={onCancel}
            className="text-sm text-slate-600 hover:text-slate-800 border border-slate-200 hover:border-slate-300 px-4 py-2 rounded-lg font-medium transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={onConfirm}
            className={`text-sm text-white px-4 py-2 rounded-lg font-medium transition-colors ${confirmClass}`}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}

// ── Resolve modal with resolution-note capture (V2 P4) ───────────────────────
function ResolveModal({ cluster, onConfirm, onCancel }) {
  const [note, setNote] = useState('')
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-md mx-4 overflow-hidden">
        <div className="px-6 pt-6 pb-4">
          <h3 className="text-base font-bold text-slate-800 mb-1">Resolve cluster?</h3>
          <p className="text-sm text-slate-500 leading-relaxed mb-3">
            "{cluster?.title}" — a short note on <span className="font-medium">how it was resolved</span> feeds
            the knowledge base and future bot answers.
          </p>
          <textarea
            value={note}
            onChange={e => setNote(e.target.value)}
            rows={3}
            autoFocus
            placeholder="How was this resolved? (optional but recommended)"
            className="w-full text-sm text-slate-700 border border-slate-200 rounded-lg p-2.5 resize-none focus:outline-none focus:border-blue-400"
          />
        </div>
        <div className="px-6 pb-5 flex gap-3 justify-end">
          <button onClick={onCancel}
            className="text-sm text-slate-600 hover:text-slate-800 border border-slate-200 hover:border-slate-300 px-4 py-2 rounded-lg font-medium transition-colors">
            Cancel
          </button>
          <button onClick={() => onConfirm(note.trim() || null)}
            className="text-sm text-white px-4 py-2 rounded-lg font-medium transition-colors bg-green-600 hover:bg-green-700">
            ✓ Resolve
          </button>
        </div>
      </div>
    </div>
  )
}

function Spinner() {
  return (
    <div className="inline-block w-4 h-4 border-2 border-slate-300 border-t-blue-500 rounded-full animate-spin" />
  )
}

function GapSuggestionBanner({ clusterId, suggestionCount }) {
  const [generating, setGenerating] = useState(false)
  const [done, setDone] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)

  const generate = async () => {
    setGenerating(true)
    setError(null)
    try {
      const res = await api.post(`/api/operations/clusters/${clusterId}/gap-suggest`)
      setResult(res.data.suggestion)
      setDone(true)
    } catch (e) {
      setError(e.response?.data?.detail || 'Failed to generate suggestion')
    } finally {
      setGenerating(false)
    }
  }

  return (
    <div className="mt-4 bg-amber-50 border border-amber-200 rounded-xl p-3 flex items-start gap-3">
      <span className="text-amber-500 text-base shrink-0 mt-0.5">⚠️</span>
      <div className="flex-1 min-w-0">
        <p className="text-xs font-semibold text-amber-800">Documentation Gap Detected</p>
        {done && result ? (
          <p className="text-xs text-amber-700 mt-0.5">
            Guide suggestion created for <span className="font-medium">{result.guide_name}</span> — check the <span className="font-medium">User Guides</span> tab to review and add it.
          </p>
        ) : suggestionCount > 0 ? (
          <p className="text-xs text-amber-700 mt-0.5">
            {suggestionCount} guide suggestion{suggestionCount > 1 ? 's' : ''} pending — open the <span className="font-medium">User Guides</span> tab to review.
          </p>
        ) : (
          <p className="text-xs text-amber-700 mt-0.5">
            No guide covers this topic. Generate a suggestion to add to your documentation.
          </p>
        )}
        {error && <p className="text-[10px] text-red-600 mt-1">{error}</p>}
      </div>
      {!done && suggestionCount === 0 && (
        <button
          onClick={generate}
          disabled={generating}
          className="text-xs bg-amber-600 hover:bg-amber-700 disabled:opacity-50 text-white px-3 py-1.5 rounded-lg font-medium transition-colors whitespace-nowrap shrink-0 flex items-center gap-1"
        >
          {generating
            ? <><div className="w-3 h-3 border border-white/30 border-t-white rounded-full animate-spin" /> Generating…</>
            : '📝 Generate Suggestion'}
        </button>
      )}
    </div>
  )
}

function DraftReplyPanel({ clusterId, existingDraft, replySent }) {
  const [draft, setDraft] = useState(existingDraft || '')
  const [generating, setGenerating] = useState(false)
  const [sending, setSending] = useState(false)
  const [sent, setSent] = useState(!!replySent)
  const [error, setError] = useState(null)
  const [confirmOpen, setConfirmOpen] = useState(false)

  const generate = async () => {
    setGenerating(true)
    setError(null)
    try {
      const res = await api.post(`/api/operations/clusters/${clusterId}/draft-reply`)
      setDraft(res.data.draft_reply || '')
    } catch (e) {
      setError(e.response?.data?.detail || 'Failed to generate reply')
    } finally {
      setGenerating(false)
    }
  }

  const send = async () => {
    setConfirmOpen(false)
    setSending(true)
    setError(null)
    try {
      await api.post(`/api/operations/clusters/${clusterId}/send-reply`)
      setSent(true)
    } catch (e) {
      setError(e.response?.data?.detail || 'Failed to send reply')
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="bg-white border border-slate-200 rounded-xl p-3">
      <h5 className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-2">Draft Reply</h5>
      <textarea
        value={draft}
        onChange={e => setDraft(e.target.value)}
        rows={4}
        placeholder="No draft yet — click Generate"
        className="w-full text-xs text-slate-700 border border-slate-200 rounded-lg p-2 resize-none focus:outline-none focus:border-blue-400"
      />
      {error && <p className="text-[10px] text-red-500 mt-1">{error}</p>}
      <div className="flex gap-2 mt-2">
        <button
          onClick={generate}
          disabled={generating}
          className="text-xs bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-white px-3 py-1.5 rounded-lg font-medium transition-colors flex items-center gap-1"
        >
          {generating ? <><div className="w-3 h-3 border border-white/30 border-t-white rounded-full animate-spin" /> Generating…</> : '⚡ Generate'}
        </button>
        <button
          onClick={() => setConfirmOpen(true)}
          disabled={sending || !draft || sent}
          className="text-xs bg-green-600 hover:bg-green-700 disabled:opacity-50 text-white px-3 py-1.5 rounded-lg font-medium transition-colors"
        >
          {sent ? '✓ Sent' : sending ? 'Sending…' : '→ Send to Slack'}
        </button>
      </div>
      {confirmOpen && (
        <ConfirmModal
          title="Send reply to Slack?"
          message="This will post the AI-generated reply as a thread reply in the original Slack channel. This action cannot be undone."
          confirmLabel="Send Reply"
          confirmClass="bg-green-600 hover:bg-green-700"
          onConfirm={send}
          onCancel={() => setConfirmOpen(false)}
        />
      )}
    </div>
  )
}

function DraftTaskPanel({ clusterId, existingDraft, existingClickUpId }) {
  const [draft, setDraft] = useState(() => {
    if (!existingDraft) return null
    try { return typeof existingDraft === 'string' ? JSON.parse(existingDraft) : existingDraft } catch { return null }
  })
  const [taskName, setTaskName] = useState(draft?.name || '')
  const [taskDesc, setTaskDesc] = useState(draft?.description || '')
  const [drafting, setDrafting] = useState(false)
  const [creating, setCreating] = useState(false)
  const [clickupId, setClickupId] = useState(existingClickUpId || null)
  const [clickupUrl, setClickupUrl] = useState(null)
  const [error, setError] = useState(null)
  const [confirmOpen, setConfirmOpen] = useState(false)

  const generate = async () => {
    setDrafting(true)
    setError(null)
    try {
      const res = await api.post(`/api/operations/clusters/${clusterId}/draft-task`)
      const t = res.data.draft_task || {}
      setDraft(t)
      setTaskName(t.name || '')
      setTaskDesc(t.description || '')
    } catch (e) {
      setError(e.response?.data?.detail || 'Failed to draft task')
    } finally {
      setDrafting(false)
    }
  }

  const create = async () => {
    setConfirmOpen(false)
    setCreating(true)
    setError(null)
    try {
      const res = await api.post(`/api/operations/clusters/${clusterId}/approve-task`)
      setClickupId(res.data.clickup_task_id)
      setClickupUrl(res.data.url)
    } catch (e) {
      setError(e.response?.data?.detail || 'Failed to create ClickUp task')
    } finally {
      setCreating(false)
    }
  }

  return (
    <div className="bg-white border border-slate-200 rounded-xl p-3">
      <h5 className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-2">Draft Task</h5>
      {draft ? (
        <>
          <input
            value={taskName}
            onChange={e => setTaskName(e.target.value)}
            placeholder="Task name"
            className="w-full text-xs text-slate-700 border border-slate-200 rounded-lg p-2 mb-1.5 focus:outline-none focus:border-blue-400"
          />
          <textarea
            value={taskDesc}
            onChange={e => setTaskDesc(e.target.value)}
            rows={3}
            placeholder="Task description"
            className="w-full text-xs text-slate-700 border border-slate-200 rounded-lg p-2 resize-none focus:outline-none focus:border-blue-400"
          />
        </>
      ) : (
        <p className="text-xs text-slate-400 italic mb-2">No task drafted yet</p>
      )}
      {error && <p className="text-[10px] text-red-500 mt-1">{error}</p>}
      {clickupId && (
        <p className="text-[10px] text-green-600 mt-1 flex items-center gap-1">
          ✓ Created in ClickUp
          {clickupUrl && <a href={clickupUrl} target="_blank" rel="noreferrer" className="underline">↗ View</a>}
        </p>
      )}
      <div className="flex gap-2 mt-2">
        <button
          onClick={generate}
          disabled={drafting}
          className="text-xs bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-white px-3 py-1.5 rounded-lg font-medium transition-colors flex items-center gap-1"
        >
          {drafting ? <><div className="w-3 h-3 border border-white/30 border-t-white rounded-full animate-spin" /> Drafting…</> : '⚡ Draft Task'}
        </button>
        <button
          onClick={() => setConfirmOpen(true)}
          disabled={creating || !draft || !!clickupId}
          className="text-xs bg-purple-600 hover:bg-purple-700 disabled:opacity-50 text-white px-3 py-1.5 rounded-lg font-medium transition-colors"
        >
          {clickupId ? '✓ Created' : creating ? 'Creating…' : '→ Create in ClickUp'}
        </button>
      </div>
      {confirmOpen && (
        <ConfirmModal
          title="Create task in ClickUp?"
          message={`This will create a new task "${taskName || 'Untitled'}" in the HubSpot Support ASAAR list. This action cannot be undone.`}
          confirmLabel="Create Task"
          confirmClass="bg-purple-600 hover:bg-purple-700"
          onConfirm={create}
          onCancel={() => setConfirmOpen(false)}
        />
      )}
    </div>
  )
}

function ClusterCard({ cluster, tenantId, onExpand, isExpanded, onResolve, onAction, onItemResolved, onNavigate }) {
  const presenceTimer = useRef(null)
  const isGap = cluster.gap_severity > 0.7
  const [resolvingMsgIds, setResolvingMsgIds] = useState(new Set())
  const [resolvingTaskIds, setResolvingTaskIds] = useState(new Set())

  const handleMsgResolve = async (msgId) => {
    setResolvingMsgIds(prev => new Set(prev).add(msgId))
    try {
      const params = tenantId ? `?tenant_id=${tenantId}` : ''
      await api.post(`/api/slack/messages/${msgId}/resolve${params}`)
      onItemResolved(cluster.cluster_id, 'message', msgId)
    } catch {
      // keep item in list on failure
    } finally {
      setResolvingMsgIds(prev => { const n = new Set(prev); n.delete(msgId); return n })
    }
  }

  const handleTaskResolve = async (taskId) => {
    setResolvingTaskIds(prev => new Set(prev).add(taskId))
    try {
      const params = tenantId ? `?tenant_id=${tenantId}` : ''
      await api.post(`/api/clickup/tasks/${taskId}/resolve${params}`)
      onItemResolved(cluster.cluster_id, 'task', taskId)
    } catch {
      // keep item in list on failure
    } finally {
      setResolvingTaskIds(prev => { const n = new Set(prev); n.delete(taskId); return n })
    }
  }

  useEffect(() => {
    if (isExpanded) {
      const presenceBody = { cluster_id: cluster.cluster_id, ...(tenantId && { tenant_id: tenantId }) }
      const ping = () => api.post('/api/operations/presence', presenceBody).catch(() => {})
      ping()
      presenceTimer.current = setInterval(ping, 30000)
    }
    return () => clearInterval(presenceTimer.current)
  }, [isExpanded, cluster.cluster_id])

  const priorityStyle = PRIORITY_STYLE[cluster.priority] || PRIORITY_STYLE.P2
  const msgCount = cluster.messages?.length || 0
  const taskCount = cluster.tasks?.length || 0
  const suggCount = cluster.suggestions?.length || 0

  return (
    <div
      className={`bg-white border border-slate-200 rounded-xl overflow-hidden shadow-sm transition-all hover:border-slate-300 ${isGap ? 'border-l-4 border-l-red-500' : ''}`}
    >
      {/* Card header row */}
      <div
        className="flex items-start md:items-center justify-between gap-3 p-4 cursor-pointer hover:bg-slate-50 transition-colors"
        onClick={onExpand}
      >
        {/* Left */}
        <div className="flex items-start md:items-center gap-3 flex-1 min-w-0">
          <span className={`text-[10px] font-bold px-2 py-1 rounded shrink-0 ${priorityStyle}`}>
            {cluster.priority || 'P2'}
          </span>
          <div className="min-w-0">
            <h4 className="text-sm font-semibold text-slate-900 leading-snug truncate">{cluster.title}</h4>
            <p className="text-xs text-slate-500 mt-0.5 line-clamp-2">{cluster.summary}</p>
            <div className="flex gap-2 mt-1.5 flex-wrap items-center">
              {cluster.intent && (
                <span className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${INTENT_STYLE[cluster.intent] || 'bg-gray-100 text-gray-600'}`}>
                  {INTENT_LABEL[cluster.intent] || cluster.intent}
                </span>
              )}
              {(() => {
                const uniqueIntents = [...new Set((cluster.messages || []).map(m => m.intent_tag).filter(Boolean))]
                const hasMixed = uniqueIntents.length > 1
                return hasMixed ? (
                  <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-red-50 text-red-600 border border-red-200" title="Mixed intent types — run fix_cluster_intents.py migration">
                    ⚠️ Mixed intents
                  </span>
                ) : null
              })()}
              {msgCount > 0 && (
                <span className="text-[11px] text-slate-500">💬 {msgCount} Slack</span>
              )}
              {taskCount > 0 && (
                <span className="text-[11px] text-slate-500">· ✅ {taskCount} ClickUp</span>
              )}
              {suggCount > 0 && (
                <span className="text-[11px] text-slate-500">· 📄 {suggCount} Suggestions</span>
              )}
            </div>
          </div>
        </div>

        {/* Right */}
        <div className="flex items-center gap-2 shrink-0">
          {cluster.documented && (
            <span title="Covered by a guide" className="text-[10px] bg-green-50 text-green-700 border border-green-200 px-1.5 py-0.5 rounded font-medium hidden sm:block">📖 Documented</span>
          )}
          {cluster.reply_sent && (
            <span title="Bot reply sent" className="text-[10px] bg-blue-50 text-blue-700 border border-blue-200 px-1.5 py-0.5 rounded font-medium hidden sm:block">✓ Replied</span>
          )}
          {isGap && (
            <span title="Documentation gap detected" className="text-amber-500 text-sm">⚠️</span>
          )}
          {cluster.active_users && cluster.active_users.length > 0 && (
            <span className="text-[11px] text-slate-400 hidden sm:block">
              👤 {cluster.active_users[0]} is viewing
            </span>
          )}
          <button
            onClick={e => { e.stopPropagation(); onResolve(cluster) }}
            className="text-xs text-slate-500 border border-slate-200 hover:border-slate-300 hover:bg-slate-100 px-2 py-0.5 rounded transition-colors"
          >
            ✓ Resolve
          </button>
          <span className="text-slate-400 text-xs w-4 text-center">{isExpanded ? '▲' : '▼'}</span>
        </div>
      </div>

      {/* Expanded detail panel */}
      {isExpanded && (
        <div className="border-t border-slate-100 bg-slate-50/50 p-5">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-5">

            {/* Slack messages */}
            <div>
              <h5 className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-2">
                Slack Messages ({msgCount})
              </h5>
              {msgCount === 0 ? (
                <p className="text-xs text-slate-400 italic">No messages.</p>
              ) : (
                <div className="space-y-2">
                  {cluster.messages.slice().sort((a,b) => (a.intent_tag||'').localeCompare(b.intent_tag||'')).map(m => (
                    <div key={m.message_id} className="bg-white border border-slate-200 rounded-lg p-2.5 text-xs">
                      <div className="flex items-start justify-between gap-1">
                        <div className="min-w-0 flex-1">
                          <span className="font-semibold text-slate-800">{(m.user_name && m.user_name !== m.user) ? m.user_name : 'Unknown User'}</span>
                          <p className="text-slate-600 mt-0.5 line-clamp-2">{m.text}</p>
                          {m.intent_tag && (
                            <span className={`inline-block mt-1 text-[10px] font-medium px-1.5 py-0.5 rounded ${INTENT_STYLE[m.intent_tag] || 'bg-gray-100 text-gray-600'}`}>
                              {m.intent_tag}
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1 shrink-0">
                          {onNavigate && (
                            <button
                              onClick={() => onNavigate('slack', { messageId: m.message_id })}
                              className="text-[10px] text-blue-500 hover:text-blue-700 border border-blue-100 hover:border-blue-300 rounded px-1.5 py-0.5 transition-colors whitespace-nowrap"
                              title="View in Slack dashboard"
                            >
                              → Slack
                            </button>
                          )}
                          <button
                            onClick={() => handleMsgResolve(m.message_id)}
                            disabled={resolvingMsgIds.has(m.message_id)}
                            className="text-[10px] text-slate-400 hover:text-green-600 border border-slate-200 hover:border-green-300 rounded px-1.5 py-0.5 transition-colors flex items-center disabled:opacity-50"
                            title="Resolve message"
                          >
                            {resolvingMsgIds.has(m.message_id)
                              ? <div className="w-2.5 h-2.5 border border-slate-300 border-t-green-500 rounded-full animate-spin" />
                              : '✓'
                            }
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* ClickUp tasks */}
            <div>
              <h5 className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-2">
                ClickUp Tasks ({taskCount})
              </h5>
              {taskCount === 0 ? (
                <p className="text-xs text-slate-400 italic">No linked tasks.</p>
              ) : (
                <div className="space-y-2">
                  {cluster.tasks.map(t => (
                    <div key={t.task_id} className="bg-white border border-slate-200 rounded-lg p-2.5 flex items-start justify-between gap-2 text-xs">
                      <div className="min-w-0 flex-1">
                        <span className="text-[9px] font-bold bg-purple-100 text-purple-700 px-1.5 py-0.5 rounded mr-1">
                          {t.task_id}
                        </span>
                        <span className="font-medium text-slate-800 break-words">{t.title}</span>
                      </div>
                      <div className="flex items-center gap-1 shrink-0">
                        <span className="text-[10px] bg-slate-100 text-slate-600 px-1.5 py-0.5 rounded">{t.status}</span>
                        {t.clickup_url && (
                          <a href={t.clickup_url} target="_blank" rel="noreferrer" className="text-blue-500 hover:text-blue-700 text-[11px]">↗</a>
                        )}
                        {onNavigate && (
                          <button
                            onClick={() => onNavigate('clickup', { taskId: t.task_id })}
                            className="text-[10px] text-purple-500 hover:text-purple-700 border border-purple-100 hover:border-purple-300 rounded px-1.5 py-0.5 transition-colors whitespace-nowrap"
                            title="View in ClickUp dashboard"
                          >
                            → ClickUp
                          </button>
                        )}
                        <button
                          onClick={() => handleTaskResolve(t.task_id)}
                          disabled={resolvingTaskIds.has(t.task_id)}
                          className="text-[10px] text-slate-400 hover:text-green-600 border border-slate-200 hover:border-green-300 rounded px-1.5 py-0.5 transition-colors flex items-center disabled:opacity-50"
                          title="Resolve task"
                        >
                          {resolvingTaskIds.has(t.task_id)
                            ? <div className="w-2.5 h-2.5 border border-slate-300 border-t-green-500 rounded-full animate-spin" />
                            : '✓'
                          }
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Suggestions */}
            <div>
              <h5 className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-2">
                Suggestions ({suggCount})
              </h5>
              {suggCount === 0 ? (
                <p className="text-xs text-slate-400 italic">No suggestions.</p>
              ) : (
                <div className="space-y-2">
                  {cluster.suggestions.map(s => (
                    <div key={s.suggestion_id} className="bg-white border border-slate-200 rounded-lg p-2.5 text-xs">
                      <div className="flex gap-1.5 mb-1 flex-wrap items-center justify-between">
                        <div className="flex gap-1.5 flex-wrap">
                          <span className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${s.source_type === 'slack' ? 'bg-blue-100 text-blue-700' : 'bg-green-100 text-green-700'}`}>
                            {s.source_type}
                          </span>
                          {s.guide_name && (
                            <span className="text-[10px] bg-slate-100 text-slate-600 px-1.5 py-0.5 rounded">
                              📄 {s.guide_name}
                            </span>
                          )}
                        </div>
                        {onNavigate && s.guide_name && (
                          <button
                            onClick={() => onNavigate('guides', { guideFile: s.guide_name })}
                            className="text-[10px] text-amber-600 hover:text-amber-800 border border-amber-100 hover:border-amber-300 rounded px-1.5 py-0.5 transition-colors whitespace-nowrap"
                            title="View in Guides dashboard"
                          >
                            → Guides
                          </button>
                        )}
                      </div>
                      <p className="text-slate-600 line-clamp-3">{s.summary}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Gap warning banner */}
          {isGap && (
            <GapSuggestionBanner
              clusterId={cluster.cluster_id}
              suggestionCount={suggCount}
            />
          )}

          {/* Draft Reply + Draft Task inline panels */}
          <div className="mt-4 pt-4 border-t border-slate-200 grid grid-cols-1 md:grid-cols-2 gap-4">
            <DraftReplyPanel clusterId={cluster.cluster_id} existingDraft={cluster.draft_reply} replySent={cluster.reply_sent} />
            <DraftTaskPanel clusterId={cluster.cluster_id} existingDraft={cluster.draft_task_json} existingClickUpId={cluster.clickup_task_id} />
          </div>

          <div className="flex justify-end mt-3">
            <button
              onClick={() => onResolve(cluster)}
              className="text-xs text-slate-600 border border-slate-300 hover:bg-slate-100 px-3 py-1.5 rounded-lg font-medium transition-colors"
            >
              ✓ Resolve Cluster
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

export default function OperationsHub({ tenantId, onAction, onNavigate }) {
  const { user } = useAuth()
  const tenantName = (user?.tenant_ids?.length > 0 ? tenantId : null) || 'Operations Hub'
  const token = user?.token || localStorage.getItem('asaar_token') || ''
  const [clusters, setClusters] = useState([])
  const [faq, setFaq] = useState([])
  const [loading, setLoading] = useState(true)
  const [faqLoading, setFaqLoading] = useState(true)
  const [error, setError] = useState(null)
  const [expandedId, setExpandedId] = useState(null)
  const [resolving, setResolving] = useState(null)
  const [resolveTarget, setResolveTarget] = useState(null)

  const loadHub = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    setError(null)
    try {
      const res = await api.get('/api/operations/hub', {
        params: tenantId ? { tenant_id: tenantId } : {}
      })
      setClusters(res.data.clusters || [])
    } catch (e) {
      setError(e.response?.data?.detail || e.message || 'Failed to load Operations Hub.')
    } finally {
      if (!silent) setLoading(false)
    }
  }, [tenantId])

  const loadFaq = useCallback(async () => {
    setFaqLoading(true)
    try {
      const res = await api.get('/api/operations/faq', {
        params: tenantId ? { tenant_id: tenantId } : {}
      })
      setFaq(res.data.faq || [])
    } catch {
      // FAQ failure is non-fatal
    } finally {
      setFaqLoading(false)
    }
  }, [tenantId])

  // WebSocket: re-fetch clusters whenever server says they've changed
  useWebSocket(tenantId, token, (msg) => {
    if (msg.type === 'clusters_updated') loadHub(true)
  })

  useEffect(() => {
    loadHub()
    loadFaq()
  }, [loadHub, loadFaq])

  const handleResolve = (cluster) => setResolveTarget(cluster)

  const confirmResolve = async (note) => {
    const cluster = resolveTarget
    setResolveTarget(null)
    if (!cluster) return
    setResolving(cluster.cluster_id)
    // Optimistic removal
    setClusters(prev => prev.filter(c => c.cluster_id !== cluster.cluster_id))
    try {
      const params = tenantId ? `?tenant_id=${tenantId}` : ''
      await api.post(`/api/operations/clusters/${cluster.cluster_id}/resolve${params}`,
        { reason: null, resolution_note: note })
    } catch {
      // If it fails, put it back
      setClusters(prev => [cluster, ...prev])
    } finally {
      setResolving(null)
    }
  }

  const handleAction = (cluster, actionType) => {
    if (typeof onAction === 'function') onAction(cluster, actionType)
  }

  const handleItemResolved = (clusterId, type, itemId) => {
    setClusters(prev => prev.map(c => {
      if (c.cluster_id !== clusterId) return c
      if (type === 'message') {
        return { ...c, messages: (c.messages || []).filter(m => m.message_id !== itemId) }
      }
      if (type === 'task') {
        return { ...c, tasks: (c.tasks || []).filter(t => t.task_id !== itemId) }
      }
      return c
    }))
  }

  const totalActive = clusters.length
  const p0Count = clusters.filter(c => c.priority === 'P0').length
  const gapCount = clusters.filter(c => c.gap_severity > 0.7).length

  return (
    <div className="h-full overflow-y-auto bg-slate-50 text-slate-900 flex flex-col">
      {resolveTarget && (
        <ResolveModal
          cluster={resolveTarget}
          onConfirm={confirmResolve}
          onCancel={() => setResolveTarget(null)}
        />
      )}
      {/* Dark header */}
      <div className="bg-slate-900 text-white px-6 py-5 border-b border-slate-800 flex-shrink-0">
        <h2 className="text-xl font-bold">{tenantName} — Operations Hub</h2>
        <p className="text-sm text-slate-400 mt-0.5">
          AI-clustered intelligence across Slack, ClickUp, and Guides
        </p>
        <div className="flex gap-3 mt-4 flex-wrap">
          <div className="bg-white/10 px-3 py-1.5 rounded text-sm">
            <span className="font-bold">{totalActive}</span>
            <span className="text-slate-400 ml-1">Active</span>
          </div>
          <div className="bg-white/10 px-3 py-1.5 rounded text-sm">
            <span className="font-bold text-red-400">{p0Count}</span>
            <span className="text-slate-400 ml-1">P0</span>
          </div>
          <div className="bg-white/10 px-3 py-1.5 rounded text-sm">
            <span className="font-bold text-amber-400">{gapCount}</span>
            <span className="text-slate-400 ml-1">Gaps</span>
          </div>
        </div>
      </div>

      {/* Body: two columns */}
      <div className="flex flex-1 overflow-hidden">
        {/* Main cluster list — ~70% */}
        <div className="flex-1 overflow-y-auto p-5 min-w-0">
          {error && (
            <div className="bg-red-50 border border-red-200 text-red-700 text-sm px-4 py-3 rounded-xl mb-4">
              ⚠ {error}
            </div>
          )}

          {loading ? (
            <div className="space-y-3">
              {[...Array(4)].map((_, i) => (
                <div key={i} className="bg-white border border-slate-200 rounded-xl p-4 animate-pulse">
                  <div className="h-3 bg-slate-100 rounded w-1/4 mb-2" />
                  <div className="h-2.5 bg-slate-100 rounded w-3/4 mb-1.5" />
                  <div className="h-2 bg-slate-100 rounded w-1/2" />
                </div>
              ))}
            </div>
          ) : clusters.length === 0 ? (
            <div className="text-center py-20 bg-white border border-dashed border-slate-300 rounded-xl">
              <p className="text-2xl mb-2">🎉</p>
              <p className="text-slate-600 font-medium">All clear — no active clusters</p>
            </div>
          ) : (
            <div className="space-y-3">
              {clusters.map(cluster => (
                <ClusterCard
                  key={cluster.cluster_id}
                  cluster={cluster}
                  tenantId={tenantId}
                  isExpanded={expandedId === cluster.cluster_id}
                  onExpand={() => setExpandedId(
                    expandedId === cluster.cluster_id ? null : cluster.cluster_id
                  )}
                  onResolve={handleResolve}
                  onAction={handleAction}
                  onItemResolved={handleItemResolved}
                  onNavigate={onNavigate}
                />
              ))}
            </div>
          )}
        </div>

        {/* FAQ rail — ~30% */}
        <div className="w-72 xl:w-80 border-l border-slate-200 bg-white overflow-y-auto flex-shrink-0 p-4">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-3">
            Frequently Asked
          </h3>
          {faqLoading ? (
            <div className="space-y-2">
              {[...Array(5)].map((_, i) => (
                <div key={i} className="h-12 bg-slate-100 rounded-lg animate-pulse" />
              ))}
            </div>
          ) : faq.length === 0 ? (
            <p className="text-sm text-slate-400 italic">No recent queries yet</p>
          ) : (
            <div className="space-y-2">
              {faq.map((item, i) => (
                <div key={i} className="bg-slate-50 border border-slate-200 rounded-lg p-3">
                  <div className="flex items-start justify-between gap-2 mb-1.5">
                    <p className="text-xs font-medium text-slate-800 leading-snug">{item.query}</p>
                    {item.count != null && (
                      <span className="text-[10px] font-bold bg-blue-100 text-blue-700 px-1.5 py-0.5 rounded-full shrink-0">
                        {item.count}
                      </span>
                    )}
                  </div>
                  {item.source_guide && (
                    <span className="text-[10px] bg-slate-200 text-slate-600 px-1.5 py-0.5 rounded">
                      📄 {item.source_guide}
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
