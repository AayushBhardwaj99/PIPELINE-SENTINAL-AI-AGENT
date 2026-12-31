import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { fileURLToPath } from 'node:url'

export default defineConfig(({ mode }) => {
  // Only expose the public endpoint from the project root. Never serve the root.
  const root = fileURLToPath(new URL('..', import.meta.url))
  const env = loadEnv(mode, root, ['VITE_API_BASE_URL', 'FRONTEND_PORT'])
  return {
    plugins: [react(), tailwindcss()],
    envDir: false,
    define: {
      'import.meta.env.VITE_API_BASE_URL': JSON.stringify(
        env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1',
      ),
    },
    server: {
      port: Number(env.FRONTEND_PORT || 5173),
      strictPort: true,
      watch: { usePolling: process.env.VITE_USE_POLLING === 'true' },
    },
  }
})
