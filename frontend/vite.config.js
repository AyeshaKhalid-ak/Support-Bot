import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(() => {
  // VITE_API_PROXY_TARGET is set by Docker Compose to http://platform-api:8000
  // (container-to-container networking). Outside Docker it stays localhost:8000.
  const proxyTarget = process.env.VITE_API_PROXY_TARGET || 'http://localhost:8000'

  return {
    plugins: [react()],
    server: {
      port: 5173,
      host: '0.0.0.0',   // required so Docker exposes the port
      // Polling required for HMR to work across Docker volume mounts on Windows
      watch: {
        usePolling: true,
        interval: 500,
      },
      proxy: {
        '/api': {
          target: proxyTarget,
          changeOrigin: true,
        },
      },
    },
    build: {
      outDir: 'dist',
    },
  }
})
