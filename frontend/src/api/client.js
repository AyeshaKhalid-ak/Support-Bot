import axios from 'axios'

/**
 * Axios instance for all API calls.
 *
 * VITE_API_URL should be set to the API Gateway URL in production.
 * In dev, Vite's proxy forwards /api → http://localhost:8000.
 */
const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '',
  headers: { 'Content-Type': 'application/json' },
  timeout: 30_000,
})

// Attach JWT on every request
api.interceptors.request.use(config => {
  const token = localStorage.getItem('asaar_token')
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

// Auto-logout on 401 (token expired or invalid)
api.interceptors.response.use(
  res => res,
  err => {
    if (err.response?.status === 401) {
      localStorage.removeItem('asaar_token')
      localStorage.removeItem('asaar_user')
      window.location.replace('/login')
    }
    return Promise.reject(err)
  },
)

export default api
