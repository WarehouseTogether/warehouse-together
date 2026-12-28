import fs from 'node:fs'
import path from 'node:path'
import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tsconfigPaths from 'vite-tsconfig-paths'

function zplRendererAsset(): Plugin {
  let outputRoot = ''
  return {
    name: 'zpl-renderer-static-asset',
    configResolved(config) {
      outputRoot = path.resolve(config.root, config.build.outDir)
    },
    configureServer(server) {
      const zplRendererPath = path.resolve(process.cwd(), 'node_modules/zpl-renderer-js/dist/index.umd.js')

      server.middlewares.use('/vendor/zpl-renderer-js/index.umd.js', (req, res, next) => {
        if (req.method !== 'GET' && req.method !== 'HEAD') {
          next()
          return
        }

        res.setHeader('Content-Type', 'application/javascript; charset=utf-8')
        fs.createReadStream(zplRendererPath).on('error', next).pipe(res)
      })
    },
    closeBundle() {
      const zplRendererPath = path.resolve(process.cwd(), 'node_modules/zpl-renderer-js/dist/index.umd.js')
      const outputDir = path.join(outputRoot, 'vendor/zpl-renderer-js')

      fs.mkdirSync(outputDir, { recursive: true })
      fs.copyFileSync(zplRendererPath, path.join(outputDir, 'index.umd.js'))
    },
  }
}

// Release builds write into Flask's static directory. Validation builds override
// outDir so checking a build cannot replace the UI of a running local server.
export default defineConfig(({ mode }) => ({
  plugins: [
    react(),
    tsconfigPaths(),
    zplRendererAsset(),
    {
      name: 'page-designer-source',
      generateBundle() {
        for (const file of [
          'components/core/StatusBadge.tsx',
          'modules/DynamicTable.tsx',
          'lib/formLayout.ts',
          'modules/DynamicForm.tsx',
          'modules/DashboardPage.tsx',
          'modules/ReportPage.tsx',
          'modules/LabelPage.tsx',
          'modules/WaveOrderSelection.tsx',
          'modules/ProcessFlowViewer.tsx',
          'modules/PackingBench.tsx',
          'modules/InboundSchedulePage.tsx',
          'modules/RecordPage.tsx',
          'modules/TimelinePage.tsx',
          'modules/MatrixPage.tsx',
          'modules/AgentPage.tsx',
          'components/PageParameterBar.tsx',
          'modules/WorkbenchPage.tsx',
          'modules/InspectionPage.tsx',
          'modules/Warehouse3DPage.tsx',
          'modules/BuiltInScreen.tsx',
          'lib/workbenchConfig.ts',
          'modules/editor/labelLayout.ts',
        ]) {
          this.emitFile({
            type: 'asset',
            fileName: 'designer/' + path.basename(file) + '.txt',
            source: fs.readFileSync(path.resolve('src', file)),
          })
        }
      },
    },
  ],
  root: '.',
  base: '',
  build: {
    outDir: '../Web/static/neo',
    emptyOutDir: true,
    assetsDir: 'assets',
    sourcemap: mode !== 'production',
    rollupOptions: {
      output: {
        // Stable filenames so the Flask template can reference them without hash
        entryFileNames: 'assets/index.js',
        chunkFileNames: 'assets/chunk-[name]-[hash].js',
        assetFileNames: assetInfo => {
          if (assetInfo.name && assetInfo.name.endsWith('.css')) {
            return 'assets/index.css'
          }
          return 'assets/[name][extname]'
        },
        manualChunks(id) {
          if (id.includes('/react/') || id.includes('/react-dom/') || id.includes('/scheduler/')) {
            return 'vendor'
          }

          if (!id.includes('node_modules')) {
            return undefined
          }

          if (
            id.includes('/react-markdown/') ||
            id.includes('/remark-') ||
            id.includes('/rehype-') ||
            id.includes('/mdast-') ||
            id.includes('/micromark/') ||
            id.includes('/unified/') ||
            id.includes('/unist-')
          ) {
            return 'markdown'
          }

          if (
            id.includes('/socket.io-client/') ||
            id.includes('/engine.io-client/') ||
            id.includes('/socket.io-parser/') ||
            id.includes('/engine.io-parser/')
          ) {
            return 'socket'
          }

          if (id.includes('/framer-motion/')) {
            return 'motion'
          }

          if (id.includes('/@tanstack/')) {
            return 'tanstack'
          }

          if (id.includes('/reactflow/') || id.includes('/@reactflow/')) {
            return 'reactflow'
          }

          if (id.includes('/qrcode.react/') || id.includes('/jsbarcode/')) {
            return 'label-utils'
          }

          return undefined
        },
      },
    },
  },
  server: {
    port: 5173,
    strictPort: true,
    host: '127.0.0.1',
    fs: {
      allow: ['..'],
    },
    proxy: {
      // Proxy API calls to Flask during development (Flask runs on 5002)
      '/api': { target: 'http://127.0.0.1:5002', changeOrigin: true },
      '/gui': { target: 'http://127.0.0.1:5002', changeOrigin: true },
      '/handset': { target: 'http://127.0.0.1:5002', changeOrigin: true },
      '/pages': { target: 'http://127.0.0.1:5002', changeOrigin: true },
      '/wave_management': { target: 'http://127.0.0.1:5002', changeOrigin: true },
      '/scheduler': { target: 'http://127.0.0.1:5002', changeOrigin: true },
      '/autocomplete': { target: 'http://127.0.0.1:5002', changeOrigin: true },
      '/api-keys': { target: 'http://127.0.0.1:5002', changeOrigin: true },
    },
    cors: true,
  },
}))
