import { fileURLToPath } from 'node:url'

import { defineConfig } from 'vitest/config'

export default defineConfig({
  root: fileURLToPath(new URL('..', import.meta.url)),
  resolve: {
    alias: {
      react: fileURLToPath(new URL('node_modules/react', import.meta.url)),
      'react-dom': fileURLToPath(new URL('node_modules/react-dom', import.meta.url)),
      'reactflow/dist/style.css': fileURLToPath(new URL('node_modules/reactflow/dist/style.css', import.meta.url)),
      reactflow: fileURLToPath(new URL('node_modules/reactflow/dist/esm/index.mjs', import.meta.url)),
    },
  },
  test: {
    environment: 'jsdom',
    include: ['tests/frontend/**/*.test.{ts,tsx}'],
    passWithNoTests: false,
    restoreMocks: true,
  },
})
