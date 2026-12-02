import { useState, useEffect, useCallback } from 'react'
import api from '../api/client'

// ── Connector Sentinel tab (V2 Phase 5) ───────────────────────────────────────
// Rules: "when X happens in tool A, expect Y in tool B within N hours".
// Failing checks surface first; new rules run in observe mode for a week.

const TOOL_ICON = {
  hubspot: '🟠', aloware: '📞', docusign: '✍️', humblefax: '📠', internal: '🔧',
}
const STATUS_STYLE = {
  pass:  'bg-green-50 text-green-700 border-green-200',
  fail:  'bg-red-50 text-red-700 border-red-200',
  error: 'bg-amber-50 text-amber-700 border-amber-200',
  skipped: 'bg-gray-50 text-gray-600 border-gray-200',
}

function timeAgo(iso) {
  if (!iso) return 'never'
  const s = Math.floor((Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 60) return `${s}s ago`
  if (s < 3600) return `${Math.floor(s / 60)}m ago`
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`
  return `${Math.floor(s / 86400)}d ago`
}

function RuleRow({ rule, onPatch, onSelect, selected }) {
  const last = rule.last_status
  return (
    <div
      className={`border rounded-xl p-3 cursor-pointer transition-colors ${
        selected ? 'border-blue-400 bg-blue-50/40' : 'border-slate-200 bg-white hover:border-slate-300'
      } ${last === 'fail' ? 'border-l-4 border-l-red-500' : ''}`}
      onClick={() => onSelect(rule)}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="text-sm">{TOOL_ICON[rule.source_tool] || '🔗'}</span>
            <h4 className="text-sm font-semibold text-slate-900 truncate">{rule.name}</h4>
          </div>
          <p className="text-[11px] text-slate-500 mt-0.5 truncate">
            {rule.source_tool} → expect {rule.expect_tool} within {rule.window_hours}h
            {rule.fails_7d > 0 && <span className="text-red-600 font-medium"> · {rule.fails_7d} fails / 7d</span>}
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {last && (
            <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full border ${STATUS_STYLE[last] || ''}`}>
              {last.toUpperCase()}
            </span>
          )}
          <span className="text-[10px] text-slate-400 hidden md:block">{timeAgo(rule.last_checked_at)}</span>
          <button
            onClick={e => { e.stopPropagation(); onPatch(rule.id, { mode: rule.mode === 'alert' ? 'observe' : 'alert' }) }}
            className={`text-[10px] font-medium px-2 py-1 rounded-lg border ${
              rule.mode === 'alert'
                ? 'bg-red-50 text-red-700 border-red-200'
                : 'bg-slate-50 text-slate-500 border-slate-200'
            }`}
            title="observe = dashboard only · alert = Slack alert on fail"
          >
            {rule.mode === 'alert' ? '🔔 Alert' : '👁 Observe'}
          </button>
          <button
            onClick={e => { e.stopPropagation(); onPatch(rule.id, { enabled: !rule.enabled }) }}
            className={`w-8 h-4.5 rounded-full relative transition-colors ${rule.enabled ? 'bg-green-500' : 'bg-slate-300'}`}
            style={{ height: '18px' }}
            title={rule.enabled ? 'Enabled' : 'Disabled'}
          >
            <span className={`absolute top-0.5 w-3.5 h-3.5 bg-white rounded-full transition-all ${rule.enabled ? 'left-4' : 'left-0.5'}`} />
          </button>
        </div>
      </div>
    </div>
  )
}

export default function SentinelPanel() {
  const [rules, setRules] = useState([])
  const [runs, setRuns] = useState([])
  const [stats, setStats] = useState({})
  const [selected, setSelected] = useState(null)
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setLoading(true); setError(null)
    try {
      const [r1, r2, r3] = await Promise.all([
        api.get('/api/sentinel/rules'),
        api.get('/api/sentinel/runs', { params: { limit: 40 } }),
        api.get('/api/sentinel/stats'),
      ])
      setRules(r1.data.rules || [])
      setRuns(r2.data.runs || [])
      setStats(r3.data || {})
    } catch (e) {
      setError(e.response?.data?.detail || e.message || 'Failed to load sentinel data.')
    } finally { setLoading(false) }
  }, [])

  useEffect(() => { load() }, [load])

  const patchRule = async (id, patch) => {
    setRules(prev => prev.map(r => r.id === id ? { ...r, ...patch } : r))
    try { await api.patch(`/api/sentinel/rules/${id}`, patch) } catch { load() }
  }

  const runNow = async () => {
    setRunning(true)
    try {
      await api.post('/api/sentinel/run')
      setTimeout(load, 4000)
    } catch (e) {
      setError(e.response?.data?.detail || 'Run failed to start')
    } finally { setTimeout(() => setRunning(false), 4000) }
  }

  const shownRuns = selected ? runs.filter(r => r.rule_id === selected.id) : runs

  return (
    <div className="h-full overflow-y-auto bg-slate-50 text-slate-900 flex flex-col">
      {/* Header */}
      <div className="bg-slate-900 text-white px-6 py-5 border-b border-slate-800 flex-shrink-0">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-xl font-bold">Connector Sentinel</h2>
            <p className="text-sm text-slate-400 mt-0.5">
              Proactive SOP checks across HubSpot · Aloware · DocuSign · HumbleFax
            </p>
          </div>
          <button onClick={runNow} disabled={running}
            className="text-xs bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white px-4 py-2 rounded-lg font-medium">
            {running ? 'Running…' : '▶ Run checks now'}
          </button>
        </div>
        <div className="flex gap-3 mt-4 flex-wrap">
          <div className="bg-white/10 px-3 py-1.5 rounded text-sm">
            <span className="font-bold">{stats.enabled_rules ?? '–'}</span>
            <span className="text-slate-400 ml-1">Rules</span>
          </div>
          <div className="bg-white/10 px-3 py-1.5 rounded text-sm">
            <span className="font-bold text-green-400">{stats.passes_24h ?? '–'}</span>
            <span className="text-slate-400 ml-1">Pass 24h</span>
          </div>
          <div className="bg-white/10 px-3 py-1.5 rounded text-sm">
            <span className="font-bold text-red-400">{stats.fails_24h ?? '–'}</span>
            <span className="text-slate-400 ml-1">Fail 24h</span>
          </div>
          <div className="bg-white/10 px-3 py-1.5 rounded text-sm">
            <span className="font-bold text-amber-400">{stats.errors_24h ?? '–'}</span>
            <span className="text-slate-400 ml-1">Errors 24h</span>
          </div>
        </div>
      </div>

      <div className="flex flex-1 overflow-hidden">
        {/* Rules — left */}
        <div className="flex-1 overflow-y-auto p-5 min-w-0">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Rules {selected && <button onClick={() => setSelected(null)} className="ml-2 text-blue-600 normal-case font-medium">(clear filter)</button>}
            </h3>
            <button onClick={load} className="text-xs text-slate-500 hover:text-blue-600">↻ Refresh</button>
          </div>
          {error && (
            <div className="bg-red-50 border border-red-200 text-red-700 text-sm px-4 py-3 rounded-xl mb-4">⚠ {error}</div>
          )}
          {loading ? (
            <div className="space-y-2">{[...Array(4)].map((_, i) => (
              <div key={i} className="bg-white border border-slate-200 rounded-xl p-4 animate-pulse">
                <div className="h-3 bg-slate-100 rounded w-1/3 mb-2" /><div className="h-2.5 bg-slate-100 rounded w-1/2" />
              </div>))}
            </div>
          ) : rules.length === 0 ? (
            <div className="text-center py-16 bg-white border border-dashed border-slate-300 rounded-xl">
              <p className="text-2xl mb-2">🛰</p>
              <p className="text-slate-600 font-medium mb-1">No sentinel rules yet</p>
              <p className="text-slate-400 text-xs">Rules define "when X happens in one tool, expect Y in another".</p>
            </div>
          ) : (
            <div className="space-y-2">
              {rules.map(r => (
                <RuleRow key={r.id} rule={r} onPatch={patchRule}
                  onSelect={ru => setSelected(s => s?.id === ru.id ? null : ru)}
                  selected={selected?.id === r.id} />
              ))}
            </div>
          )}
        </div>

        {/* Runs — right rail */}
        <div className="w-80 xl:w-96 border-l border-slate-200 bg-white overflow-y-auto flex-shrink-0 p-4">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-3">
            {selected ? `Runs — ${selected.name}` : 'Recent Runs'}
          </h3>
          {shownRuns.length === 0 ? (
            <p className="text-sm text-slate-400 italic">No runs yet — checks run every 15 minutes.</p>
          ) : (
            <div className="space-y-2">
              {shownRuns.map(run => (
                <div key={run.id} className={`border rounded-lg p-2.5 text-xs ${STATUS_STYLE[run.status] || 'border-slate-200'}`}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold truncate">{run.rule_name}</span>
                    <span className="text-[10px] font-bold shrink-0">{run.status.toUpperCase()}</span>
                  </div>
                  <div className="text-[10px] opacity-75 mt-0.5">
                    {timeAgo(run.checked_at)}
                    {run.subject_ref && <span> · {run.subject_ref}</span>}
                    {run.details?.reason && <span> · {String(run.details.reason).slice(0, 80)}</span>}
                    {run.details?.failed != null && <span> · {run.details.failed}/{run.details.triggered} failed</span>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
