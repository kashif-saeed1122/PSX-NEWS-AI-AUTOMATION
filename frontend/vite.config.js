import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Allow public tunnel URLs (cloudflared quick tunnel / ngrok) for remote testing
    allowedHosts: ['.trycloudflare.com', '.ngrok-free.app', '.lhr.life', '.pinggy.link'],
    proxy: {
      '/auth':          'http://localhost:8000',
      '/data':          'http://localhost:8000',
      '/pipeline':      'http://localhost:8000',
      '/analysis':      'http://localhost:8000',
      '/stocks':        'http://localhost:8000',
      '/posts':         'http://localhost:8000',
      '/subscriptions': 'http://localhost:8000',
      '/payments':      'http://localhost:8000',
      '/admin':         'http://localhost:8000',
      '/runs':          'http://localhost:8000',
      '/best-picks':    'http://localhost:8000',
      '/favorites':     'http://localhost:8000',
      '/shariah':       'http://localhost:8000',
    }
  }
})
