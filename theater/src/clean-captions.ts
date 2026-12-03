import type { Cue } from './types'

const incomplete = /[\[【]\s*(?:\.{2,}|…+|unclear|inaudible|unintelligible|(?:主角|队内)?(?:发言)?待听校|听不清|未辨出)\s*[\]】]/i

export function checkCleanCaption(cue: Cue) {
  if ([cue.zh_text, cue.raw_text, cue.en_text].some(text => text && incomplete.test(text.normalize('NFKC')))) {
    throw new Error('字幕 ' + cue.cue_id + ' 含未听清占位符，请先校订再导出')
  }
}
