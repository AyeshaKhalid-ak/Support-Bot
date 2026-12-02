import { Routes, Route, Navigate } from 'react-router-dom'
import { useAuth } from './context/AuthContext'
import Login           from './pages/Login'
import Dashboard       from './pages/Dashboard'
import Channels        from './pages/Channels'
import Tools           from './pages/Tools'
import AdminClients    from './pages/AdminClients'
function Spinner() {
  return (
    <div className="min-h-screen bg-gray-50 flex items-center justify-center">
      <span className="text-gray-600 text-sm animate-pulse">Loading…</span>
    </div>
  )
}

function PrivateRoute({ children, adminOnly = false }) {
  const { user, loading } = useAuth()
  if (loading) return <Spinner />
  if (!user)   return <Navigate to="/login" replace />
  if (adminOnly && user.role !== 'cbs_admin') return <Navigate to="/" replace />
  return children
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/" element={
        <PrivateRoute><Dashboard /></PrivateRoute>
      } />
      <Route path="/channels" element={
        <PrivateRoute><Channels /></PrivateRoute>
      } />
      <Route path="/tools" element={
        <PrivateRoute><Tools /></PrivateRoute>
      } />
      <Route path="/admin/clients" element={
        <PrivateRoute adminOnly><AdminClients /></PrivateRoute>
      } />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
