import { useState, useEffect, useCallback } from 'react'
import Layout from '../components/Layout'
import { useAuth } from '../context/AuthContext'
import api from '../api/client'

function TenantCard({ tenant, onSelect }) {
  return (
    <div className="bg-white border border-gray-200 rounded-xl p-4 hover:border-gray-300 transition-colors">
      <div className="flex items-start justify-between mb-3">
        <div>
          <div className="text-sm font-semibold text-gray-900">{tenant.name || tenant.tenant_id}</div>
          <div className="text-xs text-gray-600 mt-0.5">{tenant.tenant_id}</div>
        </div>
        <span className={`text-xs px-2 py-0.5 rounded-full border ${
          tenant.bot_enabled !== false
            ? 'bg-green-950 text-green-400 border-green-900'
            : 'bg-red-50 text-red-600 border-red-200'
        }`}>
          {tenant.bot_enabled !== false ? 'Bot ON' : 'Bot OFF'}
        </span>
      </div>
      <div className="text-xs text-gray-600 mb-3 space-y-1">
        <div>Slack workspace: <span className="text-gray-500">{tenant.slack_team_id || '—'}</span></div>
        <div>ClickUp space: <span className="text-gray-500">{tenant.clickup_space_id || '—'}</span></div>
        <div>Channels: <span className="text-gray-500">{(tenant.monitored_channels || []).length} monitored</span></div>
      </div>
      <button
        onClick={() => onSelect(tenant.tenant_id)}
        className="w-full text-xs bg-gray-100 hover:bg-gray-200 border border-gray-300
                   text-gray-600 px-3 py-1.5 rounded-lg transition-colors"
      >
        Switch to this client
      </button>
    </div>
  )
}

function AddTenantModal({ onClose, onCreated }) {
  const [form, setForm] = useState({
    tenant_id: '', name: '',
    slack_secret_name: '', clickup_secret_name: '',
    clickup_space_id: '', monitored_channels: '',
  })
  const [saving, setSaving] = useState(false)
  const [error, setError]   = useState(null)

  async function submit(e) {
    e.preventDefault()
    setSaving(true); setError(null)
    try {
      const payload = {
        ...form,
        monitored_channels: form.monitored_channels
          .split(',').map(s => s.trim()).filter(Boolean)
          .map(id => ({ id, name: id })),
      }
      await api.post('/api/admin/tenants', payload)
      onCreated()
      onClose()
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to create tenant')
    } finally {
      setSaving(false)
    }
  }

  const field = (key, label, placeholder, type = 'text') => (
    <div>
      <label className="block text-xs text-gray-500 mb-1">{label}</label>
      <input
        type={type} required={['tenant_id', 'name'].includes(key)}
        value={form[key]}
        onChange={e => setForm(f => ({ ...f, [key]: e.target.value }))}
        placeholder={placeholder}
        className="w-full bg-white border border-gray-300 text-gray-800 text-sm rounded-lg
                   px-3 py-2 focus:outline-none focus:border-blue-500 placeholder-gray-700"
      />
    </div>
  )

  return (
    <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4">
      <div className="bg-white border border-gray-200 rounded-2xl w-full max-w-md shadow-2xl">
        <div className="flex items-center justify-between px-5 py-4 border-b border-gray-200">
          <h2 className="text-sm font-semibold text-gray-900">Add New Client</h2>
          <button onClick={onClose} className="text-gray-600 hover:text-gray-600 text-lg leading-none">✕</button>
        </div>
        <form onSubmit={submit} className="p-5 space-y-3">
          {field('tenant_id', 'Client ID *', 'e.g. acme-medical')}
          {field('name', 'Display Name *', 'e.g. Acme Medical')}
          {field('slack_secret_name', 'Slack Secret (Secrets Manager)', 'e.g. asaar/acme-medical/slack')}
          {field('clickup_secret_name', 'ClickUp Secret (Secrets Manager)', 'e.g. asaar/acme-medical/clickup')}
          {field('clickup_space_id', 'ClickUp Space ID', 'e.g. 90182186617')}
          <div>
            <label className="block text-xs text-gray-500 mb-1">Monitored Channel IDs (comma-separated)</label>
            <input
              value={form.monitored_channels}
              onChange={e => setForm(f => ({ ...f, monitored_channels: e.target.value }))}
              placeholder="C095S3QUDM1, C07U56CGA4W"
              className="w-full bg-white border border-gray-300 text-gray-800 text-sm rounded-lg
                         px-3 py-2 focus:outline-none focus:border-blue-500 placeholder-gray-700"
            />
            <p className="text-xs text-gray-700 mt-1">IDs only — names can be added later</p>
          </div>

          {error && (
            <div className="bg-red-50/50 border border-red-200 text-red-600 text-xs px-3 py-2 rounded-lg">{error}</div>
          )}

          <div className="flex gap-2 pt-1">
            <button type="button" onClick={onClose}
              className="flex-1 text-xs bg-gray-100 border border-gray-300 text-gray-600
                         hover:bg-gray-200 py-2 rounded-lg transition-colors">
              Cancel
            </button>
            <button type="submit" disabled={saving}
              className="flex-1 text-xs bg-blue-600 hover:bg-blue-500 text-white py-2 rounded-lg
                         transition-colors disabled:opacity-40">
              {saving ? 'Creating…' : 'Create Client'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

export default function AdminClients() {
  const { switchTenant } = useAuth()
  const [tenants, setTenants]     = useState([])
  const [loading, setLoading]     = useState(true)
  const [showModal, setShowModal] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const r = await api.get('/api/admin/tenants')
      setTenants(r.data.tenants || [])
    } catch (e) {
      console.error('Admin tenants error:', e)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  function handleSelect(tenantId) {
    switchTenant(tenantId)
    window.location.href = '/'
  }

  return (
    <Layout>
      <div className="h-full overflow-y-auto p-5">
        {/* Header */}
        <div className="flex items-center justify-between mb-5">
          <div>
            <h1 className="text-base font-bold text-gray-900">Client Accounts</h1>
            <p className="text-xs text-gray-600 mt-0.5">
              {loading ? 'Loading…' : `${tenants.length} client${tenants.length !== 1 ? 's' : ''} configured`}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button onClick={load} disabled={loading}
              className="text-xs bg-gray-100 border border-gray-300 text-gray-600 hover:bg-gray-200
                         px-3 py-1.5 rounded-lg disabled:opacity-40 transition-colors">
              {loading ? '↻ Loading' : '↻ Refresh'}
            </button>
            <button onClick={() => setShowModal(true)}
              className="text-xs bg-blue-600 hover:bg-blue-500 text-white px-3 py-1.5 rounded-lg transition-colors">
              + Add Client
            </button>
          </div>
        </div>

        {/* Grid */}
        {loading ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {[...Array(3)].map((_, i) => (
              <div key={i} className="bg-white border border-gray-200 rounded-xl p-4 animate-pulse h-40" />
            ))}
          </div>
        ) : tenants.length === 0 ? (
          <div className="text-center py-20 text-gray-600">
            <div className="text-3xl mb-3">🏢</div>
            <div className="text-sm mb-1">No clients yet</div>
            <div className="text-xs">Click "+ Add Client" to onboard your first client.</div>
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {tenants.map(t => (
              <TenantCard key={t.tenant_id} tenant={t} onSelect={handleSelect} />
            ))}
          </div>
        )}
      </div>

      {showModal && (
        <AddTenantModal
          onClose={() => setShowModal(false)}
          onCreated={load}
        />
      )}
    </Layout>
  )
}
