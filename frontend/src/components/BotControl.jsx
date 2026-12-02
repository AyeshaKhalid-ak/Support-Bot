import { useState, useEffect, useCallback } from 'react'
import api from '../api/client'
import { useToast } from '../context/ToastContext'

export default function BotControl({ tenantId }) {
  const { success: toastSuccess, error: toastError } = useToast()
  const [enabled, setEnabled]   = useState(null)   // null = loading
  const [health, setHealth]     = useState(null)   // ingestion freshness
  const [loading, setLoading]   = useState(true)
  const [toggling, setToggling] = useState(false)
  const [lastAction, setLastAction] = useState(
    () => localStorage.getItem('asaar_last_bot_action') || ''
  )

  const loadStatus = useCallback(async () => {
    setLoading(true)
    try {
      const params = tenantId ? { tenant_id: tenantId } : {}
      const r = await api.get('/api/bot/status', { params })
      setEnabled(r.data.enabled)
      setHealth(r.data)
    } catch (e) {
      const msg = e.response?.data?.detail || 'Could not fetch bot status.'
      toastError(msg)
      console.error('Bot status error:', e)
    } finally {
      setLoading(false)
    }
  }, [tenantId])

  useEffect(() => { loadStatus() }, [loadStatus])

  async function toggle() {
    if (toggling || enabled === null) return
    setToggling(true)
    const newState = !enabled
    try {
      const qs = tenantId ? `?tenant_id=${tenantId}` : ''
      await api.put(`/api/bot/toggle${qs}`, { enabled: newState })
      setEnabled(newState)
      const msg = `Bot turned ${newState ? 'ON' : 'OFF'} · ${new Date().toLocaleTimeString()}`
      setLastAction(msg)
      localStorage.setItem('asaar_last_bot_action', msg)
      toastSuccess(`Bot is now ${newState ? 'ACTIVE' : 'INACTIVE'}`)
    } catch (e) {
      const msg = e.response?.data?.detail || 'Toggle failed — bot state may not have changed.'
      toastError(msg)
      console.error('Toggle failed:', e)
    } finally {
      setToggling(false)
    }
  }

  const isLoading = loading || toggling

  return (
    <div className="h-full overflow-y-auto p-4 flex justify-center pt-8">
      <div className="w-full max-w-md">
        <div className="bg-white border border-gray-200 rounded-2xl p-8 text-center">

          {/* Icon */}
          <div className="text-5xl mb-4">🤖</div>
          <h2 className="text-lg font-bold text-gray-900 mb-2">Bot Toggle</h2>
          <p className="text-sm text-gray-500 mb-6 leading-relaxed">
            Enable or disable the AI support bot without code changes.
            When <span className="text-red-600 font-medium">OFF</span>, Slack events are silently discarded
            (returns 200 — no retries, no noise in channels).
            Resumes within 30 seconds when turned back <span className="text-green-400 font-medium">ON</span>.
          </p>

          {/* Status indicator */}
          <div className="inline-flex items-center gap-3 bg-gray-50 border border-gray-200 rounded-xl px-5 py-3 mb-6">
            {isLoading ? (
              <>
                <span className="w-2.5 h-2.5 rounded-full bg-gray-600 animate-pulse" />
                <span className="text-sm text-gray-500">Checking status…</span>
              </>
            ) : enabled && health?.ingestion_stale ? (
              <>
                <span className="w-2.5 h-2.5 rounded-full bg-amber-500"
                  style={{ boxShadow: '0 0 8px #f59e0b66' }} />
                <span className="text-sm text-amber-600 font-semibold">ENABLED · NO NEW MESSAGES</span>
                <span className="text-xs text-gray-600">
                  {health?.last_message_at
                    ? `last ingested ${new Date(health.last_message_at).toLocaleString()} (${Math.round((health.hours_since_last_message || 0) / 24)}d ago)`
                    : 'nothing ingested yet'}
                </span>
              </>
            ) : enabled ? (
              <>
                <span className="w-2.5 h-2.5 rounded-full bg-green-500"
                  style={{ boxShadow: '0 0 8px #22c55e66' }} />
                <span className="text-sm text-green-400 font-semibold">ACTIVE</span>
                <span className="text-xs text-gray-600">
                  processing Slack messages
                  {health?.last_message_at && ` · last ${new Date(health.last_message_at).toLocaleString()}`}
                </span>
              </>
            ) : (
              <>
                <span className="w-2.5 h-2.5 rounded-full bg-red-500"
                  style={{ boxShadow: '0 0 8px #ef444466' }} />
                <span className="text-sm text-red-600 font-semibold">INACTIVE</span>
                <span className="text-xs text-gray-600">messages are discarded</span>
              </>
            )}
          </div>

          {/* Toggle button */}
          <button
            onClick={toggle}
            disabled={isLoading || enabled === null}
            className={`w-full py-3 rounded-xl font-semibold text-sm transition-all mb-4
              disabled:opacity-40 disabled:cursor-not-allowed ${
              isLoading   ? 'bg-gray-200 text-gray-600' :
              enabled     ? 'bg-red-600 hover:bg-red-500 active:bg-red-700 text-white' :
                            'bg-green-600 hover:bg-green-500 active:bg-green-700 text-white'
            }`}
          >
            {isLoading  ? 'Updating…' :
             enabled    ? '🔴  Turn Bot OFF' :
                          '🟢  Turn Bot ON'}
          </button>

          {/* Last action note */}
          {lastAction && (
            <p className="text-xs text-gray-700 mb-4">{lastAction}</p>
          )}

          {/* How it works */}
          <div className="bg-gray-50 border border-gray-200 rounded-xl p-4 text-left">
            <div className="text-xs font-semibold text-gray-600 mb-2 uppercase tracking-wider">How it works</div>
            <ul className="text-xs text-gray-600 space-y-1.5 leading-relaxed">
              <li>• Toggle writes a <code className="text-gray-500 bg-white px-1 rounded">bot_enabled</code> flag to DynamoDB</li>
              <li>• The Lambda checks this flag on every Slack event (30s TTL cache)</li>
              <li>• Works per-client — other tenants are not affected</li>
              <li>• No code deploys or Lambda restarts needed</li>
            </ul>
          </div>
        </div>
      </div>
    </div>
  )
}
