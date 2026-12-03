import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { existsSync } from 'node:fs'
import fs from 'node:fs/promises'
import { createServer } from 'node:http'
import path from 'node:path'
import { Readable } from 'node:stream'
import { pipeline } from 'node:stream/promises'
import { fileURLToPath } from 'node:url'
import { parseArgs } from 'node:util'

const root = fileURLToPath(new URL('../', import.meta.url))
const dist = path.join(root, 'dist')
const work = path.join(root, '.work')
const fps = 60
const help = `node tools/render-cutaway.mjs --bundle <文件夹> --round <回合> --start <比赛秒> --end <比赛秒> --focus-steamid <SteamID> --mode fullscreen|pip|replay [--speed 1.5] --out <文件.mp4>

请先运行 npm run build。从 start 起，每帧推进 speed/60 比赛秒，直到 end（不含）。默认 speed 为 1。
fullscreen 和 replay 默认 1280×720，pip 默认 420×270。可用 --width 1920 --height 1080 设置原生画布。输出为每秒 60 帧的 H.264 无声视频。
可用 CHROME_PATH、FFMPEG_PATH 和 FFPROBE_PATH 指定本机程序。`

function getOptions() {
  const names = ['bundle', 'round', 'start', 'end', 'focus-steamid', 'mode', 'out']
  const specs = Object.fromEntries(names.map(name => [name, {type: 'string'}]))
  const { values } = parseArgs({ options: {...specs, width: {type:'string'}, height: {type:'string'}, speed: {type: 'string', default: '1'}, help: { type: 'boolean', short: 'h' }} })
  if (values.help) { console.log(help); return }
  for (const name of names) {
    if (!values[name]?.trim()) throw new Error('缺少 --' + name + '\n' + help)
  }
  const { mode } = values
  const start = Number(values.start), end = Number(values.end), round = Number(values.round)
  const focus = values['focus-steamid']
  if (!Number.isSafeInteger(round) || round < 1) throw new Error('--round 需要正整数')
  if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start) {
    throw new Error('请输入递增的比赛秒数 --start 和 --end')
  }
  const speed = Number(values.speed)
  if (!Number.isFinite(speed) || speed <= 0) throw new Error('--speed 需要大于零的有限数值')
  if (!['fullscreen', 'pip', 'replay'].includes(mode)) throw new Error('--mode 需要 fullscreen、pip 或 replay')
  if (path.extname(values.out).toLowerCase() !== '.mp4') throw new Error('--out 需要 .mp4 文件名')
  const width = Number(values.width ?? (mode === 'pip' ? 420 : 1280))
  const height = Number(values.height ?? (mode === 'pip' ? 270 : 720))
  if (![width,height].every(n => Number.isSafeInteger(n) && n > 0 && n % 2 === 0)) {
    throw new Error('--width 和 --height 需要正偶数以输出 H.264')
  }
  return {bundle: path.resolve(values.bundle), out: path.resolve(values.out), round, start, end, focus, mode, speed, width, height}
}

function staticServer() {
  const types = {'.html':'text/html', '.js':'application/javascript', '.json':'application/json', '.css':'text/css', '.ttf':'font/ttf', '.png':'image/png', '.woff2':'font/woff2'}
  return createServer(async (req, res) => {
    try {
      const url = new URL(req.url, 'http://localhost')
      if (req.method !== 'GET' || !/^\/(cutaway\.html$|(?:assets|radars|fonts)\/)/.test(url.pathname)) {
        res.writeHead(404).end(); return
      }
      const local = path.resolve(dist, '.' + decodeURIComponent(url.pathname))
      if (!local.startsWith(dist + path.sep)) { res.writeHead(403).end(); return }
      const data = await fs.readFile(local)
      res.writeHead(200, {
        'Content-Type': types[path.extname(local)] ?? 'application/octet-stream',
        'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'"
      }).end(data)
    } catch {
      res.writeHead(404).end()
    }
  })
}

async function contractFiles(bundle) {
  const files = []
  for (const name of ['match.json', 'rounds.json', 'events.jsonl', 'positions.jsonl', 'voice_manifest.json', 'script.json', 'comms_enriched.json']) {
    const file = path.join(bundle, name)
    if (existsSync(file)) files.push(file)
    else if (name !== 'script.json' && name !== 'comms_enriched.json') throw new Error('数据包缺少 ' + name)
  }
  return files
}

function completion(child, program) {
  let message = ''
  child.stderr.setEncoding('utf8')
  child.stderr.on('data', chunk => { message = (message + chunk).slice(-3000) })
  return new Promise((resolve, reject) => {
    child.once('error', error => reject(new Error(program + ' 无法启动：' + error.message)))
    child.once('close', code => code === 0 ? resolve() : reject(new Error(program + ' 退出码 ' + code + '：' + message.trim())))
  })
}

async function encode(page, errors, tempOutput, count, signal) {
  const ffmpeg = spawn(process.env.FFMPEG_PATH || 'ffmpeg', [
    '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
    '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'png', '-i', 'pipe:0',
    '-map', '0:v:0', '-an', '-fps_mode', 'passthrough',
    '-vf', 'scale=in_range=pc:out_range=tv:out_color_matrix=bt709,format=yuv420p',
    '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
    '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '16',
    '-video_track_timescale', '60000', '-movflags', '+faststart', tempOutput
  ], {stdio: ['pipe', 'ignore', 'pipe'], windowsHide: true, signal})
  async function* frames() {
    for (let i = 0; i < count; i++) {
      signal.throwIfAborted()
      if (errors.length) throw new Error(errors.join('\n'))
      const png = await page.evaluate(frame => window.cutaway.frame(frame), i)
      if (!png) throw new Error('Canvas 未返回第 ' + i + ' 帧')
      yield Buffer.from(png, 'base64')
      if ((i + 1) % 180 === 0) console.error('已送入编码器 ' + (i + 1) + ' / ' + count + ' 帧')
    }
  }
  try {
    await Promise.all([completion(ffmpeg, 'FFmpeg'), pipeline(Readable.from(frames()), ffmpeg.stdin, {signal})])
  } finally {
    if (ffmpeg.exitCode === null && !ffmpeg.killed) ffmpeg.kill()
  }
}

async function verifyVideo(file, width, height, count, signal) {
  const probe = spawn(process.env.FFPROBE_PATH || 'ffprobe', [
    '-v', 'error', '-count_frames', '-show_frames', '-show_entries',
    'stream=codec_type,codec_name,width,height,avg_frame_rate,time_base,nb_read_frames,duration:frame=pts',
    '-of', 'json', file
  ], { stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true, signal })
  let json = ''
  probe.stdout.setEncoding('utf8').on('data', chunk => { json += chunk })
  await completion(probe, 'FFprobe')
  const {streams, frames} = JSON.parse(json)
  const stream = streams[0]
  if (streams.length !== 1 || stream.codec_type !== 'video' || stream.codec_name !== 'h264' ||
      stream.width !== width || stream.height !== height || stream.avg_frame_rate !== '60/1' ||
      Number(stream.nb_read_frames) !== count || Math.abs(Number(stream.duration) - count / fps) > 0.00001 ||
      stream.time_base !== '1/60000' || frames.length !== count || frames.some((f,i) => f.pts !== 1000*i)) {
    throw new Error('输出视频未通过逐帧时间戳、计数、时长或编码校验：' + JSON.stringify(streams))
  }
}

async function run(options) {
  if (!existsSync(path.join(dist, 'cutaway.html'))) throw new Error('找不到构建好的纯净渲染页面，请先运行 npm run build')
  const files = await contractFiles(options.bundle)
  const { round, start, end, focus, mode, speed, out } = options
  const count = Math.max(1, Math.ceil((end - start) * fps / speed - 1e-8))
  if (!Number.isSafeInteger(count)) throw new Error('片段的输出帧数超出精确计数范围')
  const {width,height} = options
  const executablePath = [
    process.env.CHROME_PATH, 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/google-chrome', '/usr/bin/chromium'
  ].find(file => file && existsSync(file))
  if (!executablePath) throw new Error('找不到 Chrome / Edge，请设置 CHROME_PATH')
  await fs.mkdir(work, {recursive:true})
  const tempProfile = await fs.mkdtemp(path.join(work, 'cutaway-'))
  const tempOutput = path.join(path.dirname(out), '.' + path.basename(out) + '.' + randomUUID() + '.mp4')
  for (const key of ['TEMP', 'TMP', 'TMPDIR']) process.env[key] = tempProfile
  const server = staticServer()
  let context
  const controller = new AbortController()
  const stop = () => { controller.abort(); void context?.close().catch(() => {}) }
  process.once('SIGINT', stop)
  process.once('SIGTERM', stop)
  try {
    const {chromium} = await import('playwright-core')
    await new Promise((resolve, reject) => { server.once('error', reject); server.listen(0, '127.0.0.1', resolve) })
    const origin = 'http://127.0.0.1:' + server.address().port
    context = await chromium.launchPersistentContext(path.join(tempProfile, 'profile'), {
      executablePath, headless: true, viewport: {width,height}, deviceScaleFactor: 1, downloadsPath: tempProfile,
      args: ['--disable-gpu','--disable-breakpad','--disable-component-update','--disable-background-networking']
    })
    const page = await context.newPage()
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
    await context.route('**/*', route => {
      const url = new URL(route.request().url())
      return url.origin === origin || url.protocol === 'data:' ? route.continue() : route.abort()
    })
    await page.goto(origin + '/cutaway.html')
    await page.locator('input[type=file]').setInputFiles(files)
    await page.evaluate(shot => window.cutaway.prepare(shot), {round,start,end,focus,mode,speed})
    await fs.mkdir(path.dirname(out), {recursive:true})
    await encode(page, errors, tempOutput, count, controller.signal)
    if (errors.length) throw new Error(errors.join('\n'))
    await verifyVideo(tempOutput, width, height, count, controller.signal)
    const caption_intervals = await page.evaluate(() => window.cutaway.captionIntervals())
    await fs.rename(tempOutput, out)
    console.log(JSON.stringify({file:out, mode, round_num:round, match_start_sec:start, match_end_sec:end,
      width, height, fps, speed, frame_count:count, duration_sec:count/fps, audio:false, caption_intervals}))
  } finally {
    await context?.close().catch(() => {})
    server.close()
    server.closeAllConnections()
    await fs.rm(tempOutput, {force:true})
    if (path.dirname(tempProfile) === work && path.basename(tempProfile).startsWith('cutaway-')) {
      await fs.rm(tempProfile, {recursive:true,force:true,maxRetries:4,retryDelay:400})
    }
    process.removeListener('SIGINT', stop)
    process.removeListener('SIGTERM', stop)
  }
}

try {
  const options = getOptions()
  if (options) await run(options)
} catch (error) {
  console.error(error.message)
  process.exitCode = 1
}
