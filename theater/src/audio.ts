import type { Bundle, Utterance } from './types'
import { kept } from './cue-timing'

export function roundAudio(bundle: Bundle, round: number) {
  const cues = new Map(bundle.cues.filter(c => c.round_num === round).map(c => [c.steamid + '/' + c.utt_id, c]))
  return bundle.tracks.map(track => ({
    track,
    utterances: track.utterances.flatMap(u => {
      if (u.round_num !== round || u.match_end_sec <= u.match_start_sec || u.wav_end_sec <= u.wav_start_sec) return []
      const cue = cues.get(track.steamid + '/' + u.utt_id)
      if (cue && !kept(cue)) return []
      const offset = cue?.offset_sec ?? 0
      return [{...u, match_start_sec: u.match_start_sec + offset, match_end_sec: u.match_end_sec + offset}]
    })
  }))
}

interface Wave {
  format: Uint8Array
  sampleRate: number
  blockSize: number
  dataStart: number
  dataSize: number
}

function label(bytes: DataView, start: number) {
  return String.fromCharCode(...new Uint8Array(bytes.buffer, bytes.byteOffset + start, 4))
}

async function readWave(file: Blob): Promise<Wave> {
  const head = new DataView(await file.slice(0, 12).arrayBuffer())
  if (head.byteLength !== 12 || label(head, 0) !== 'RIFF' || label(head, 8) !== 'WAVE') {
    throw new Error('分轨不是有效的 RIFF/WAVE 文件')
  }
  let offset = 12
  let format: Uint8Array | undefined
  let dataStart = 0
  let dataSize = 0
  while (offset + 8 <= file.size) {
    const header = new DataView(await file.slice(offset, offset + 8).arrayBuffer())
    const id = label(header, 0)
    const size = header.getUint32(4, true)
    offset += 8
    if (id === 'fmt ' && size >= 16 && size <= 65536) {
      format = new Uint8Array(await file.slice(offset, offset + size).arrayBuffer())
    }
    if (id === 'data') {
      dataStart = offset
      dataSize = Math.min(size, file.size - offset)
    }
    if (format && dataStart) break
    offset += size + size % 2
  }
  if (!format || !dataStart || !dataSize) throw new Error('WAV 缺少格式或音频数据')
  const view = new DataView(format.buffer, format.byteOffset, format.byteLength)
  const sampleRate = view.getUint32(4, true)
  const blockSize = view.getUint16(12, true)
  const codec = view.getUint16(0, true)
  if (![1, 3, 65534].includes(codec) || !sampleRate || !blockSize) throw new Error('请提供 PCM WAV 分轨')
  return { format, dataStart, dataSize, sampleRate, blockSize }
}

// Decode only a round's spoken samples, including when a WAV spans the entire match.
async function readUtterance(file: Blob, wave: Wave, u: Utterance, context: AudioContext) {
  const first = Math.round(u.wav_start_sec * wave.sampleRate) * wave.blockSize
  const end = Math.min(wave.dataSize, Math.round(u.wav_end_sec * wave.sampleRate) * wave.blockSize)
  if (end <= first) throw new Error('发言超出音轨范围：' + u.utt_id)
  const data = await file.slice(wave.dataStart + first, wave.dataStart + end).arrayBuffer()
  const formatPadded = wave.format.length + wave.format.length % 2
  const prefixSize = 28 + formatPadded
  const packet = new Uint8Array(prefixSize + data.byteLength + data.byteLength % 2)
  const header = new DataView(packet.buffer)
  const put = (offset: number, word: string) => {
    for (let i = 0; i < word.length; i++) packet[offset + i] = word.charCodeAt(i)
  }
  put(0, 'RIFF')
  header.setUint32(4, packet.length - 8, true)
  put(8, 'WAVE')
  put(12, 'fmt ')
  header.setUint32(16, wave.format.length, true)
  packet.set(wave.format, 20)
  put(20 + formatPadded, 'data')
  header.setUint32(24 + formatPadded, data.byteLength, true)
  packet.set(new Uint8Array(data), prefixSize)
  return context.decodeAudioData(packet.buffer)
}

interface Segment {
  speaker: string
  utterance: Utterance
  buffer: AudioBuffer
}

export class VoiceMixer {
  private bundle?: Bundle
  private context?: AudioContext
  private gain?: GainNode
  private output?: MediaStreamAudioDestinationNode
  private volume = 1
  private headers = new WeakMap<Blob, Promise<Wave>>()
  private prepared?: { round: number; ready: Promise<void> }
  private segments: Segment[] = []
  private scheduled = new Set<Segment>()
  private sources = new Set<AudioBufferSourceNode>()
  private clock?: { time: number; contextTime: number; rate: number; listen: string }

  private ensureContext(): AudioContext {
    if (!this.context) {
      this.context = new AudioContext()
      this.gain = this.context.createGain()
      this.gain.gain.value = this.volume
      this.output = this.context.createMediaStreamDestination()
      this.gain.connect(this.context.destination)
      this.gain.connect(this.output)
    }
    return this.context
  }

  get stream(): MediaStream {
    this.ensureContext()
    return this.output!.stream
  }

  unlock(): Promise<void> {
    return this.ensureContext().resume()
  }

  setVolume(value: number) {
    this.volume = Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : 1
    if (this.gain && this.context) this.gain.gain.setTargetAtTime(this.volume, this.context.currentTime, .008)
  }

  setBundle(bundle: Bundle) {
    this.stopSources()
    this.bundle = bundle
    this.prepared = undefined
    this.segments = []
  }

  async prepare(round: number): Promise<void> {
    if (this.prepared?.round === round) return this.prepared.ready
    this.stopSources()
    this.segments = []
    const bundle = this.bundle
    if (!bundle) return
    const context = this.ensureContext()
    const read = async (): Promise<void> => {
      const groups = await Promise.all(roundAudio(bundle, round).map(async ({track, utterances}) => {
        if (!utterances.length) return []
        const file = bundle.audio.get(track.steamid)
        if (!file) throw new Error('找不到 ' + track.display_name + ' 的音轨')
        let header = this.headers.get(file)
        if (!header) {
          header = readWave(file)
          this.headers.set(file, header)
        }
        const wave = await header
        return Promise.all(utterances.map(async utterance => ({
          speaker: track.steamid, utterance, buffer: await readUtterance(file, wave, utterance, context)
        })))
      }))
      if (this.prepared === job) {
        this.segments = groups.flat().sort((a, b) => a.utterance.match_start_sec - b.utterance.match_start_sec)
      }
    }
    const job = { round, ready: read() }
    this.prepared = job
    try {
      await job.ready
    } catch (error) {
      if (this.prepared === job) this.prepared = undefined
      throw error
    }
  }

  private stopSources() {
    for (const source of this.sources) {
      source.stop()
      source.disconnect()
    }
    this.sources.clear()
    this.scheduled.clear()
    this.clock = undefined
  }

  sync(time: number, playing: boolean, rate: number, round: number, listen: string) {
    const context = this.context
    if (!playing || !context || context.state !== 'running' || this.prepared?.round !== round || rate <= 0) {
      if (this.clock) this.stopSources()
      return
    }
    const now = context.currentTime
    const clock = this.clock
    const predicted = clock ? clock.time + (now - clock.contextTime) * clock.rate : time
    if (!clock || clock.rate !== rate || clock.listen !== listen || Math.abs(predicted - time) > .065 * rate) {
      this.stopSources()
      this.clock = { time, contextTime: now, rate, listen }
    }
    const anchor = this.clock!
    for (const segment of this.segments) {
      const u = segment.utterance
      if (u.match_start_sec > time + .35 * rate) break
      if (u.match_end_sec <= time || this.scheduled.has(segment)) continue
      if (listen !== 'all' && listen !== segment.speaker && listen !== u.team) continue
      const startAt = anchor.contextTime + (u.match_start_sec - anchor.time) / rate
      const offset = Math.max(0, (now - startAt) * rate)
      const duration = Math.min(u.match_end_sec - u.match_start_sec, segment.buffer.duration) - offset
      this.scheduled.add(segment)
      if (duration <= 0) continue
      const source = context.createBufferSource()
      source.buffer = segment.buffer
      source.playbackRate.value = rate
      source.connect(this.gain!)
      this.sources.add(source)
      source.onended = () => {
        source.disconnect()
        this.sources.delete(source)
      }
      source.start(Math.max(now, startAt), offset, duration)
    }
  }

  dispose() {
    this.stopSources()
    this.segments = []
    this.prepared = undefined
    this.bundle = undefined
    this.output?.stream.getTracks().forEach(track => track.stop())
    if (this.context) void this.context.close()
    this.context = undefined
    this.output = undefined
    this.gain = undefined
  }
}
