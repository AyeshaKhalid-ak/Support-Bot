import { useState, useEffect, useCallback } from 'react'
import Layout from '../components/Layout'
import { useAuth } from '../context/AuthContext'
import api from '../api/client'

// ── Tool definitions (UI metadata) ───────────────────────────────────────────

const TOOL_DEFS = [
  {
    key: 'rag',
    icon: '📚',
    name: 'Knowledge Base',
    description: 'Searches internal guides and Q&A pairs using vector similarity. Used for answering how-to questions and procedural queries.',
    badge: 'Core',
    badgeColor: 'blue',
    phase: 1,
    fields: [
      { key: 'confidence_threshold', label: 'Confidence Threshold', type: 'number', min: 0, max: 1, step: 0.05,
        hint: 'Minimum similarity score (0–1). V2 pipeline uses CLUSTER_MATCH_THRESHOLD (default 0.80).' },
      { key: 'max_results', label: 'Max Results', type: 'number', min: 1, max: 20, step: 1,
        hint: 'How many chunks to retrieve per query.' },
      { key: 'bucket_name', label: 'S3 / MinIO Bucket', type: 'text',
        hint: 'Bucket containing your guide documents.' },
      { key: 'embedding_model', label: 'Embedding Model', type: 'select',
        options: ['voyage-3.5', 'voyage-3-large', 'text-embedding-3-small', 'text-embedding-3-large'],
        hint: 'Display only — embeddings use the EMBEDDING_MODEL env var (voyage-3.5, 1024 dims). voyage-2 is sunset.' },
    ],
  },
  {
    key: 'clickup',
    icon: '✅',
    name: 'ClickUp',
    description: 'Looks up task status, comments, and assignees. Can optionally auto-create tasks for missed issues.',
    badge: 'Core',
    badgeColor: 'blue',
    phase: 2,
    fields: [
      { key: 'api_key', label: 'API Key', type: 'password', placeholder: 'pk_••••••••••',
        hint: 'ClickUp personal API key or OAuth token.' },
      { key: 'space_id', label: 'Space ID', type: 'text', placeholder: '90182186617',
        hint: 'The ClickUp space to query for tasks.' },
      { key: 'create_tasks_enabled', label: 'Auto-create Tasks', type: 'checkbox',
        hint: 'Allow the bot to create ClickUp tasks for unresolved issues found in Slack.' },
      { key: 'escalation_assignee_id', label: 'Escalation Assignee', type: 'clickup_member',
        hint: 'Team member to assign escalated and auto-created tasks to.' },
      { key: 'list_routing', label: 'List Routing', type: 'clickup_list_routing',
        hint: 'Map each intent type to a ClickUp list. The bot routes new tasks to the correct list automatically.' },
    ],
  },
  {
    key: 'slack_history',
    icon: '🔍',
    name: 'Slack History',
    description: 'Searches historical Slack messages for similar past issues and resolutions. Improves answer quality for recurring problems.',
    badge: 'Core',
    badgeColor: 'blue',
    phase: 3,
    fields: [
      { key: 'lookback_days', label: 'Lookback Window (days)', type: 'number', min: 1, max: 365, step: 1,
        hint: 'How far back to search in Slack history.' },
      { key: 'max_results', label: 'Max Results', type: 'number', min: 1, max: 20, step: 1,
        hint: 'Max Slack messages to retrieve per search.' },
    ],
  },
  {
    key: 'hubspot',
    icon: '🏢',
    name: 'HubSpot CRM',
    description: 'Read-only access to HubSpot contacts, deals, and notes. Helps the bot give context-aware answers about client accounts.',
    badge: 'Add-on',
    badgeColor: 'purple',
    phase: 4,
    fields: [
      { key: 'api_key', label: 'Private App Token', type: 'password', placeholder: 'pat-na1-••••••••',
        hint: 'HubSpot private app token with CRM read scopes.' },
      { key: 'portal_id', label: 'Portal ID', type: 'text', placeholder: '12345678',
        hint: 'Your HubSpot account portal ID.' },
    ],
  },
  {
    key: 'aloware',
    icon: '📞',
    name: 'Aloware',
    description: 'Read-only access to call logs and contact history from Aloware. Provides context on recent customer interactions.',
    badge: 'Add-on',
    badgeColor: 'purple',
    phase: 4,
    fields: [
      { key: 'api_key', label: 'API Key', type: 'password', placeholder: '••••••••••••',
        hint: 'Aloware API key with read access.' },
      { key: 'subdomain', label: 'Subdomain', type: 'text', placeholder: 'yourcompany',
        hint: 'Your Aloware subdomain (yourcompany.aloware.com).' },
    ],
  },
  {
    key: 'humblefax',
    icon: '📠',
    name: 'Humblefax',
    description: 'Read-only access to fax logs and documents from Humblefax. Useful for medical document workflows.',
    badge: 'Add-on',
    badgeColor: 'purple',
    phase: 4,
    fields: [
      { key: 'api_key', label: 'API Key', type: 'password', placeholder: '••••••••••••',
        hint: 'Humblefax API key with read access.' },
    ],
  },
]

// ── Sub-components ────────────────────────────────────────────────────────────

function Toggle({ checked, onChange, disabled }) {
  return (
    <label className={`relative inline-flex items-center ${disabled ? 'cursor-not-allowed opacity-40' : 'cursor-pointer'}`}>
      <input type="checkbox" checked={checked} onChange={onChange} disabled={disabled} className="sr-only peer" />
      <div className="w-9 h-5 bg-gray-200 peer-focus:outline-none rounded-full peer relative
                      peer-checked:after:translate-x-full peer-checked:after:border-white
                      after:content-[''] after:absolute after:top-0.5 after:left-[2px]
                      after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all
                      peer-checked:bg-blue-600" />
    </label>
  )
}

function Badge({ label, color }) {
  const styles = {
    blue:   'bg-blue-950 text-blue-600 border-blue-900',
    purple: 'bg-purple-950 text-purple-400 border-purple-900',
    green:  'bg-green-950 text-green-400 border-green-900',
  }
  return (
    <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full border uppercase tracking-wider ${styles[color] || styles.blue}`}>
      {label}
    </span>
  )
}

// ── ClickUp live-data hooks ───────────────────────────────────────────────────

function useClickUpData(activeTenantId, apiKey, spaceId) {
  const [lists,   setLists]   = useState(null)   // null = not loaded yet
  const [members, setMembers] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error,   setError]   = useState(null)

  const load = useCallback(async () => {
    if (!activeTenantId) return
    setLoading(true); setError(null)
    try {
      const [lr, mr] = await Promise.all([
        api.get(`/api/clickup/lists?tenant_id=${activeTenantId}`),
        api.get(`/api/clickup/members?tenant_id=${activeTenantId}`),
      ])
      setLists(lr.data.lists || [])
      setMembers(mr.data.members || [])
    } catch (e) {
      setError(e.response?.data?.detail || 'Could not load ClickUp data — check API key and Space ID')
    } finally {
      setLoading(false)
    }
  }, [activeTenantId])

  return { lists, members, loading, error, load }
}

// ── ClickUp member dropdown ───────────────────────────────────────────────────

function ClickUpMemberField({ value, onChange, members, loading, error }) {
  const baseInput = "w-full bg-white border border-gray-300 text-gray-800 text-sm rounded-lg px-3 py-2 focus:outline-none focus:border-blue-500"

  if (loading) return <div className="text-xs text-gray-500 italic py-2">Loading members…</div>
  if (error)   return <div className="text-xs text-red-500 py-1">{error}</div>
  if (!members) return (
    <div className="text-xs text-gray-500 italic py-1">
      Load ClickUp data to see members ↑
    </div>
  )

  return (
    <select
      value={value || ''}
      onChange={e => onChange(e.target.value)}
      className={baseInput + " cursor-pointer"}
    >
      <option value="">— unassigned —</option>
      {members.map(m => (
        <option key={m.id} value={m.id}>
          {m.username}{m.email ? ` (${m.email})` : ''}
        </option>
      ))}
    </select>
  )
}

// ── Intent → List routing table ───────────────────────────────────────────────

const INTENT_ROUTING_DEFS = [
  { key: 'new_issue',       label: 'New Issue',        icon: '🐛', hint: 'Support bugs, errors, broken workflows' },
  { key: 'upgrade_request', label: 'Feature Request',  icon: '✨', hint: 'Enhancement & upgrade requests' },
  { key: 'question',        label: 'Question (escalated)', icon: '❓', hint: 'Questions that exceed RAG confidence threshold' },
]

function ClickUpListRoutingField({ value, onChange, lists, loading, error }) {
  const routing = value || {}

  if (loading) return <div className="text-xs text-gray-500 italic py-2">Loading lists…</div>
  if (error)   return <div className="text-xs text-red-500 py-1">{error}</div>
  if (!lists) return (
    <div className="text-xs text-gray-500 italic py-1">
      Load ClickUp data to configure routing ↑
    </div>
  )

  // Group lists by folder for the optgroup
  const grouped = {}
  for (const lst of lists) {
    const group = lst.folder || '— Space-level —'
    if (!grouped[group]) grouped[group] = []
    grouped[group].push(lst)
  }

  function handleChange(intentKey, listId) {
    onChange({ ...routing, [intentKey]: listId })
  }

  return (
    <div className="space-y-3">
      {INTENT_ROUTING_DEFS.map(intent => (
        <div key={intent.key} className="bg-gray-50 border border-gray-200 rounded-xl p-3">
          <div className="flex items-center gap-1.5 mb-2">
            <span className="text-sm">{intent.icon}</span>
            <span className="text-xs font-semibold text-gray-700">{intent.label}</span>
          </div>
          <p className="text-[11px] text-gray-500 mb-2">{intent.hint}</p>
          <select
            value={routing[intent.key] || ''}
            onChange={e => handleChange(intent.key, e.target.value)}
            className="w-full bg-white border border-gray-300 text-gray-800 text-xs rounded-lg px-2.5 py-1.5 focus:outline-none focus:border-blue-500 cursor-pointer"
          >
            <option value="">— no list selected —</option>
            {Object.entries(grouped).map(([group, groupLists]) => (
              <optgroup key={group} label={group}>
                {groupLists.map(lst => (
                  <option key={lst.id} value={lst.id}>
                    {lst.name}{lst.task_count > 0 ? ` (${lst.task_count} open)` : ''}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </div>
      ))}
    </div>
  )
}

// ── Generic config field renderer ─────────────────────────────────────────────

function ConfigField({ field, value, onChange, clickUpData }) {
  const baseInput = "w-full bg-white border border-gray-300 text-gray-800 text-sm rounded-lg px-3 py-2 focus:outline-none focus:border-blue-500 placeholder-gray-700"

  return (
    <div>
      <label className="block text-xs text-gray-500 mb-1">{field.label}</label>

      {field.type === 'clickup_member' && (
        <ClickUpMemberField
          value={value}
          onChange={onChange}
          members={clickUpData?.members}
          loading={clickUpData?.loading}
          error={clickUpData?.error}
        />
      )}

      {field.type === 'clickup_list_routing' && (
        <ClickUpListRoutingField
          value={value}
          onChange={onChange}
          lists={clickUpData?.lists}
          loading={clickUpData?.loading}
          error={clickUpData?.error}
        />
      )}

      {field.type === 'select' && (
        <select
          value={value || field.options[0]}
          onChange={e => onChange(e.target.value)}
          className={baseInput + " cursor-pointer"}
        >
          {field.options.map(opt => (
            <option key={opt} value={opt}>{opt}</option>
          ))}
        </select>
      )}

      {field.type === 'checkbox' && (
        <div className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={!!value}
            onChange={e => onChange(e.target.checked)}
            className="rounded border-gray-600 bg-gray-100 accent-blue-500"
          />
          <span className="text-xs text-gray-600">Enabled</span>
        </div>
      )}

      {field.type === 'password' && (
        <input
          type="password"
          value={value || ''}
          onChange={e => onChange(e.target.value)}
          placeholder={field.placeholder || '••••••••'}
          className={baseInput + " font-mono"}
        />
      )}

      {(field.type === 'text' || field.type === 'number') && (
        <input
          type={field.type}
          value={value ?? ''}
          onChange={e => onChange(field.type === 'number' ? parseFloat(e.target.value) : e.target.value)}
          placeholder={field.placeholder || ''}
          min={field.min} max={field.max} step={field.step}
          className={baseInput}
        />
      )}

      {field.hint && !['clickup_member', 'clickup_list_routing'].includes(field.type) && (
        <p className="text-xs text-gray-700 mt-1">{field.hint}</p>
      )}
    </div>
  )
}

function ToolCard({ def, toolData, onChange, clickUpData }) {
  const [expanded, setExpanded] = useState(false)
  const enabled  = toolData?.enabled ?? false
  const config   = toolData?.config ?? {}

  // Does this card have any live-data fields?
  const hasLiveFields = def.fields.some(f =>
    f.type === 'clickup_member' || f.type === 'clickup_list_routing'
  )

  function handleToggle(e) {
    onChange({ ...toolData, enabled: e.target.checked })
    if (e.target.checked && !expanded) setExpanded(true)
  }

  function handleConfigChange(key, value) {
    onChange({ ...toolData, config: { ...config, [key]: value } })
  }

  return (
    <div className={`bg-white border rounded-2xl overflow-hidden transition-all ${
      enabled ? 'border-gray-300' : 'border-gray-200'
    }`}>
      {/* Card header */}
      <div
        className="flex items-center gap-3 px-4 py-3.5 cursor-pointer select-none"
        onClick={() => setExpanded(e => !e)}
      >
        <span className="text-xl">{def.icon}</span>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <span className={`text-sm font-semibold ${enabled ? 'text-gray-900' : 'text-gray-600'}`}>
              {def.name}
            </span>
            <Badge label={def.badge} color={def.badgeColor} />
          </div>
          <p className={`text-xs mt-0.5 leading-relaxed truncate ${enabled ? 'text-gray-500' : 'text-gray-600'}`}>
            {def.description}
          </p>
        </div>
        <div className="flex items-center gap-3 flex-shrink-0">
          <Toggle checked={enabled} onChange={handleToggle} />
          <span className={`text-gray-600 text-xs transition-transform ${expanded ? 'rotate-180' : ''}`}>▾</span>
        </div>
      </div>

      {/* Expanded config */}
      {expanded && (
        <div className={`border-t border-gray-200 px-4 py-4 space-y-4 transition-opacity ${
          enabled ? 'opacity-100' : 'opacity-40 pointer-events-none'
        }`}>
          {/* Live data loader — shown only for ClickUp card */}
          {hasLiveFields && (
            <div className="flex items-center justify-between bg-blue-50 border border-blue-200 rounded-xl px-3 py-2">
              <div className="text-xs text-blue-700">
                {clickUpData?.lists
                  ? `${clickUpData.lists.length} lists · ${clickUpData.members?.length ?? 0} members loaded`
                  : 'Load your ClickUp workspace to configure routing and assignee'
                }
              </div>
              <button
                onClick={e => { e.stopPropagation(); clickUpData?.load() }}
                disabled={clickUpData?.loading}
                className="text-[11px] font-medium bg-blue-600 hover:bg-blue-500 text-white px-3 py-1
                           rounded-lg disabled:opacity-50 transition-colors flex-shrink-0 ml-3"
              >
                {clickUpData?.loading ? 'Loading…' : clickUpData?.lists ? '↺ Reload' : 'Load from ClickUp'}
              </button>
            </div>
          )}

          {clickUpData?.error && hasLiveFields && (
            <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
              {clickUpData.error}
            </div>
          )}

          {def.fields.map(field => (
            <ConfigField
              key={field.key}
              field={field}
              value={config[field.key]}
              onChange={val => handleConfigChange(field.key, val)}
              clickUpData={clickUpData}
            />
          ))}
        </div>
      )}
    </div>
  )
}

// ── Pipeline flow diagram ─────────────────────────────────────────────────────

function PipelineFlow({ tools }) {
  const steps = [
    { label: 'Receive Message',  icon: '📥', always: true },
    { label: 'Classify Intent',  icon: '🧠', always: true },
    { label: 'Knowledge Base',   icon: '📚', toolKey: 'rag' },
    { label: 'ClickUp Query',    icon: '✅', toolKey: 'clickup' },
    { label: 'Slack History',    icon: '🔍', toolKey: 'slack_history' },
    { label: 'CRM Connectors',   icon: '🏢', toolKey: 'hubspot',  multiKey: ['hubspot', 'aloware', 'humblefax'] },
    { label: 'Generate Reply',   icon: '✨', always: true },
    { label: 'Post Response',    icon: '📤', always: true },
  ]

  return (
    <div className="bg-white border border-gray-200 rounded-2xl p-4 mb-4">
      <div className="text-xs font-semibold text-gray-500 uppercase tracking-wider mb-3">Bot Pipeline</div>
      <div className="flex items-center flex-wrap gap-1">
        {steps.map((step, i) => {
          const isActive = step.always
            || (step.toolKey && tools[step.toolKey]?.enabled)
            || (step.multiKey && step.multiKey.some(k => tools[k]?.enabled))
          return (
            <div key={step.label} className="flex items-center">
              <div className={`flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs border transition-all ${
                isActive
                  ? 'bg-blue-950 border-blue-200 text-blue-600'
                  : 'bg-gray-100 border-gray-300 text-gray-600'
              }`}>
                <span className="text-sm">{step.icon}</span>
                <span className="font-medium whitespace-nowrap">{step.label}</span>
              </div>
              {i < steps.length - 1 && (
                <span className={`text-xs mx-1 ${isActive ? 'text-gray-500' : 'text-gray-700'}`}>→</span>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function Tools() {
  const { activeTenantId } = useAuth()

  const [tools, setTools]     = useState({})
  const [loading, setLoading] = useState(true)
  const [saving, setSaving]   = useState(false)
  const [saved, setSaved]     = useState(false)
  const [error, setError]     = useState(null)

  // ClickUp live data (lists + members) — loaded on demand via the card button
  const clickUpData = useClickUpData(activeTenantId)

  const load = useCallback(async () => {
    if (!activeTenantId) return
    setLoading(true); setError(null)
    try {
      const r = await api.get(`/api/tools?tenant_id=${activeTenantId}`)
      setTools(r.data.tools || {})
    } catch (e) {
      setError(e.response?.data?.detail || 'Failed to load tools config')
    } finally {
      setLoading(false)
    }
  }, [activeTenantId])

  useEffect(() => { load() }, [load])

  async function save() {
    setSaving(true); setSaved(false); setError(null)
    try {
      // Build payload — only include tools that have been loaded
      const payload = {}
      for (const key of Object.keys(tools)) {
        payload[key] = tools[key]
      }
      await api.put(`/api/tools?tenant_id=${activeTenantId}`, payload)
      setSaved(true)
      setTimeout(() => setSaved(false), 3000)
      await load()
    } catch (e) {
      setError(e.response?.data?.detail || 'Save failed')
    } finally {
      setSaving(false)
    }
  }

  const enabledCount = Object.values(tools).filter(t => t?.enabled).length

  return (
    <Layout>
      <div className="h-full overflow-y-auto">
        <div className="max-w-3xl mx-auto px-5 py-6">

          {/* Page header */}
          <div className="flex items-center justify-between mb-5">
            <div>
              <h1 className="text-base font-bold text-gray-900">Tools</h1>
              <p className="text-xs text-gray-500 mt-0.5">
                Configure what the bot can access when processing a message
              </p>
            </div>
            <div className="flex items-center gap-2">
              {saved && (
                <span className="text-xs text-green-400 flex items-center gap-1">
                  <span>✓</span> Saved
                </span>
              )}
              <span className="text-xs text-gray-600 bg-gray-100 border border-gray-300 px-2.5 py-1 rounded-lg">
                {enabledCount} / {TOOL_DEFS.length} enabled
              </span>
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
            <div className="bg-red-50/50 border border-red-200 text-red-600 text-xs px-4 py-3 rounded-xl mb-4">
              {error}
            </div>
          )}

          {loading ? (
            <div className="space-y-3">
              {[1, 2, 3, 4].map(i => (
                <div key={i} className="bg-white border border-gray-200 rounded-2xl p-4 animate-pulse h-16" />
              ))}
            </div>
          ) : (
            <>
              {/* Pipeline visualization */}
              <PipelineFlow tools={tools} />

              {/* Core tools */}
              <div className="mb-3">
                <div className="text-xs font-semibold text-gray-600 uppercase tracking-wider mb-2 px-1">
                  Core Tools
                </div>
                <div className="space-y-2">
                  {TOOL_DEFS.filter(d => d.badge === 'Core').map(def => (
                    <ToolCard
                      key={def.key}
                      def={def}
                      toolData={tools[def.key]}
                      onChange={updated => setTools(t => ({ ...t, [def.key]: updated }))}
                      clickUpData={def.key === 'clickup' ? clickUpData : undefined}
                    />
                  ))}
                </div>
              </div>

              {/* Add-on tools */}
              <div>
                <div className="flex items-center gap-2 mb-2 px-1">
                  <div className="text-xs font-semibold text-gray-600 uppercase tracking-wider">
                    CRM Add-ons
                  </div>
                  <span className="text-[10px] text-gray-700 bg-gray-100 border border-gray-300 px-2 py-0.5 rounded-full">
                    Read-only · Never stored
                  </span>
                </div>
                <div className="space-y-2">
                  {TOOL_DEFS.filter(d => d.badge === 'Add-on').map(def => (
                    <ToolCard
                      key={def.key}
                      def={def}
                      toolData={tools[def.key]}
                      onChange={updated => setTools(t => ({ ...t, [def.key]: updated }))}
                      clickUpData={undefined}
                    />
                  ))}
                </div>
              </div>

              {/* Info note */}
              <div className="mt-5 bg-white border border-gray-200 rounded-xl p-4 flex gap-3">
                <span className="text-lg flex-shrink-0">ℹ️</span>
                <div className="text-xs text-gray-600 leading-relaxed">
                  CRM data is queried at answer-generation time and is <strong className="text-gray-500">never stored</strong> in the platform.
                  Each tool is isolated per client — enabling HubSpot for one tenant does not affect others.
                  API keys are encrypted at rest and never returned in API responses.
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </Layout>
  )
}
