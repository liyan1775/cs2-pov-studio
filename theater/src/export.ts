export interface Recording {
  finish(): Promise<Blob>
  cancel(): void
}

export function startRecording(canvas: HTMLCanvasElement, audio: MediaStream): Recording {
  if (!canvas.captureStream || typeof MediaRecorder === 'undefined') {
    throw new Error('当前浏览器不支持录制，请使用支持 Canvas 录制的 Chrome 或 Edge')
  }
  const mimeType = ['video/webm;codecs=vp8,opus', 'video/webm;codecs=vp9,opus', 'video/webm']
    .find(type => MediaRecorder.isTypeSupported(type))
  if (!mimeType) throw new Error('当前浏览器没有可用的 WebM 编码器')
  const stream = canvas.captureStream(60)
  // The recorder borrows the mixer's track. Only its canvas tracks are disposable.
  audio.getAudioTracks().forEach(track => stream.addTrack(track))
  const release = () => stream.getVideoTracks().forEach(track => track.stop())
  const chunks: Blob[] = []
  let cancelled = false
  let recorder: MediaRecorder
  try {
    recorder = new MediaRecorder(stream, { mimeType, videoBitsPerSecond: 6_000_000, audioBitsPerSecond: 96_000 })
  } catch (error) {
    release()
    throw error
  }
  const done = new Promise<Blob>((resolve, reject) => {
    recorder.ondataavailable = event => {
      if (!cancelled && event.data.size > 0) chunks.push(event.data)
    }
    recorder.onerror = () => {
      release()
      reject(new Error('短片录制中断，请重试'))
    }
    recorder.onstop = () => {
      release()
      if (!cancelled && !chunks.length) reject(new Error('浏览器未生成可下载的视频帧'))
      else resolve(new Blob(chunks, { type: 'video/webm' }))
      chunks.length = 0
    }
  })
  // A browser error can arrive before the user presses Finish.
  void done.catch(() => {})
  try {
    recorder.start(500)
  } catch (error) {
    release()
    throw error
  }
  const stop = () => {
    if (recorder.state !== 'inactive') recorder.stop()
  }
  return {
    finish() {
      stop()
      return done
    },
    cancel() {
      cancelled = true
      chunks.length = 0
      stop()
    }
  }
}

export function saveRecording(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  const name = filename.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_')
  link.download = name.toLowerCase().endsWith('.webm') ? name : name + '.webm'
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
