import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 开发时把接口与协同服务代理到本地后端
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/collab': { target: 'ws://127.0.0.1:8001', ws: true },
    },
  },
  build: { chunkSizeWarningLimit: 1500 },
})
