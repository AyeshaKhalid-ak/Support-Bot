import { useState, useEffect, useCallback } from 'react'
import api from '../api/client'

// ── V2 Phase 4: collapsible cluster → thread → message view ──────────────────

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

const INTENT_LABEL = {
  report_issue: '🐛 Issue', ask_question: '❓ Question',
  status_check: '📋 Status', request_change: '🔄 Request',
}
const INTENT_STYLE = {
  report_issue: 'bg-red-100 text-red-700', ask_question: 'bg-purple-100 text-purple-700',
  status_check: 'bg-blue-100 text-blue-700', request_change: 'bg-amber-100 text-amber-700',
}

function displayName(m, userMap) {
  const id = m.user_id || ''
  return userMap?.[id] || m.user_name || (id ? `${id.slice(0, 4)}…${id.slice(-3)}` : 'Unknown')
}

function Message({ m, userMap, isRoot }) {
  return (
    <div className={`flex gap-2 ${isRoot ? '' : 'ml-7'} py-1.5`}>
      <div className={`${isRoot ? 'w-6 h-6 text-[10px]' : 'w-5 h-5 text-[9px]'} rounded-full bg-slate-200 text-slate-600 flex items-center justify-center font-bold shrink-0 mt-0.5`}>
        {displayName(m, userMap).slice(0, 2).toUpperCase()}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-2">
          <span className={`${isRoot ? 'text-xs' : 'text-[11px]'} font-semibold text-slate-800`}>
            {displayName(m, userMap)}
          </span>
          <span className="text-[10px] text-slate-400">{timeAgo(m.slack_ts)}</span>
          {m.intent && (
            <span className={`text-[9px] font-medium px-1 py-0.5 rounded ${INTENT_STYLE[m.intent] || 'bg-gray-100 text-gray-500'}`}>
              {m.intent}
            </span>
          )}
        </div>
        <p className={`${isRoot ? 'text-xs' : 'text-[11px]'} text-slate-600 whitespace-pre-wrap break-words`}>
          {m.text}
        </p>
      </div>
    </div>
  )
}

function Thread({ thread, userMap }) {
  const [open, setOpen] = useState(false)
  const [root, ...replies] = thread.messages
  if (!root) return null
  return (
    <div className="border border-slate-100 rounded-lg px-3 py-1.5 bg-white">
      <Message m={root} userMap={userMap} isRoot />
      {replies.length > 0 && (
        <>
          <button
            onClick={() => setOpen(o => !o)}
            className="ml-7 mb-1 text-[11px] text-blue-600 hover:text-blue-800 font-medium"
          >
            {open ? '▾ Hide' : '▸ Show'} {replies.length} repl{replies.length === 1 ? 'y' : 'ies'}
          </button>
          {open && (
            <div className="border-l-2 border-slate-100 ml-2.5 pb-1">
              {replies.map(r => <Message key={r.message_id} m={r} userMap={userMap} />)}
            </div>
          )}
        </>
      )}
    </div>
  )
}

function ClusterGroup({ cluster, userMap, defaultOpen }) {
  const [open, setOpen] = useState(defaultOpen)
  const threadCount = cluster.threads.length
  const msgCount = cluster.threads.reduce((n, t) => n + t.messages.length, 0)
  return (
    <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-sm">
      {/* Cluster header */}
      <div
        className="flex items-center justify-between gap-3 px-4 py-3 cursor-pointer hover:bg-slate-50"
        onClick={() => setOpen(o => !o)}
      >
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-slate-400 text-xs w-3">{open ? '▾' : '▸'}</span>
          <div className="min-w-0">
            <h4 className="text-sm font-semibold text-slate-900 truncate">{cluster.title}</h4>
            <div className="flex gap-2 mt-0.5 flex-wrap items-center text-[10px] text-slate-500">
              {cluster.intent && (
                <span className={`font-medium px-1.5 py-0.5 rounded ${INTENT_STYLE[cluster.intent] || 'bg-gray-100 text-gray-600'}`}>
                  {INTENT_LABEL[cluster.intent] || cluster.intent}
                </span>
              )}
              <span>🧵 {threadCount} thread{threadCount === 1 ? '' : 's'}</span>
              <span>· 💬 {msgCount}</span>
              {cluster.documented && (
                <span className="bg-green-50 text-green-700 border border-green-200 px-1.5 py-0.5 rounded font-medium">📖 Documented</span>
              )}
              {cluster.reply_sent && (
                <span className="bg-blue-50 text-blue-700 border border-blue-200 px-1.5 py-0.5 rounded font-medium">✓ Replied</span>
              )}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {cluster.task && (
            <a
              href={cluster.task.url || '#'} target="_blank" rel="noreferrer"
              onClick={e => e.stopPropagation()}
              className="text-[10px] bg-purple-50 text-purple-700 border border-purple-200 hover:border-purple-400 px-2 py-1 rounded-lg font-medium whitespace-nowrap"
              title={cluster.task.name || ''}
            >
              ✅ {cluster.task.status || 'task'} ↗
            </a>
          )}
        </div>
      </div>

      {/* Threads */}
      {open && (
        <div className="border-t border-slate-100 bg-slate-50/60 p-3 space-y-2">
          {cluster.threads.length === 0 ? (
            <p className="text-xs text-slate-400 italic">No messages linked yet.</p>
          ) : (
            cluster.threads.map(t => <Thread key={t.thread_ts} thread={t} userMap={userMap} />)
          )}
        </div>
      )}
    </div>
  )
}

export default function ClusterThreads({ tenantId, userMap }) {
  const [clusters, setClusters] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [stateFilter, setStateFilter] = useState('active')

  const load = useCallback(async () => {
    setLoading(true); setError(null)
    try {
      const res = await api.get('/api/slack/threads', {
        params: { cluster_state: stateFilter, ...(tenantId && { tenant_id: tenantId }) }
      })
      setClusters(res.data.clusters || [])
    } catch (e) {
      setError(e.response?.data?.detail || e.message || 'Failed to load threads.')
    } finally { setLoading(false) }
  }, [tenantId, stateFilter])

  useEffect(() => { load() }, [load])

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="p-5 max-w-3xl mx-auto w-full">
        <div className="flex items-center justify-between mb-4">
          <p className="text-xs text-slate-500">
            Threads about the same issue are grouped under one cluster. Click to expand.
          </p>
          <div className="flex items-center gap-2">
            {['active', 'resolved'].map(s => (
              <button key={s} onClick={() => setStateFilter(s)}
                className={`text-xs px-3 py-1 rounded-full border font-medium ${
                  stateFilter === s
                    ? 'bg-blue-600 text-white border-blue-600'
                    : 'bg-white text-slate-500 border-slate-200 hover:border-slate-300'
                }`}>
                {s === 'active' ? 'Active' : 'Resolved'}
              </button>
            ))}
            <button onClick={load} className="text-xs text-slate-500 hover:text-blue-600 px-2">↻</button>
          </div>
        </div>

        {error && (
          <div className="bg-red-50 border border-red-200 text-red-700 text-sm px-4 py-3 rounded-xl mb-4">⚠ {error}</div>
        )}

        {loading ? (
          <div className="space-y-3">
            {[...Array(5)].map((_, i) => (
              <div key={i} className="bg-white border border-slate-200 rounded-xl p-4 animate-pulse">
                <div className="h-3 bg-slate-100 rounded w-1/3 mb-2" />
                <div className="h-2.5 bg-slate-100 rounded w-1/5" />
              </div>
            ))}
          </div>
        ) : clusters.length === 0 ? (
          <div className="text-center py-20 bg-white border border-dashed border-slate-300 rounded-xl">
            <p className="text-2xl mb-2">🧵</p>
            <p className="text-slate-600 font-medium">No {stateFilter} clusters</p>
          </div>
        ) : (
          <div className="space-y-3">
            {clusters.map((c, i) => (
              <ClusterGroup key={c.cluster_id} cluster={c} userMap={userMap} defaultOpen={i < 2} />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
