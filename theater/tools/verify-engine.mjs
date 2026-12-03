import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { existsSync } from 'node:fs'
import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

const root = fileURLToPath(new URL('../', import.meta.url))
const work = path.join(root, '.work')
await mkdir(work, { recursive: true })
const temp = await mkdtemp(path.join(work, 'engine-test-'))
for (const key of ['TEMP', 'TMP', 'TMPDIR']) process.env[key] = temp
const { chromium } = await import('playwright-core')
const executablePath = [
  process.env.CHROME_PATH, 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'
].find(p => p && existsSync(p))
const modules = new Set(['/bundle.js', '/audio.js', '/export.js', '/cue-timing'])
const server = createServer(async (req, res) => {
  if (modules.has(req.url)) {
    const file = path.join(root, 'src', req.url.slice(1).replace(/\.js$/, '') + '.ts')
    const source = await readFile(file, 'utf8')
    res.setHeader('Content-Type', 'text/javascript')
    res.end(ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } }).outputText)
  } else {
    res.setHeader('Content-Type', 'text/html')
    res.end('<html><head><link rel="icon" href="data:,"></head><body><button>播放</button><canvas width="320" height="180"></canvas></body></html>')
  }
})
let context
try {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  context = await chromium.launchPersistentContext(path.join(temp, 'profile'), {
    executablePath, headless: true, downloadsPath: temp,
    args: ['--disable-breakpad', '--disable-component-update', '--disable-gpu']
  })
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()) })
  await page.goto('http://127.0.0.1:' + server.address().port)
  await page.evaluate(async () => {
    const { VoiceMixer } = await import('/audio.js')
    window.mixer = new VoiceMixer()
    document.querySelector('button').onclick = () => { window.unlocked = window.mixer.unlock() }
  })
  await page.click('button')
  const evidence = await page.evaluate(async () => {
    await window.unlocked
    const { loadFolder } = await import('/bundle.js')
    const { startRecording } = await import('/export.js')
    const ids = ['76561198000000001', '76561198000000002']
    function file(name, content) {
      const f = new File([content], name.split('/').pop())
      Object.defineProperty(f, 'webkitRelativePath', { value: '比赛/fixture/' + name })
      return f
    }
    function wave(hz, offset) {
      const rate = 24000
      const bytes = new Uint8Array(44 + rate * 2 * 8)
      const v = new DataView(bytes.buffer)
      for (const [at, word] of [[0, 'RIFF'], [8, 'WAVE'], [12, 'fmt '], [36, 'data']]) {
        for (let i = 0; i < word.length; i++) bytes[at + i] = word.charCodeAt(i)
      }
      for (const [at, val] of [[4, bytes.length - 8], [16, 16], [24, rate], [28, rate * 2], [40, bytes.length - 44]]) v.setUint32(at, val, true)
      for (const [at, val] of [[20, 1], [22, 1], [32, 2], [34, 16]]) v.setUint16(at, val, true)
      // The first half of this compact utterance differs from its second half.
      for (let i = 0; i < rate * 8; i++) {
        const sec = i / rate
        const f = sec >= offset && sec < offset + 3 ? (sec < offset + 1 ? hz / 2 : hz) : 180
        v.setInt16(44 + 2 * i, 8500 * Math.sin(2 * Math.PI * f * sec), true)
      }
      return bytes
    }
    const tracks = ids.map((steamid, i) => ({
      steamid, display_name: 'P' + i, wav_path: 'voice/' + steamid + '.wav',
      utterances: [{ utt_id: 'same', steamid, team: i ? 'CT' : 'T', round_num: 14, match_start_sec: 610,
        match_end_sec: 613, wav_start_sec: 2 + i, wav_end_sec: 5 + i }]
    }))
    const files = [
      file('match.json', JSON.stringify({ schema_version: '1.0', map_name: 'de_mirage', tickrate: 64, players: ids.map(steamid => ({ steamid })) })),
      file('rounds.json', '[{"round_num":14,"start_sec":600,"end_sec":620}]'),
      file('events.jsonl', ''), file('positions.jsonl', JSON.stringify({ sec: 610, round_num: 14, players: ids.map(steamid => ({ steamid, x: 0, y: 0, z: 0, yaw: 0 })) })),
      file('voice_manifest.json', JSON.stringify({ tracks })),
      ...tracks.map((t, i) => file(t.wav_path, wave(i ? 880 : 440, 2 + i)))
    ]
    const bundle = await loadFolder(files)
    const mixer = window.mixer
    mixer.setBundle(bundle)
    await mixer.prepare(14)
    const ctx = new AudioContext()
    await ctx.resume()
    const analyser = ctx.createAnalyser()
    analyser.fftSize = 8192
    analyser.smoothingTimeConstant = 0
    ctx.createMediaStreamSource(mixer.stream).connect(analyser)
    const wait = ms => new Promise(r => setTimeout(r, ms))
    async function spectrum(listen, time = 611.15, rate = 1) {
      mixer.sync(time, false, rate, 14, listen)
      mixer.sync(time, true, rate, 14, listen)
      await wait(290)
      const values = new Uint8Array(analyser.frequencyBinCount)
      analyser.getByteFrequencyData(values)
      return [180, 220, 440, 880].map(hz => {
        const k = Math.round(hz * analyser.fftSize / ctx.sampleRate)
        return Math.max(values[k - 1], values[k], values[k + 1])
      })
    }
    const alone = await spectrum(ids[0])
    const both = await spectrum('all')
    const ct = await spectrum('CT')
    const tStart = await spectrum('T', 610.05)
    const tDouble = await spectrum('T', 611.15, 2)
    const canvas = document.querySelector('canvas')
    const brush = canvas.getContext('2d')
    let seq = 0
    const timer = setInterval(() => {
      brush.fillStyle = seq++ % 2 ? '#eeb854' : '#74dada'
      brush.fillRect(0, 0, canvas.width, canvas.height)
    }, 25)
    const info = []
    for (let i = 0; i < 2; i++) {
      mixer.sync(611.15, false, 1, 14, 'all')
      const recording = startRecording(canvas, mixer.stream)
      mixer.sync(611.15, true, 1, 14, ids[i])
      await wait(1000)
      const blob = await recording.finish().catch(error => { throw new Error('录制第 ' + (i + 1) + ' 次，已绘制 ' + seq + ' 帧：' + error.message) })
      const decoded = await ctx.decodeAudioData(await blob.arrayBuffer())
      const samples = decoded.getChannelData(0)
      const crossing = []
      for (let p = Math.round(decoded.sampleRate * .25); p < Math.min(samples.length, decoded.sampleRate * .65); p++) {
        if (samples[p] > 0 && samples[p - 1] <= 0) crossing.push(p)
      }
      const measuredHz = decoded.sampleRate * (crossing.length - 1) / (crossing.at(-1) - crossing[0])
      info.push({ bytes: blob.size, hz: Math.round(measuredHz), track: mixer.stream.getAudioTracks()[0].readyState })
    }
    clearInterval(timer)
    mixer.dispose()
    await ctx.close()
    return { ids: bundle.frames[0].players.map(p => p.steamid), cueCount: bundle.cues.length, alone, both, ct, tStart, tDouble, info }
  })
  console.log(JSON.stringify(evidence, null, 2))
  assert.deepEqual(evidence.ids, ['76561198000000001', '76561198000000002'])
  assert.equal(evidence.cueCount, 2)
  assert.ok(evidence.alone[2] > 180 && evidence.alone[3] < 70)
  assert.ok(evidence.both[2] > 180 && evidence.both[3] > 180)
  assert.ok(evidence.ct[2] < 70 && evidence.ct[3] > 180)
  assert.ok(evidence.tStart[1] > 180 && evidence.tStart[0] < 70)
  assert.ok(evidence.tDouble[3] > 180 && evidence.tDouble[2] < 70)
  for (const [i, clip] of evidence.info.entries()) {
    assert.ok(clip.bytes > 1500 && Math.abs(clip.hz - (i ? 880 : 440)) < 10)
    assert.equal(clip.track, 'live')
  }
  assert.deepEqual(errors, [])
} finally {
  await context?.close()
  server.close()
  if (path.dirname(temp) === work && path.basename(temp).startsWith('engine-test-')) {
    await rm(temp, { recursive: true, force: true, maxRetries: 3, retryDelay: 500 })
  }
}
