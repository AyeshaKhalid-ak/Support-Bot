import { useState, useEffect, useCallback, useRef, useMemo } from 'react'
import api from '../api/client'
import { useToast } from '../context/ToastContext'
import ClusterThreads from './ClusterThreads'

// ── helpers ──────────────────────────────────────────────────────────────────

function timeAgo(ts) {
  if (!ts) return ''
  const seconds = Math.floor(Date.now() / 1000 - parseFloat(ts))
  if (seconds < 60) return `${seconds}s ago`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  return `${Math.floor(hours / 24)}d ago`
}

function isSlackId(s) {
  return s && /^U[A-Z0-9]{6,}$/.test(s)
}

function resolveDisplayName(message, userMap) {
  const candidates = [message.user, message.user_name].filter(Boolean)
  for (const id of candidates) if (userMap[id]) return userMap[id]
  const stored = message.user_name || ''
  if (stored && !isSlackId(stored)) return stored
  const id = candidates[0] || ''
  if (id) return id.length > 8 ? `${id.slice(0, 4)}…${id.slice(-3)}` : id
  return 'Unknown'
}

function decodeMentions(text, userMap) {
  if (!text) return text
  return text.replace(/<@([A-Z0-9]+)>/g, (_, uid) =>
    `@${userMap[uid] || (uid.length > 8 ? uid.slice(0, 4) + '…' + uid.slice(-3) : uid)}`
  )
}

function initials(name) {
  if (!name || isSlackId(name)) return '?'
  return name.split(/\s+/).map(w => w[0]).join('').toUpperCase().slice(0, 2)
}

// ── constants ─────────────────────────────────────────────────────────────────

const INTENT_OPTIONS = ['issue', 'update_request', 'process_blocker', 'question', 'noise']

const INTENT_STYLE = {
  // new intent names
  report_issue:    'bg-red-100 text-red-700',
  ask_question:    'bg-purple-100 text-purple-700',
  status_check:    'bg-blue-100 text-blue-700',
  request_change:  'bg-amber-100 text-amber-700',
  // legacy names (pre-migration)
  issue:           'bg-red-100 text-red-700',
  update_request:  'bg-blue-100 text-blue-700',
  process_blocker: 'bg-orange-100 text-orange-700',
  question:        'bg-purple-100 text-purple-700',
  noise:           'bg-gray-100 text-gray-500',
}

const INTENT_LABEL = {
  report_issue:    '🐛 Issue',
  ask_question:    '❓ Question',
  status_check:    '📋 Status',
  request_change:  '🔄 Request',
}

const SEVERITY_ORDER = ['process_blocker', 'report_issue', 'issue', 'request_change', 'update_request', 'ask_question', 'question', 'status_check', 'noise']

const SEVERITY_LABEL = {
  process_blocker: 'Critical',
  issue:           'High',
  update_request:  'Medium',
  question:        'Low',
  noise:           'Info',
}

const SEVERITY_STYLE = {
  process_blocker: 'bg-red-100 text-red-700 border border-red-200',
  issue:           'bg-orange-100 text-orange-700 border border-orange-200',
  update_request:  'bg-blue-100 text-blue-700 border border-blue-200',
  question:        'bg-purple-100 text-purple-700 border border-purple-200',
  noise:           'bg-gray-100 text-gray-500 border border-gray-200',
}

const SEVERITY_OPTIONS = ['urgent', 'high', 'normal', 'low']
const SEVERITY_ICON   = { urgent: '🔴', high: '🟠', normal: '🔵', low: '⚪' }
const SEVERITY_PILL_STYLE = {
  urgent: 'bg-red-100 text-red-700 border border-red-200',
  high:   'bg-orange-100 text-orange-700 border border-orange-200',
  normal: 'bg-blue-100 text-blue-700 border border-blue-200',
  low:    'bg-gray-100 text-gray-500 border border-gray-200',
}
const INTENT_TO_SEVERITY = {
  process_blocker: 'urgent',
  report_issue:    'high',
  issue:           'high',
  request_change:  'normal',
  update_request:  'normal',
  ask_question:    'low',
  question:        'low',
  status_check:    'low',
  noise:           'low',
}

const TAB_FILTERS = {
  all:      null,
  issues:   ['issue', 'process_blocker', 'report_issue'],
  updates:  ['update_request', 'question', 'ask_question', 'status_check', 'request_change'],
  noise:    ['noise'],
  archived: null,
}

const TABS = [
  { id: 'all',      label: 'All Messages' },
  { id: 'threads',  label: '🧵 Threads' },
  { id: 'issues',   label: 'Issues' },
  { id: 'updates',  label: 'Updates' },
  { id: 'noise',    label: 'Noise' },
  { id: 'archived', label: '📦 Archived' },
]

// ── small components ──────────────────────────────────────────────────────────

function Spinner() {
  return <div className="w-3.5 h-3.5 border-2 border-slate-200 border-t-blue-500 rounded-full animate-spin inline-block" />
}

function useOutsideClose(ref, onClose) {
  useEffect(() => {
    function h(e) { if (ref.current && !ref.current.contains(e.target)) onClose() }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [onClose])
}

function TagDropdown({ currentTag, onSelect, onClose }) {
  const ref = useRef(null)
  useOutsideClose(ref, onClose)
  return (
    <div ref={ref} className="absolute z-50 bg-white border border-slate-200 rounded-lg shadow-xl py-1 min-w-[160px] top-6 right-0">
      {INTENT_OPTIONS.map(opt => (
        <button key={opt} onClick={() => { onSelect(opt); onClose() }}
          className={`w-full text-left px-3 py-1.5 text-xs hover:bg-slate-50 ${currentTag === opt ? 'font-bold' : ''}`}>
          <span className={`inline-block px-1.5 py-0.5 rounded text-[10px] font-medium ${INTENT_STYLE[opt]}`}>{opt}</span>
        </button>
      ))}
    </div>
  )
}

function SeverityDropdown({ currentSeverity, onSelect, onClose }) {
  const ref = useRef(null)
  useOutsideClose(ref, onClose)
  return (
    <div ref={ref} className="absolute z-50 bg-white border border-slate-200 rounded-lg shadow-xl py-1 min-w-[130px] top-7 left-0">
      {SEVERITY_OPTIONS.map(opt => (
        <button key={opt} onClick={() => { onSelect(opt); onClose() }}
          className={`w-full text-left px-3 py-1.5 text-xs hover:bg-slate-50 ${currentSeverity === opt ? 'font-bold' : ''}`}>
          {SEVERITY_ICON[opt]} {opt.charAt(0).toUpperCase() + opt.slice(1)}
        </button>
      ))}
    </div>
  )
}

function DraftReplyPanel({ message, tenantId, onClose, onSent }) {
  const [loading, setLoading] = useState(true)
  const [draft, setDraft] = useState('')
  const [sourceGuide, setSourceGuide] = useState('')
  const [clusterId, setClusterId] = useState(null)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    async function fetchDraft() {
      setLoading(true); setError(null)
      try {
        const params = tenantId ? `?tenant_id=${tenantId}` : ''
        const res = await api.post(`/api/slack/draft-reply${params}`, { cluster_id: message.cluster_id })
        setDraft(res.data.draft || '')
        setSourceGuide(res.data.source_guide || '')
        setClusterId(res.data.cluster_id || message.cluster_id)
      } catch (e) {
        setError(e.response?.data?.detail || e.message || 'Failed to generate draft.')
      } finally { setLoading(false) }
    }
    fetchDraft()
  }, [message.cluster_id])

  const handleSend = async () => {
    setSending(true); setError(null)
    try {
      const p = tenantId ? `?tenant_id=${tenantId}` : ''
      await api.post(`/api/slack/reply${p}`, {
        channel_id: message.channel_id, thread_ts: message.ts,
        text: draft, cluster_id: clusterId,
      })
      onSent()
    } catch (e) {
      setError(e.response?.data?.detail || e.message || 'Failed to send.')
      setSending(false)
    }
  }

  return (
    <div className="mx-4 mb-4 bg-blue-50 border border-blue-200 rounded-xl p-4">
      {loading ? (
        <div className="flex items-center gap-2 text-sm text-slate-500"><Spinner /> Generating draft...</div>
      ) : error ? (
        <div className="text-red-600 text-xs bg-red-50 border border-red-200 rounded-lg px-3 py-2">⚠ {error}</div>
      ) : (
        <>
          <h5 className="text-xs font-bold text-slate-600 uppercase tracking-wider mb-2">Draft Reply</h5>
          <textarea
            className="w-full text-sm text-slate-800 border border-blue-200 rounded-lg p-3 bg-white resize-none focus:outline-none focus:ring-2 focus:ring-blue-400"
            rows={4} value={draft} onChange={e => setDraft(e.target.value)}
          />
          <p className="text-[11px] text-slate-500 mt-1.5 mb-3">📄 Source: {sourceGuide || 'No guide found'}</p>
          <div className="flex gap-2">
            <button onClick={handleSend} disabled={sending || !draft.trim()}
              className="text-xs bg-blue-600 hover:bg-blue-700 text-white px-4 py-1.5 rounded-lg font-medium disabled:opacity-50 flex items-center gap-1.5">
              {sending && <Spinner />} Send Reply
            </button>
            <button onClick={onClose}
              className="text-xs text-slate-600 border border-slate-300 hover:bg-slate-100 px-4 py-1.5 rounded-lg font-medium">
              Cancel
            </button>
          </div>
        </>
      )}
    </div>
  )
}

// ── ThreadMessage: single message row inside a cluster ────────────────────────

function ThreadMessage({ message, userMap, showChannel, onTagUpdate }) {
  const [showTagMenu, setShowTagMenu] = useState(false)
  const [tagging, setTagging] = useState(false)
  const { error: toastError } = useToast()

  const handleTagSelect = async (tag) => {
    setTagging(true)
    try {
      await api.patch(`/api/slack/messages/${message.message_id}/tag`, { tag })
      onTagUpdate(message.message_id, tag)
    } catch (e) {
      toastError(e.response?.data?.detail || 'Failed to update tag')
    } finally { setTagging(false) }
  }

  const tag = message.intent_tag || 'question'
  const displayName = resolveDisplayName(message, userMap)

  return (
    <div className="px-4 py-3">
      <div className="flex items-center gap-2 mb-1.5 flex-wrap">
        <div className="w-6 h-6 rounded-full bg-blue-100 text-blue-700 text-[10px] font-bold flex items-center justify-center shrink-0">
          {initials(displayName)}
        </div>
        <span className="text-xs font-semibold text-slate-700">{displayName}</span>
        <span className="text-[11px] text-slate-400">{timeAgo(message.ts)}</span>
        {showChannel && message.channel_name && (
          <span className="text-[10px] text-slate-500 bg-slate-100 border border-slate-200 px-1.5 py-0.5 rounded">
            #{message.channel_name}
          </span>
        )}
        {/* Tag chip — dropdown anchored to right so it doesn't overflow left */}
        <div className="relative ml-auto">
          <button onClick={() => setShowTagMenu(v => !v)} disabled={tagging}
            className={`text-[10px] font-medium px-1.5 py-0.5 rounded flex items-center gap-1 ${INTENT_STYLE[tag] || 'bg-gray-100 text-gray-600'}`}>
            {tagging ? <Spinner /> : tag}
          </button>
          {showTagMenu && (
            <TagDropdown currentTag={tag} onSelect={handleTagSelect} onClose={() => setShowTagMenu(false)} />
          )}
        </div>
      </div>
      <p className="text-sm text-slate-700 leading-relaxed pl-8">
        {decodeMentions(message.text, userMap)}
      </p>
    </div>
  )
}

// ── ClusterCard: one card per cluster ────────────────────────────────────────

function ClusterCard({ messages, tenantId, showChannel, userMap, onTagUpdate, onClusterResolved, archived, focused }) {
  // Derive initial severity: prefer stored c.severity, fall back to dominant intent mapping
  const dominantIntent = SEVERITY_ORDER.find(s => messages.some(m => m.intent_tag === s)) || 'noise'
  const initialSeverity = messages[0]?.cluster_severity || INTENT_TO_SEVERITY[dominantIntent] || 'normal'
  const clusterTitle = messages[0]?.cluster_title || null

  const [severity, setSeverity] = useState(initialSeverity)
  const [showSeverityMenu, setShowSeverityMenu] = useState(false)
  const [savingSeverity, setSavingSeverity] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [showDraft, setShowDraft] = useState(false)
  const [resolving, setResolving] = useState(false)
  const [replied, setReplied] = useState(false)
  const { success: toastSuccess, error: toastError } = useToast()

  const cluster_id = messages[0]?.cluster_id
  const count = messages.length
  const hiddenCount = Math.max(0, count - 2)
  const visibleMessages = expanded ? messages : messages.slice(-2)
  const lastMessage = messages[messages.length - 1]

  const handleSeveritySelect = async (s) => {
    setSeverity(s)
    setSavingSeverity(true)
    try {
      const params = tenantId ? `?tenant_id=${tenantId}` : ''
      await api.patch(`/api/slack/clusters/${cluster_id}/severity${params}`, { severity: s })
    } catch (e) {
      toastError('Failed to save severity')
    } finally { setSavingSeverity(false) }
  }

  const handleResolve = async () => {
    setResolving(true)
    try {
      const params = tenantId ? `?tenant_id=${tenantId}` : ''
      await api.post(`/api/slack/clusters/${cluster_id}/resolve${params}`)
      onClusterResolved(cluster_id)
      toastSuccess('Cluster resolved')
    } catch (e) {
      toastError(e.response?.data?.detail || 'Failed to resolve')
      setResolving(false)
    }
  }

  return (
    // NOTE: no overflow-hidden here — it would clip the absolute-positioned dropdowns
    <div className={`border rounded-xl transition-all ${focused ? 'ring-2 ring-blue-400' : ''} ${archived ? 'bg-slate-50 border-slate-200 opacity-80' : 'bg-white border-slate-200'}`}>

      {/* Header — rounded-t-xl so background is clipped by border-radius without overflow-hidden */}
      <div className={`px-4 py-2.5 flex items-center justify-between gap-3 flex-wrap rounded-t-xl border-b ${archived ? 'bg-slate-100 border-slate-200' : 'bg-slate-50 border-slate-100'}`}>
        <div className="flex items-center gap-2 flex-wrap">
          {/* Occurrence count */}
          <span className="text-[11px] font-medium text-slate-600 bg-white border border-slate-200 px-2 py-0.5 rounded-full shrink-0">
            {count} {count === 1 ? 'occurrence' : 'occurrences'}
          </span>

          {/* Editable severity dropdown */}
          {!archived && (
            <div className="relative">
              <button onClick={() => setShowSeverityMenu(v => !v)}
                className={`text-[11px] font-medium px-2 py-0.5 rounded-full flex items-center gap-1 cursor-pointer ${SEVERITY_PILL_STYLE[severity]}`}>
                {savingSeverity ? <Spinner /> : SEVERITY_ICON[severity]}
                {severity.charAt(0).toUpperCase() + severity.slice(1)} ▾
              </button>
              {showSeverityMenu && (
                <SeverityDropdown currentSeverity={severity} onSelect={handleSeveritySelect} onClose={() => setShowSeverityMenu(false)} />
              )}
            </div>
          )}

          {/* Cluster title */}
          {clusterTitle && (
            <span className="text-[11px] font-semibold text-slate-700 truncate max-w-[260px]" title={clusterTitle}>
              {clusterTitle}
            </span>
          )}
          {(() => {
            const clusterIntent = messages[0]?.cluster_intent
            const uniqueIntents = [...new Set(messages.map(m => m.intent_tag).filter(Boolean))]
            const hasMixed = uniqueIntents.length > 1
            return (
              <>
                {clusterIntent && INTENT_LABEL[clusterIntent] && (
                  <span className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${INTENT_STYLE[clusterIntent] || 'bg-gray-100 text-gray-600'}`}>
                    {INTENT_LABEL[clusterIntent]}
                  </span>
                )}
                {hasMixed && (
                  <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-red-50 text-red-600 border border-red-200" title="Mixed intent types — run fix_cluster_intents.py migration">
                    ⚠️ Mixed
                  </span>
                )}
              </>
            )
          })()}
        </div>

        {/* Right side actions */}
        <div className="flex items-center gap-2 shrink-0">
          {archived ? (
            <span className="text-[11px] text-slate-400 font-medium">Archived</span>
          ) : (
            <>
              {replied && (
                <span className="text-[11px] font-bold text-green-600 bg-green-50 border border-green-200 px-2 py-0.5 rounded-full">
                  Replied ✓
                </span>
              )}
              <button onClick={handleResolve} disabled={resolving}
                className="text-xs text-slate-500 hover:text-green-600 border border-slate-200 hover:border-green-300 bg-white rounded px-2.5 py-1 transition-colors flex items-center gap-1 disabled:opacity-50">
                {resolving ? <div className="w-3 h-3 border-2 border-slate-200 border-t-green-500 rounded-full animate-spin" /> : '✓'}
                {!resolving && <span>Resolve</span>}
              </button>
            </>
          )}
        </div>
      </div>

      {/* Thread messages */}
      <div className="divide-y divide-slate-50">
        {!expanded && hiddenCount > 0 && (
          <button onClick={() => setExpanded(true)}
            className="w-full px-4 py-2 text-xs text-blue-500 hover:text-blue-700 hover:bg-slate-50 transition-colors text-left flex items-center gap-1">
            ↑ Show {hiddenCount} earlier {hiddenCount === 1 ? 'message' : 'messages'}
          </button>
        )}
        {visibleMessages.map((msg, i) => (
          <ThreadMessage key={msg.message_id} message={msg} userMap={userMap}
            showChannel={showChannel && i === 0} onTagUpdate={onTagUpdate} />
        ))}
        {expanded && count > 2 && (
          <button onClick={() => setExpanded(false)}
            className="w-full px-4 py-2 text-xs text-slate-400 hover:text-slate-600 hover:bg-slate-50 transition-colors text-left">
            ↑ Collapse thread
          </button>
        )}
      </div>

      {/* Footer */}
      {!archived && (
        <div className="px-4 py-2.5 border-t border-slate-100 bg-slate-50 flex items-center gap-2 rounded-b-xl">
          <button onClick={() => setShowDraft(v => !v)}
            className="text-xs text-blue-600 hover:text-blue-800 border border-blue-200 hover:bg-blue-50 px-3 py-1 rounded-lg transition-colors">
            {showDraft ? 'Cancel Draft' : '✉ Draft Reply'}
          </button>
        </div>
      )}

      {showDraft && (
        <DraftReplyPanel message={lastMessage} tenantId={tenantId}
          onClose={() => setShowDraft(false)}
          onSent={() => { setShowDraft(false); setReplied(true) }} />
      )}
    </div>
  )
}

function TabBadge({ count }) {
  if (!count) return null
  return <span className="ml-1.5 text-[10px] font-semibold bg-slate-200 text-slate-600 px-1.5 py-0.5 rounded-full">{count}</span>
}

// ── Left sidebar filter panel ─────────────────────────────────────────────────

function FilterSidebar({ messages, channelFilter, setChannelFilter, severityFilter, setSeverityFilter }) {
  // Unique channels from current messages
  const channels = useMemo(() => {
    const seen = new Set()
    messages.forEach(m => { if (m.channel_name) seen.add(m.channel_name) })
    return [...seen].sort()
  }, [messages])

  const toggleSeverity = (key) => {
    setSeverityFilter(prev => {
      const next = new Set(prev)
      next.has(key) ? next.delete(key) : next.add(key)
      return next
    })
  }

  const hasFilters = severityFilter.size > 0 || channelFilter

  return (
    <aside className="w-48 shrink-0 bg-white border-r border-slate-200 overflow-y-auto flex flex-col">
      <div className="px-3 py-3 border-b border-slate-100 flex items-center justify-between">
        <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider">Filters</span>
        {hasFilters && (
          <button onClick={() => { setSeverityFilter(new Set()); setChannelFilter(null) }}
            className="text-[10px] text-blue-500 hover:text-blue-700">Clear all</button>
        )}
      </div>

      <div className="p-3 flex flex-col gap-4">
        {/* Severity filter */}
        <div>
          <p className="text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Severity</p>
          <div className="flex flex-col gap-1">
            {SEVERITY_OPTIONS.map(key => (
              <label key={key} className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={severityFilter.has(key)}
                  onChange={() => toggleSeverity(key)}
                  className="w-3 h-3 rounded accent-blue-500" />
                <span className="text-[11px] text-slate-600">
                  {SEVERITY_ICON[key]} {key.charAt(0).toUpperCase() + key.slice(1)}
                </span>
              </label>
            ))}
          </div>
        </div>

        {/* Channels */}
        {channels.length > 0 && (
          <div>
            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Channel</p>
            <div className="flex flex-col gap-1">
              <button onClick={() => setChannelFilter(null)}
                className={`text-left text-xs px-2 py-1 rounded transition-colors ${!channelFilter ? 'bg-blue-50 text-blue-600 font-medium' : 'text-slate-500 hover:bg-slate-50'}`}>
                All channels
              </button>
              {channels.map(ch => (
                <button key={ch} onClick={() => setChannelFilter(channelFilter === ch ? null : ch)}
                  className={`text-left text-xs px-2 py-1 rounded truncate transition-colors ${channelFilter === ch ? 'bg-blue-50 text-blue-600 font-medium' : 'text-slate-500 hover:bg-slate-50'}`}>
                  #{ch}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </aside>
  )
}

// ── Main component ────────────────────────────────────────────────────────────

export default function SlackFeed({ tenantId, focusCluster, onFocusConsumed, focusMessageId, onFocusMessageConsumed }) {
  const { success: toastSuccess, error: toastError, info: toastInfo } = useToast()
  const [messages, setMessages] = useState([])
  const [archivedMessages, setArchivedMessages] = useState([])
  const [archivedLoading, setArchivedLoading] = useState(false)
  const [archivedLoaded, setArchivedLoaded] = useState(false)
  const [userMap, setUserMap] = useState({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [syncing, setSyncing] = useState(false)
  const [syncMsg, setSyncMsg] = useState(null)
  const [activeTab, setActiveTab] = useState('all')
  const [focusedClusterId, setFocusedClusterId] = useState(null)

  // Sidebar filters
  const [severityFilter, setSeverityFilter] = useState(new Set())
  const [channelFilter, setChannelFilter] = useState(null)

  useEffect(() => {
    if (focusCluster) {
      setFocusedClusterId(focusCluster.cluster_id)
      if (typeof onFocusConsumed === 'function') onFocusConsumed()
    }
  }, [focusCluster, onFocusConsumed])

  useEffect(() => {
    if (!focusMessageId || !messages.length) return
    const msg = messages.find(m => m.message_id === focusMessageId)
    if (msg?.cluster_id) {
      setActiveTab('all')
      setFocusedClusterId(msg.cluster_id)
      setTimeout(() => {
        const el = document.getElementById(`slack-cluster-${msg.cluster_id}`)
        if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
      }, 200)
    }
    if (typeof onFocusMessageConsumed === 'function') onFocusMessageConsumed()
  }, [focusMessageId])

  const loadUserMap = useCallback(async () => {
    try {
      const res = await api.get('/api/slack/user-map', { params: tenantId ? { tenant_id: tenantId } : {} })
      setUserMap(res.data.users || {})
    } catch (e) {
      console.warn('Could not load Slack user map:', e.message)
    }
  }, [tenantId])

  const load = useCallback(async () => {
    setLoading(true); setError(null)
    try {
      const res = await api.get('/api/slack/triage', {
        params: { ...(tenantId && { tenant_id: tenantId }), cluster_state: 'active' }
      })
      setMessages(res.data.messages || [])
    } catch (e) {
      const msg = e.response?.data?.detail || e.message || 'Failed to load triage messages.'
      setError(msg); toastError(msg)
    } finally { setLoading(false) }
  }, [tenantId])

  const loadArchived = useCallback(async () => {
    setArchivedLoading(true)
    try {
      const res = await api.get('/api/slack/triage', {
        params: { ...(tenantId && { tenant_id: tenantId }), cluster_state: 'archived' }
      })
      setArchivedMessages(res.data.messages || [])
      setArchivedLoaded(true)
    } catch (e) {
      toastError(e.response?.data?.detail || 'Failed to load archived messages.')
    } finally { setArchivedLoading(false) }
  }, [tenantId])

  useEffect(() => { loadUserMap(); load() }, [load, loadUserMap])

  useEffect(() => {
    if (activeTab === 'archived' && !archivedLoaded) loadArchived()
  }, [activeTab, archivedLoaded, loadArchived])

  const handleTagUpdate = (messageId, newTag) => {
    setMessages(prev => prev.map(m => m.message_id === messageId ? { ...m, intent_tag: newTag } : m))
    setArchivedMessages(prev => prev.map(m => m.message_id === messageId ? { ...m, intent_tag: newTag } : m))
  }

  const handleClusterResolved = (clusterId) => {
    setMessages(prev => prev.filter(m => m.cluster_id !== clusterId))
  }

  const triggerSync = async () => {
    setSyncing(true); setSyncMsg(null)
    try {
      const params = tenantId ? `?tenant_id=${tenantId}` : ''
      const res = await api.post(`/api/admin/trigger-sync${params}`)
      const msg = res.data.message || 'Sync started'
      setSyncMsg(msg); toastInfo(msg)
      setTimeout(() => { load(); setSyncMsg(null) }, 15000)
    } catch (e) {
      const msg = e.response?.data?.detail || 'Sync failed'
      setSyncMsg(msg); toastError(msg)
    } finally { setSyncing(false) }
  }

  // Build a supplementary user map from message data (handles missing users:read scope)
  const messageUserMap = useMemo(() => {
    const map = {}
    ;[...messages, ...archivedMessages].forEach(m => {
      if (m.user && m.user_name && m.user_name !== m.user && !isSlackId(m.user_name)) {
        map[m.user] = m.user_name
      }
    })
    return map
  }, [messages, archivedMessages])

  // Merged user map: API map takes precedence
  const mergedUserMap = useMemo(() => ({ ...messageUserMap, ...userMap }), [userMap, messageUserMap])

  const isArchived = activeTab === 'archived'
  const baseMessages = isArchived ? archivedMessages : messages

  // Tab filter
  const tabFiltered = TAB_FILTERS[activeTab]
    ? baseMessages.filter(m => TAB_FILTERS[activeTab].includes(m.intent_tag))
    : baseMessages

  // Group by cluster
  const allClusters = useMemo(() => {
    const groups = {}
    tabFiltered.forEach(m => {
      const cid = m.cluster_id || m.message_id
      if (!groups[cid]) groups[cid] = []
      groups[cid].push(m)
    })
    Object.values(groups).forEach(msgs => msgs.sort((a, b) => parseFloat(a.ts || 0) - parseFloat(b.ts || 0)))
    return Object.values(groups).sort((a, b) =>
      parseFloat(b[b.length - 1]?.ts || 0) - parseFloat(a[a.length - 1]?.ts || 0)
    )
  }, [tabFiltered])

  // Apply sidebar filters
  const clusters = useMemo(() => {
    return allClusters.filter(clusterMsgs => {
      if (channelFilter && !clusterMsgs.some(m => m.channel_name === channelFilter)) return false
      if (severityFilter.size > 0) {
        const topIntent = SEVERITY_ORDER.find(s => clusterMsgs.some(m => m.intent_tag === s)) || 'noise'
        const clusterSeverity = clusterMsgs[0]?.cluster_severity || INTENT_TO_SEVERITY[topIntent] || 'normal'
        if (!severityFilter.has(clusterSeverity)) return false
      }
      return true
    })
  }, [allClusters, severityFilter, channelFilter])

  // Badge counts (cluster counts per tab)
  const countClusters = (filterFn) => {
    const seen = new Set()
    messages.forEach(m => { if (!filterFn || filterFn(m.intent_tag)) seen.add(m.cluster_id || m.message_id) })
    return seen.size
  }
  const counts = {
    all:      countClusters(null),
    issues:   countClusters(t => TAB_FILTERS.issues.includes(t)),
    updates:  countClusters(t => TAB_FILTERS.updates.includes(t)),
    noise:    countClusters(t => TAB_FILTERS.noise.includes(t)),
    archived: (() => { const s = new Set(); archivedMessages.forEach(m => s.add(m.cluster_id || m.message_id)); return s.size })(),
  }

  return (
    <div className="h-full flex flex-col bg-slate-50">
      {/* Sticky header */}
      <div className="sticky top-0 bg-white border-b border-slate-200 z-10 flex-shrink-0">
        <div className="px-5 py-2.5">
          <h2 className="text-sm font-bold text-slate-800">Slack Triage</h2>
        </div>
        <div className="flex items-center border-t border-slate-100 px-5 overflow-x-auto">
          {TABS.map(tab => (
            <button key={tab.id} onClick={() => setActiveTab(tab.id)}
              className={`flex items-center text-xs font-medium py-2.5 px-3 border-b-2 transition-colors mr-1 whitespace-nowrap ${
                activeTab === tab.id ? 'border-blue-500 text-blue-600' : 'border-transparent text-slate-500 hover:text-slate-700'
              }`}>
              {tab.label}<TabBadge count={counts[tab.id]} />
            </button>
          ))}
          <div className="ml-auto pl-3 flex items-center">
            {activeTab === 'archived' ? (
              <button onClick={loadArchived} disabled={archivedLoading}
                className="flex items-center gap-1.5 text-xs text-slate-500 hover:text-blue-600 disabled:opacity-50">
                {archivedLoading ? <Spinner /> : '↻'} {archivedLoading ? 'Loading…' : 'Refresh'}
              </button>
            ) : (
              <button onClick={triggerSync} disabled={syncing}
                className="flex items-center gap-1.5 text-xs text-slate-500 hover:text-blue-600 disabled:opacity-50">
                {syncing ? <Spinner /> : '↻'} {syncing ? 'Syncing…' : 'Sync Now'}
              </button>
            )}
          </div>
        </div>
      </div>

      {syncMsg && (
        <div className="bg-blue-50 border-b border-blue-100 text-blue-700 text-xs px-5 py-2 flex-shrink-0">
          ℹ {syncMsg}
        </div>
      )}

      {/* Body: threads view OR sidebar + message list */}
      {activeTab === 'threads' ? (
        <ClusterThreads tenantId={tenantId} userMap={mergedUserMap} />
      ) : (
      <div className="flex flex-1 overflow-hidden">
        {/* Left filter sidebar */}
        <FilterSidebar
          messages={isArchived ? archivedMessages : messages}
          severityFilter={severityFilter} setSeverityFilter={setSeverityFilter}
          channelFilter={channelFilter} setChannelFilter={setChannelFilter}
        />

        {/* Message list */}
        <main className="flex-1 overflow-y-auto">
          <div className="p-5 max-w-2xl mx-auto w-full">
            {error && (
              <div className="bg-red-50 border border-red-200 text-red-700 text-sm px-4 py-3 rounded-xl mb-4">⚠ {error}</div>
            )}

            {(isArchived ? archivedLoading : loading) ? (
              <div className="space-y-3">
                {[...Array(4)].map((_, i) => (
                  <div key={i} className="bg-white border border-slate-200 rounded-xl p-4 animate-pulse">
                    <div className="flex gap-2 mb-3">
                      <div className="h-5 bg-slate-100 rounded-full w-16" />
                      <div className="h-5 bg-slate-100 rounded-full w-24" />
                    </div>
                    <div className="flex gap-2 mb-2">
                      <div className="w-6 h-6 rounded-full bg-slate-100" />
                      <div className="h-3 bg-slate-100 rounded w-20 mt-1" />
                    </div>
                    <div className="h-2.5 bg-slate-100 rounded w-full mb-1.5 ml-8" />
                    <div className="h-2.5 bg-slate-100 rounded w-4/5 ml-8" />
                  </div>
                ))}
              </div>
            ) : clusters.length === 0 ? (
              <div className="text-center py-20 bg-white border border-dashed border-slate-300 rounded-xl">
                <p className="text-2xl mb-2">
                  {activeTab === 'noise' ? '🔇' : activeTab === 'archived' ? '📦' : '✅'}
                </p>
                <p className="text-slate-700 font-medium mb-1">
                  {activeTab === 'archived' ? 'No archived messages yet'
                    : severityFilter.size > 0 || channelFilter ? 'No clusters match the current filters'
                    : activeTab === 'issues' ? 'No open issues'
                    : activeTab === 'updates' ? 'No update requests'
                    : activeTab === 'noise' ? 'No noise messages'
                    : 'No messages in queue'}
                </p>
                <p className="text-slate-400 text-xs mb-4">
                  {activeTab === 'archived'
                    ? 'Clusters are auto-archived 1 hour after being resolved'
                    : 'Messages appear here after the sync engine classifies them'}
                </p>
                {activeTab !== 'archived' && (
                  <button onClick={triggerSync} disabled={syncing}
                    className="text-xs text-blue-600 hover:text-blue-700 border border-blue-200 hover:border-blue-400 rounded-lg px-4 py-2 disabled:opacity-50">
                    {syncing ? 'Syncing…' : '↻ Run Sync Now'}
                  </button>
                )}
              </div>
            ) : (
              <div className="space-y-3">
                {clusters.map(clusterMessages => {
                  const cid = clusterMessages[0]?.cluster_id
                  return (
                    <div key={cid || clusterMessages[0]?.message_id} id={`slack-cluster-${cid}`}>
                      <ClusterCard
                        messages={clusterMessages}
                        tenantId={tenantId}
                        showChannel
                        userMap={mergedUserMap}
                        onTagUpdate={handleTagUpdate}
                        onClusterResolved={handleClusterResolved}
                        archived={isArchived}
                        focused={!!(focusedClusterId && cid === focusedClusterId)}
                      />
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        </main>
      </div>
      )}
    </div>
  )
}
