import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const localTest = process.env.LUNATECH_LOCAL_TEST === '1'
const localCapability = process.env.LUNATECH_LOCAL_CAPABILITY || ''

export default defineConfig({
  plugins: [react()],
  define: localTest ? { 'import.meta.env.VITE_API_BASE': JSON.stringify('/api') } : {},
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        configure(proxy) {
          proxy.on('proxyReq', (proxyRequest, request) => {
            proxyRequest.removeHeader('X-Lunatech-Local-Test')
            if (localTest && localCapability.length >= 40
                && ['127.0.0.1', '::ffff:127.0.0.1'].includes(request.socket.remoteAddress)
                && request.headers.host === '127.0.0.1:5173'
                && (!request.headers.origin || request.headers.origin === 'http://127.0.0.1:5173')) {
              proxyRequest.setHeader('X-Lunatech-Local-Test', localCapability)
            }
          })
        },
      },
    },
  },
})
