import { useState, useEffect, useCallback } from 'react'
import Layout from '../components/Layout'
import { useAuth } from '../context/AuthContext'
import api from '../api/client'

// ── Reusable sub-components ──────────────────────────────────────────────────

function SectionHeader({ icon, title, subtitle }) {
  return (
    <div className="flex items-center gap-3 mb-4">
      <span className="text-2xl">{icon}</span>
      <div>
        <h2 className="text-sm font-bold text-gray-900">{title}</h2>
        <p className="text-xs text-gray-500 mt-0.5">{subtitle}</p>
      </div>
    </div>
  )
}

function StatusBadge({ ok, label }) {
  return (
    <span className={`inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full border ${
      ok
        ? 'bg-green-950 text-green-400 border-green-900'
        : 'bg-gray-100 text-gray-500 border-gray-300'
    }`}>
      <span className={`w-1.5 h-1.5 rounded-full ${ok ? 'bg-green-400' : 'bg-gray-600'}`} />
      {label}
    </span>
  )
}

function SecretInput({ label, value, placeholder, onChange, isSet }) {
  const [editing, setEditing] = useState(false)
  return (
    <div>
      <div className="flex items-center justify-between mb-1">
        <label className="text-xs text-gray-500">{label}</label>
        {isSet && !editing && (
          <button
            onClick={() => setEditing(true)}
            className="text-xs text-blue-500 hover:text-blue-600"
          >
            Replace
          </button>
        )}
      </div>
      {isSet && !editing ? (
        <div className="flex items-center gap-2 bg-gray-50 border border-gray-200 rounded-lg px-3 py-2">
          <span className="text-xs text-gray-500 font-mono">{value || '••••••••••••'}</span>
          <StatusBadge ok label="Set" />
        </div>
      ) : (
        <input
          type="password"
          value={editing ? '' : (value || '')}
          onChange={e => onChange(e.target.value)}
          placeholder={placeholder}
          className="w-full bg-gray-50 border border-gray-300 text-gray-800 text-sm font-mono
                     rounded-lg px-3 py-2 focus:outline-none focus:border-blue-500 placeholder-gray-700"
        />
      )}
    </div>
  )
}

function ChannelTag({ channel, onRemove }) {
  return (
    <div className="flex items-center gap-2 bg-gray-100 border border-gray-300 rounded-lg px-3 py-1.5">
      <span className="text-xs text-gray-600 font-mono">#</span>
      <div className="flex-1 min-w-0">
        <span className="text-xs text-gray-800 font-medium truncate block">{channel.name || channel.id}</span>
        <span className="text-xs text-gray-600 font-mono">{channel.id}</span>
      </div>
      <button
        onClick={() => onRemove(channel.id)}
        className="text-gray-600 hover:text-red-600 transition-colors text-sm leading-none ml-1 flex-shrink-0"
        title="Remove channel"
      >
        ✕
      </button>
    </div>
  )
}

function AddChannelModal({ onClose, onAdd }) {
  const [id, setId]     = useState('')
  const [name, setName] = useState('')
  const [saving, setSaving] = useState(false)

  async function submit(e) {
    e.preventDefault()
    if (!id.trim()) return
    setSaving(true)
    await onAdd({ id: id.trim(), name: name.trim() || id.trim() })
    setSaving(false)
    onClose()
  }

  return (
    <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4">
      <div className="bg-white border border-gray-200 rounded-2xl w-full max-w-sm shadow-2xl">
        <div className="flex items-center justify-between px-5 py-4 border-b border-gray-200">
          <h3 className="text-sm font-semibold text-gray-900">Add Slack Channel</h3>
          <button onClick={onClose} className="text-gray-600 hover:text-gray-600 text-lg leading-none">✕</button>
        </div>
        <form onSubmit={submit} className="p-5 space-y-4">
          <div>
            <label className="block text-xs text-gray-500 mb-1">Channel ID <span className="text-gray-600">(from Slack)</span></label>
            <input
              value={id} onChange={e => setId(e.target.value)}
              placeholder="C095S3QUDM1"
              required autoFocus
              className="w-full bg-gray-50 border border-gray-300 text-gray-800 text-sm font-mono
                         rounded-lg px-3 py-2 focus:outline-none focus:border-blue-500 placeholder-gray-700"
            />
            <p className="text-xs text-gray-700 mt-1">Right-click a channel in Slack → View channel details → Copy ID</p>
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">Display Name <span className="text-gray-600">(optional)</span></label>
            <input
              value={name} onChange={e => setName(e.target.value)}
              placeholder="general"
              className="w-full bg-gray-50 border border-gray-300 text-gray-800 text-sm
                         rounded-lg px-3 py-2 focus:outline-none focus:border-blue-500 placeholder-gray-700"
            />
          </div>
          <div className="flex gap-2 pt-1">
            <button type="button" onClick={onClose}
              className="flex-1 text-xs bg-gray-100 border border-gray-300 text-gray-600
                         hover:bg-gray-200 py-2 rounded-lg transition-colors">
              Cancel
            </button>
            <button type="submit" disabled={saving || !id.trim()}
              className="flex-1 text-xs bg-blue-600 hover:bg-blue-500 text-white py-2 rounded-lg
                         transition-colors disabled:opacity-40">
              {saving ? 'Adding…' : 'Add Channel'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function Channels() {
  const { activeTenantId } = useAuth()

  const [config, setConfig]         = useState(null)
  const [loading, setLoading]       = useState(true)
  const [saving, setSaving]         = useState(false)
  const [saved, setSaved]           = useState(false)
  const [error, setError]           = useState(null)
  const [showAddChannel, setShowAddChannel] = useState(false)

  // Editable fields
  const [botToken, setBotToken]           = useState('')
  const [signingSecret, setSigningSecret] = useState('')
  const [workspaceName, setWorkspaceName] = useState('')
  const [replyInThread, setReplyInThread] = useState(true)
  const [historyDays, setHistoryDays]     = useState(30)
  const [backfill, setBackfill]           = useState(null)   // status object
  const [backfillBusy, setBackfillBusy]   = useState(false)
  const [outputMode, setOutputMode]       = useState('thread')
  const [fallbackChannelId, setFallbackChannelId] = useState('')
  const [outputEnabled, setOutputEnabled] = useState(false)  // must be manually enabled
  const [reviewMode, setReviewMode]       = useState(true)   // test mode on by default
  const [reviewerUserId, setReviewerUserId] = useState('')

  const load = useCallback(async () => {
    if (!activeTenantId) return
    setLoading(true)
    setError(null)
    try {
      const r = await api.get(`/api/channels?tenant_id=${activeTenantId}`)
      const d = r.data
      setConfig(d)
      setBotToken(d.slack_input?.bot_token || '')
      setSigningSecret(d.slack_input?.signing_secret || '')
      setWorkspaceName(d.slack_input?.workspace_name || '')
      setReplyInThread(d.slack_input?.reply_in_thread ?? true)
      setHistoryDays(d.slack_input?.history_days ?? 30)
      setOutputMode(d.slack_output?.mode || 'thread')
      setFallbackChannelId(d.slack_output?.fallback_channel_id || '')
      setOutputEnabled(d.slack_output?.enabled ?? false)       // off by default
      setReviewMode(d.slack_output?.review_mode ?? true)       // test mode on by default
      setReviewerUserId(d.slack_output?.reviewer_user_id || '')
    } catch (e) {
      setError(e.response?.data?.detail || 'Failed to load channel config')
    } finally {
      setLoading(false)
    }
  }, [activeTenantId])

  useEffect(() => { load() }, [load])

  async function save() {
    setSaving(true); setSaved(false); setError(null)
    try {
      await api.put(`/api/channels?tenant_id=${activeTenantId}`, {
        slack_input: {
          bot_token:          botToken,
          signing_secret:     signingSecret,
          workspace_name:     workspaceName,
          reply_in_thread:    replyInThread,
          history_days:       Number(historyDays) || 30,
          monitored_channels: config?.slack_input?.monitored_channels || [],
        },
        slack_output: {
          enabled:             outputEnabled,
          mode:                outputMode,
          fallback_channel_id: fallbackChannelId || null,
          review_mode:         reviewMode,
          reviewer_user_id:    reviewerUserId || null,
        },
      })
      setSaved(true)
      setTimeout(() => setSaved(false), 3000)
      await load()
    } catch (e) {
      setError(e.response?.data?.detail || 'Save failed')
    } finally {
      setSaving(false)
    }
  }

  const loadBackfillStatus = useCallback(async () => {
    if (!activeTenantId) return
    try {
      const r = await api.get(`/api/slack/backfill/status?tenant_id=${activeTenantId}`)
      setBackfill(r.data)
    } catch { /* non-fatal */ }
  }, [activeTenantId])

  useEffect(() => { loadBackfillStatus() }, [loadBackfillStatus])

  useEffect(() => {
    if (backfill?.status !== 'running') return
    const t = setInterval(loadBackfillStatus, 4000)
    return () => clearInterval(t)
  }, [backfill?.status, loadBackfillStatus])

  async function startBackfill() {
    setBackfillBusy(true); setError(null)
    try {
      await api.post(`/api/slack/backfill?tenant_id=${activeTenantId}&days=${Number(historyDays) || 30}`)
      setTimeout(loadBackfillStatus, 1500)
    } catch (e) {
      setError(e.response?.data?.detail || 'Backfill failed to start')
    } finally {
      setBackfillBusy(false)
    }
  }

  async function addChannel(channel) {
    await api.post(`/api/channels/channels?tenant_id=${activeTenantId}`, channel)
    await load()
  }

  async function removeChannel(channelId) {
    await api.delete(`/api/channels/channels/${channelId}?tenant_id=${activeTenantId}`)
    await load()
  }

  const channels = config?.slack_input?.monitored_channels || []
  const tokenSet  = config?.slack_input?.bot_token_set
  const secretSet = config?.slack_input?.signing_secret_set

  return (
    <Layout>
      <div className="h-full overflow-y-auto">
        <div className="max-w-3xl mx-auto px-5 py-6 space-y-6">

          {/* Page header */}
          <div className="flex items-center justify-between">
            <div>
              <h1 className="text-base font-bold text-gray-900">Channels</h1>
              <p className="text-xs text-gray-500 mt-0.5">
                Configure where the bot listens and where it replies
              </p>
            </div>
            <div className="flex items-center gap-2">
              {saved && (
                <span className="text-xs text-green-400 flex items-center gap-1">
                  <span>✓</span> Saved
                </span>
              )}
              <button
                onClick={save}
                disabled={saving || loading}
                className="text-xs bg-blue-600 hover:bg-blue-500 text-white px-4 py-1.5
                           rounded-lg disabled:opacity-40 transition-colors font-medium"
              >
                {saving ? 'Saving…' : 'Save Changes'}
              </button>
            </div>
          </div>

          {error && (
            <div className="bg-red-50/50 border border-red-200 text-red-600 text-xs px-4 py-3 rounded-xl">
              {error}
            </div>
          )}

          {loading ? (
            <div className="space-y-4">
              {[1, 2].map(i => (
                <div key={i} className="bg-white border border-gray-200 rounded-2xl p-5 animate-pulse h-48" />
              ))}
            </div>
          ) : (
            <>
              {/* ── INPUT CHANNELS ─────────────────────────────────────────── */}
              <div className="bg-white border border-gray-200 rounded-2xl p-5">
                <SectionHeader
                  icon="📥"
                  title="Input Channels"
                  subtitle="Where the bot listens for messages"
                />

                {/* Slack workspace */}
                <div className="bg-gray-50 border border-gray-200 rounded-xl p-4 mb-4">
                  <div className="flex items-center justify-between mb-4">
                    <div className="flex items-center gap-2.5">
                      <span className="text-lg">💬</span>
                      <div>
                        <div className="text-sm font-semibold text-gray-900">Slack</div>
                        <div className="text-xs text-gray-600">Receive messages from your Slack workspace</div>
                      </div>
                    </div>
                    <StatusBadge ok={tokenSet && secretSet} label={tokenSet && secretSet ? 'Connected' : 'Not configured'} />
                  </div>

                  <div className="space-y-3">
                    <SecretInput
                      label="Bot Token"
                      value={botToken}
                      placeholder="xoxb-••••••••••••••••••••"
                      onChange={setBotToken}
                      isSet={tokenSet}
                    />
                    <SecretInput
                      label="Signing Secret"
                      value={signingSecret}
                      placeholder="••••••••••••••••••••••••"
                      onChange={setSigningSecret}
                      isSet={secretSet}
                    />
                    <div>
                      <label className="block text-xs text-gray-500 mb-1">Workspace Name <span className="text-gray-600">(display only)</span></label>
                      <input
                        value={workspaceName}
                        onChange={e => setWorkspaceName(e.target.value)}
                        placeholder="Asaar Medical"
                        className="w-full bg-white border border-gray-300 text-gray-800 text-sm
                                   rounded-lg px-3 py-2 focus:outline-none focus:border-blue-500 placeholder-gray-700"
                      />
                    </div>

                  </div>
                </div>

                {/* Monitored channels */}
                <div>
                  <div className="flex items-center justify-between mb-2">
                    <div>
                      <span className="text-xs font-semibold text-gray-600">Monitored Channels</span>
                      <span className="text-xs text-gray-600 ml-2">{channels.length} channel{channels.length !== 1 ? 's' : ''}</span>
                    </div>
                    <button
                      onClick={() => setShowAddChannel(true)}
                      className="text-xs bg-gray-100 hover:bg-gray-200 border border-gray-300
                                 text-gray-600 px-2.5 py-1 rounded-lg transition-colors"
                    >
                      + Add Channel
                    </button>
                  </div>

                  {channels.length === 0 ? (
                    <div className="bg-gray-50 border border-dashed border-gray-200 rounded-xl p-4 text-center">
                      <p className="text-xs text-gray-600">No channels configured.</p>
                      <p className="text-xs text-gray-700 mt-0.5">Add a Slack channel ID to start monitoring.</p>
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      {channels.map(ch => (
                        <ChannelTag
                          key={ch.id}
                          channel={ch}
                          onRemove={removeChannel}
                        />
                      ))}
                    </div>
                  )}
                </div>

                {/* Placeholder for future input channels */}
                <div className="mt-4 bg-gray-50/50 border border-dashed border-gray-200 rounded-xl p-4 flex items-center gap-3">
                  <span className="text-xl opacity-40">+</span>
                  <div>
                    <p className="text-xs font-medium text-gray-600">More channels coming</p>
                    <p className="text-xs text-gray-700">Microsoft Teams, Email, WhatsApp</p>
                  </div>
                </div>
              </div>

              {/* ── OUTPUT CHANNELS ────────────────────────────────────────── */}
              <div className="bg-white border border-gray-200 rounded-2xl p-5">
                <SectionHeader
                  icon="📤"
                  title="Output Channels"
                  subtitle="Where the bot sends its responses"
                />

                {/* Slack output */}
                <div className="bg-gray-50 border border-gray-200 rounded-xl p-4 mb-4">
                  <div className="flex items-center justify-between mb-4">
                    <div className="flex items-center gap-2.5">
                      <span className="text-lg">💬</span>
                      <div>
                        <div className="text-sm font-semibold text-gray-900">Slack</div>
                        <div className="text-xs text-gray-600">Post responses back into Slack</div>
                      </div>
                    </div>
                    <label className="relative inline-flex items-center cursor-pointer">
                      <input
                        type="checkbox"
                        checked={outputEnabled}
                        onChange={e => setOutputEnabled(e.target.checked)}
                        className="sr-only peer"
                      />
                      <div className="w-9 h-5 bg-gray-200 peer-focus:outline-none rounded-full peer
                                      peer-checked:after:translate-x-full peer-checked:after:border-white
                                      after:content-[''] after:absolute after:top-0.5 after:left-[2px]
                                      after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all
                                      peer-checked:bg-blue-600 relative" />
                    </label>
                  </div>

                  <div className={`space-y-3 transition-opacity ${outputEnabled ? 'opacity-100' : 'opacity-40 pointer-events-none'}`}>
                    <div className="flex items-center gap-2">
                      <input
                        id="reply-thread"
                        type="checkbox"
                        checked={replyInThread}
                        onChange={e => setReplyInThread(e.target.checked)}
                        className="rounded border-gray-600 bg-gray-100 accent-blue-500"
                      />
                      <label htmlFor="reply-thread" className="text-xs text-gray-600 cursor-pointer">
                        Reply in thread (recommended — keeps client channels clean)
                      </label>
                    </div>

                    {/* ── History window + backfill (V2) ── */}
                    <div className="border border-slate-200 rounded-lg p-3 bg-slate-50/60">
                      <label className="block text-xs font-medium text-gray-600 mb-1">
                        📥 Slack history window
                      </label>
                      <p className="text-[11px] text-gray-400 mb-2">
                        How far back to ingest past messages from the monitored channels
                        (read-only — nothing is classified or replied to during backfill).
                      </p>
                      <div className="flex items-center gap-2">
                        <input
                          type="number" min="1" max="365"
                          value={historyDays}
                          onChange={e => setHistoryDays(e.target.value)}
                          className="w-20 text-sm border border-gray-300 rounded-lg px-2 py-1.5 focus:outline-none focus:border-blue-400"
                        />
                        <span className="text-xs text-gray-500">days</span>
                        <button
                          type="button"
                          onClick={startBackfill}
                          disabled={backfillBusy || backfill?.status === 'running'}
                          className="ml-auto text-xs bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white px-3 py-1.5 rounded-lg font-medium"
                        >
                          {backfill?.status === 'running' ? 'Backfilling…' : '📥 Backfill now'}
                        </button>
                      </div>
                      {backfill && backfill.status !== 'never_run' && (
                        <div className={`mt-2 text-[11px] rounded-lg px-2.5 py-1.5 border ${
                          backfill.status === 'running' ? 'bg-blue-50 border-blue-200 text-blue-700'
                          : backfill.status === 'done' ? 'bg-green-50 border-green-200 text-green-700'
                          : 'bg-red-50 border-red-200 text-red-700'
                        }`}>
                          {backfill.status === 'running' && (
                            <>⏳ Ingesting… {backfill.messages_ingested ?? 0} messages
                            {backfill.current_channel ? ` · ${backfill.current_channel}` : ''}</>
                          )}
                          {backfill.status === 'done' && (
                            <>✓ Last backfill: {backfill.messages_ingested ?? 0} messages,
                            {' '}{backfill.threads_fetched ?? 0} threads ({backfill.days}d window)</>
                          )}
                          {backfill.status === 'error' && <>⚠ Backfill failed: {backfill.error}</>}
                          {backfill.status === 'stale' && <>⚠ Backfill stopped: {backfill.error}</>}
                          {backfill.warning && <div>⚠ {backfill.warning}</div>}
                        </div>
                      )}
                    </div>
                    <div>
                      <label className="block text-xs text-gray-500 mb-1">Reply Mode</label>
                      <div className="grid grid-cols-3 gap-2">
                        {[
                          { value: 'thread',  label: 'In Thread',  desc: 'Reply to original message' },
                          { value: 'channel', label: 'In Channel', desc: 'Post to same channel' },
                          { value: 'dm',      label: 'DM User',    desc: 'Send as direct message' },
                        ].map(opt => (
                          <button
                            key={opt.value}
                            onClick={() => setOutputMode(opt.value)}
                            className={`text-left p-2.5 rounded-xl border text-xs transition-colors ${
                              outputMode === opt.value
                                ? 'bg-blue-950 border-blue-700 text-blue-600'
                                : 'bg-white border-gray-300 text-gray-500 hover:border-gray-400'
                            }`}
                          >
                            <div className="font-medium">{opt.label}</div>
                            <div className="text-gray-600 mt-0.5 text-[11px]">{opt.desc}</div>
                          </button>
                        ))}
                      </div>
                    </div>

                    <div>
                      <label className="block text-xs text-gray-500 mb-1">
                        Fallback Channel ID
                        <span className="text-gray-600 ml-1">(used when thread context is unavailable)</span>
                      </label>
                      <input
                        value={fallbackChannelId}
                        onChange={e => setFallbackChannelId(e.target.value)}
                        placeholder="C095S3QUDM1"
                        className="w-full bg-white border border-gray-300 text-gray-800 text-sm font-mono
                                   rounded-lg px-3 py-2 focus:outline-none focus:border-blue-500 placeholder-gray-700"
                      />
                    </div>
                  </div>
                </div>

                {/* ── Test / Review Mode ── */}
                <div className={`border rounded-xl p-4 mb-4 transition-colors ${
                  reviewMode
                    ? 'bg-amber-50 border-amber-300'
                    : 'bg-gray-50 border-gray-200'
                }`}>
                  <div className="flex items-start justify-between gap-3 mb-3">
                    <div className="flex items-center gap-2.5">
                      <span className="text-lg">🧪</span>
                      <div>
                        <div className="text-sm font-semibold text-gray-900 flex items-center gap-2">
                          Test Mode
                          {reviewMode && (
                            <span className="text-[10px] font-bold bg-amber-500 text-white px-1.5 py-0.5 rounded-full uppercase tracking-wide">
                              Active
                            </span>
                          )}
                        </div>
                        <div className="text-xs text-gray-600 mt-0.5">
                          Bot drafts go to you as a DM — not to client channels
                        </div>
                      </div>
                    </div>
                    <label className="relative inline-flex items-center cursor-pointer shrink-0 mt-0.5">
                      <input
                        type="checkbox"
                        checked={reviewMode}
                        onChange={e => setReviewMode(e.target.checked)}
                        className="sr-only peer"
                      />
                      <div className="w-9 h-5 bg-gray-200 peer-focus:outline-none rounded-full peer
                                      peer-checked:after:translate-x-full peer-checked:after:border-white
                                      after:content-[''] after:absolute after:top-0.5 after:left-[2px]
                                      after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all
                                      peer-checked:bg-amber-500 relative" />
                    </label>
                  </div>

                  {reviewMode && (
                    <div className="space-y-3">
                      <div className="bg-amber-100/60 border border-amber-200 rounded-lg px-3 py-2 text-xs text-amber-800">
                        When you click <strong>Send Reply</strong> in the triage dashboard, the bot will DM you in Slack with the suggested reply and the original thread context — instead of posting directly in the client channel. You can then copy the text and reply manually.
                      </div>
                      <div>
                        <label className="block text-xs text-gray-500 mb-1">
                          Your Slack User ID
                          <span className="text-gray-600 ml-1">(drafts will be DMed here)</span>
                        </label>
                        <input
                          value={reviewerUserId}
                          onChange={e => setReviewerUserId(e.target.value)}
                          placeholder="U08XXXXXXXX"
                          className="w-full bg-white border border-amber-300 text-gray-800 text-sm font-mono
                                     rounded-lg px-3 py-2 focus:outline-none focus:border-amber-500 placeholder-gray-500"
                        />
                        <p className="text-xs text-gray-600 mt-1">
                          In Slack: click your profile photo → <em>View profile</em> → ⋯ menu → <em>Copy member ID</em>
                        </p>
                      </div>
                    </div>
                  )}
                </div>

                {/* Placeholder future outputs */}
                <div className="bg-gray-50/50 border border-dashed border-gray-200 rounded-xl p-4 flex items-center gap-3">
                  <span className="text-xl opacity-40">+</span>
                  <div>
                    <p className="text-xs font-medium text-gray-600">More outputs coming</p>
                    <p className="text-xs text-gray-700">Email digest, SMS, webhook</p>
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
      </div>

      {showAddChannel && (
        <AddChannelModal
          onClose={() => setShowAddChannel(false)}
          onAdd={addChannel}
        />
      )}
    </Layout>
  )
}
