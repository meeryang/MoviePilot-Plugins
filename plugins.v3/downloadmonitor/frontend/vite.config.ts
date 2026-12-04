import { fileURLToPath } from 'node:url'

import vue from '@vitejs/plugin-vue'
import federation from '@originjs/vite-plugin-federation'
import { defineConfig, type Plugin } from 'vite'

/** 清理联邦产物里多余的 vuetify 共享 CSS（宿主已提供样式）。 */
function cleanFederationAssets(): Plugin {
  return {
    name: 'clean-federation-assets',
    enforce: 'post',
    generateBundle(_options, bundle) {
      for (const fileName of Object.keys(bundle)) {
        if (
          fileName.startsWith('assets/__federation_shared_') ||
          fileName.startsWith('assets/__federation_shared_vuetify/')
        ) {
          delete bundle[fileName]
        }
      }
    },
  }
}

export default defineConfig({
  plugins: [
    vue(),
    federation({
      name: 'DownloadMonitor',
      filename: 'remoteEntry.js',
      exposes: {
        './Page': './src/components/Page.vue',
        './Config': './src/components/Config.vue',
        // 首页仪表盘（dashboard chunk 的 ue() 调 se(pluginId,'Dashboard')）需要它，
        // 缺了就会在首页卡片显示「组件加载错误」。
        './Dashboard': './src/components/Dashboard.vue',
      },
      shared: {
        vue: { requiredVersion: false, generate: false },
        vuetify: { requiredVersion: false, generate: false },
        'vuetify/styles': { requiredVersion: false, generate: false },
      },
    }),
    cleanFederationAssets(),
  ],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
    dedupe: ['vue', 'vuetify'],
  },
  build: {
    target: 'esnext',
    minify: false,
    cssCodeSplit: true,
    outDir: 'dist',
    emptyOutDir: true,
    rollupOptions: {
      input: 'src/main.ts',
      output: {
        // 文件名固定（不带 hash）：MP 前端可能缓存 remoteEntry 里的 chunk 映射，
        // 一旦 hash 变化就会请求旧文件 404，表现为「组件加载错误」。
        chunkFileNames: 'assets/[name].js',
        entryFileNames: 'assets/[name].js',
        assetFileNames: 'assets/[name].[ext]',
      },
    },
  },
})