import { readdir } from 'node:fs/promises'
import { createServer } from 'vite'

const server = await createServer({
  configFile: false,
  server: {middlewareMode: true, hmr: false, watch: null},
  optimizeDeps: {noDiscovery: true}
})
try {
  const files = (await readdir(new URL('../tests/', import.meta.url))).filter(s => s.endsWith('.test.ts')).sort()
  if (!files.length) throw new Error('找不到前端单测')
  for (const file of files) await server.ssrLoadModule('/tests/' + file)
} finally {
  await server.close()
}
