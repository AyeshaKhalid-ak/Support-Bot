import { Link, useNavigate, useLocation } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'

const NAV_ITEMS = [
  { to: '/',         label: 'Dashboard', icon: '📊' },
  { to: '/channels', label: 'Channels',  icon: '🔌' },
  { to: '/tools',    label: 'Tools',     icon: '🛠️' },
]

const ADMIN_NAV_ITEMS = [
  { to: '/admin/clients', label: 'Clients', icon: '🏢' },
]

export default function Layout({ children }) {
  const { user, logout, activeTenantId, switchTenant, isCbsAdmin } = useAuth()
  const navigate  = useNavigate()
  const location  = useLocation()

  function handleLogout() {
    logout()
    navigate('/login')
  }

  const tenantIds = user?.tenant_ids || []

  return (
    <div className="min-h-screen bg-gray-50 flex flex-col">

      {/* ── Top nav ─────────────────────────────────────────────────────────── */}
      <header className="bg-white border-b border-gray-200 px-4 h-12 flex items-center justify-between flex-shrink-0 z-10">

        {/* Left: brand + client switcher */}
        <div className="flex items-center gap-4">
          <Link to="/" className="flex items-center gap-2 hover:opacity-80 transition-opacity">
            <span className="text-base">🤖</span>
            <span className="text-sm font-semibold text-gray-900">Ai support Bot</span>
          </Link>

          {/* Client switcher — CBS admins with multiple tenants */}
          {isCbsAdmin && tenantIds.length > 1 && (
            <select
              value={activeTenantId || ''}
              onChange={e => switchTenant(e.target.value)}
              className="bg-gray-100 border border-gray-300 text-gray-700 text-xs rounded-lg px-2.5 py-1
                         focus:outline-none focus:border-blue-500 cursor-pointer"
            >
              {tenantIds.map(id => (
                <option key={id} value={id}>{id}</option>
              ))}
            </select>
          )}

          {/* Active tenant label (single client) */}
          {activeTenantId && tenantIds.length <= 1 && (
            <span className="text-xs text-gray-600 bg-gray-100 border border-gray-300 px-2.5 py-1 rounded-lg hidden sm:block">
              {activeTenantId}
            </span>
          )}
        </div>

        {/* Center: main nav */}
        <nav className="hidden md:flex items-center gap-1">
          {NAV_ITEMS.map(item => (
            <Link
              key={item.to}
              to={item.to}
              className={`flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg border transition-colors ${
                location.pathname === item.to
                  ? 'bg-blue-50 border-blue-200 text-blue-600'
                  : 'border-transparent text-gray-500 hover:text-gray-700 hover:bg-gray-100'
              }`}
            >
              <span>{item.icon}</span>
              {item.label}
            </Link>
          ))}

          {isCbsAdmin && ADMIN_NAV_ITEMS.map(item => (
            <Link
              key={item.to}
              to={item.to}
              className={`flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg border transition-colors ${
                location.pathname.startsWith('/admin')
                  ? 'bg-blue-50 border-blue-200 text-blue-600'
                  : 'border-transparent text-gray-500 hover:text-gray-700 hover:bg-gray-100'
              }`}
            >
              <span>{item.icon}</span>
              {item.label}
            </Link>
          ))}
        </nav>

        {/* Right: user + logout */}
        <div className="flex items-center gap-2">
          <span className="text-xs text-gray-600 hidden sm:block">{user?.name || user?.email}</span>
          <button
            onClick={handleLogout}
            className="text-xs text-gray-500 hover:text-gray-700 border border-gray-300 hover:border-gray-400
                       px-2.5 py-1.5 rounded-lg transition-colors"
          >
            Logout
          </button>
        </div>
      </header>

      {/* ── Mobile nav ─────────────────────────────────────────────────────── */}
      <nav className="md:hidden bg-white border-b border-gray-200 flex px-3 gap-0.5 overflow-x-auto flex-shrink-0">
        {[...NAV_ITEMS, ...(isCbsAdmin ? ADMIN_NAV_ITEMS : [])].map(item => (
          <Link
            key={item.to}
            to={item.to}
            className={`flex items-center gap-1.5 text-xs px-3 py-2.5 border-b-2 whitespace-nowrap transition-colors ${
              (item.to === '/' ? location.pathname === '/' : location.pathname.startsWith(item.to))
                ? 'text-blue-600 border-blue-500'
                : 'text-gray-500 border-transparent hover:text-gray-600'
            }`}
          >
            <span>{item.icon}</span>
            {item.label}
          </Link>
        ))}
      </nav>

      {/* ── Page content ────────────────────────────────────────────────────── */}
      <main className="flex-1 overflow-hidden">
        {children}
      </main>
    </div>
  )
}
