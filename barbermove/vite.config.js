import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'
import { readFileSync } from 'node:fs'

// Aviso de atualização (AvisoAtualizacao.jsx): cada build tem um id próprio; versao_importante
// (atualizacao.json) só sobe quando a mudança merece o aviso "ATUALIZAR AGORA".
const VERSAO_APP = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
const VERSAO_IMPORTANTE = Number(JSON.parse(readFileSync(new URL('./atualizacao.json', import.meta.url), 'utf-8')).versao_importante) || 0

const versaoAppPlugin = () => ({
  name: 'barbermove-versao-app',
  generateBundle() {
    this.emitFile({
      type: 'asset',
      fileName: 'versao-app.json',
      source: JSON.stringify({ versao: VERSAO_APP, versao_importante: VERSAO_IMPORTANTE, gerado_em: new Date().toISOString() }),
    })
  },
})

export default defineConfig({
  define: {
    __VERSAO_APP__: JSON.stringify(VERSAO_APP),
    __VERSAO_IMPORTANTE__: JSON.stringify(VERSAO_IMPORTANTE),
  },
  base: './',
  server: {
    port: 5173,
    host: '0.0.0.0',
    allowedHosts: true,
    proxy: {
      '/proxy': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        secure: false,
        ws: true,
        rewrite: (path) => path.replace(/^\/proxy/, '')
      }
    }
  },
  optimizeDeps: {
    exclude: [
      'react-native',
      '@expo/vector-icons',
      '@react-native-firebase/messaging',
      '@react-native-firebase/app',
      '@react-native/assets-registry'
    ]
  },
  resolve: {
    alias: {
      'react-native': '/src/shims/react-native.js',
      '@expo/vector-icons': '/src/shims/expo-vector-icons.js',
      '@react-native-firebase/messaging': '/src/shims/rn-firebase-messaging.js',
      '@react-native-firebase/app': '/src/shims/rn-firebase-app.js',
      '@react-native/assets-registry': '/src/shims/rn-assets-registry.js'
    }
  },
  plugins: [
    react(),
    versaoAppPlugin(),
    // O app nao usa mais service worker (o main.jsx ja desregistra qualquer SW
    // e limpa os caches no load). O SW antigo servia o index.html da SPA pra
    // rotas do backend como /admin -> tela preta. selfDestroying gera um sw.js
    // que se desinstala sozinho, limpando o SW velho de quem ja tinha o PWA.
    VitePWA({
      selfDestroying: true,
      registerType: 'autoUpdate',
      includeAssets: ['favicon.ico', 'apple-touch-icon.png', 'masked-icon.svg'],
      manifest: {
        name: 'BarberMove - Seu Barbeiro a um Toque',
        short_name: 'BarberMove',
        description: 'Conecte-se com barbeiros profissionais ou ofereça seus serviços',
        theme_color: '#1f2937',
        background_color: '#111827',
        display: 'standalone',
        orientation: 'portrait',
        scope: '/',
        start_url: '/',
        icons: [
          {
            src: 'pwa-192x192.png',
            sizes: '192x192',
            type: 'image/png'
          },
          {
            src: 'pwa-512x512.png',
            sizes: '512x512',
            type: 'image/png',
            purpose: 'any maskable'
          }
        ]
      }
    })
  ]
})
