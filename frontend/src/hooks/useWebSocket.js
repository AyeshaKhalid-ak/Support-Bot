/**
 * useWebSocket — persistent WebSocket connection with auto-reconnect.
 *
 * Usage:
 *   const { lastMessage, readyState } = useWebSocket(tenantId, token, onMessage)
 *
 * - Reconnects with exponential back-off (1s → 2s → 4s … max 30s)
 * - Stops reconnecting if the component unmounts
 * - onMessage(event) fires for every server message
 */
import { useEffect, useRef, useCallback } from 'react'

const MAX_BACKOFF = 30_000

export function useWebSocket(tenantId, token, onMessage) {
  const wsRef = useRef(null)
  const backoffRef = useRef(1000)
  const mountedRef = useRef(true)
  const onMessageRef = useRef(onMessage)
  onMessageRef.current = onMessage   // always call latest version

  const connect = useCallback(() => {
    if (!tenantId || !token || !mountedRef.current) return

    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
    const host  = window.location.host
    const url   = `${proto}://${host}/api/ws/${tenantId}?token=${encodeURIComponent(token)}`

    const ws = new WebSocket(url)
    wsRef.current = ws

    ws.onopen = () => {
      backoffRef.current = 1000   // reset back-off on success
    }

    ws.onmessage = (evt) => {
      try {
        const data = JSON.parse(evt.data)
        if (data.type !== 'ping') onMessageRef.current?.(data)
      } catch { /* ignore malformed messages */ }
    }

    ws.onclose = () => {
      if (!mountedRef.current) return
      const delay = backoffRef.current
      backoffRef.current = Math.min(delay * 2, MAX_BACKOFF)
      setTimeout(connect, delay)
    }

    ws.onerror = () => {
      ws.close()
    }
  }, [tenantId, token])

  useEffect(() => {
    mountedRef.current = true
    connect()
    return () => {
      mountedRef.current = false
      wsRef.current?.close()
    }
  }, [connect])
}
