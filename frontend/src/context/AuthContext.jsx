import { createContext, useContext, useState, useEffect } from 'react'
import api from '../api/client'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser]               = useState(null)
  const [loading, setLoading]         = useState(true)
  const [activeTenantId, setActiveTenantId] = useState(null)

  // Rehydrate from localStorage on mount
  useEffect(() => {
    const stored = localStorage.getItem('asaar_user')
    if (stored) {
      try {
        const u = JSON.parse(stored)
        setUser(u)
        setActiveTenantId(
          localStorage.getItem('asaar_active_tenant') || u.tenant_ids?.[0] || null
        )
      } catch {
        localStorage.removeItem('asaar_user')
      }
    }
    setLoading(false)
  }, [])

  // Persist active tenant selection across refreshes
  function switchTenant(id) {
    setActiveTenantId(id)
    localStorage.setItem('asaar_active_tenant', id)
  }

  async function login(email, password) {
    const res = await api.post('/api/auth/login', { email, password })
    const { access_token, user: u } = res.data
    localStorage.setItem('asaar_token', access_token)
    localStorage.setItem('asaar_user', JSON.stringify(u))
    setUser(u)
    const defaultTenant = u.tenant_ids?.[0] || null
    switchTenant(defaultTenant)
    return u
  }

  function logout() {
    localStorage.removeItem('asaar_token')
    localStorage.removeItem('asaar_user')
    localStorage.removeItem('asaar_active_tenant')
    setUser(null)
    setActiveTenantId(null)
  }

  return (
    <AuthContext.Provider value={{
      user, loading,
      activeTenantId, switchTenant,
      login, logout,
      isCbsAdmin: user?.role === 'cbs_admin',
    }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within AuthProvider')
  return ctx
}
