import { defineConfig } from 'vite'

export default defineConfig({
  build: {
    rollupOptions: {
      input: { theater: 'index.html', cutaway: 'cutaway.html' }
    }
  }
})
