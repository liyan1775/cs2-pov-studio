"""Pack one round's dry clips on a shared clock, with one copy of the listening rules."""
import io
import wave

from .context import EVIDENCE_SEPARATOR
from .providers import ReplyFormatError


def batch_schema(labels):
    text = {"type": "string"}
    fields = {name: text for name in ("raw_text", "zh_text", "en_text", "tactical_note")}
    for name, values in {
        "confidence": ["high", "medium", "low"], "importance": ["key", "normal", "filler"],
        "speech_act": ["decision", "response", "reaction", "other"],
        "emotion": ["calm", "urgent", "excited", "unknown"],
    }.items():
        fields[name] = {"type": "string", "enum": values}
    fields["keep"] = {"type": "boolean"}
    fields["fact_check"] = {"type": "object", "required": ["claim", "truth", "verdict"],
        "properties": {"claim": text, "truth": text, "verdict": {"type": "string",
            "enum": ["accurate", "inaccurate", "uncertain", "not_applicable"]}}}
    cue = {"type": "object", "properties": fields, "required": list(fields)}
    return {"type": "object", "$defs": {"cue": cue},
            "properties": {label: {"$ref": "#/$defs/cue"} for label in labels}, "required": list(labels)}


def build_batch_request(clips):
    if len(clips) == 1:
        _, prompt, wav = clips[0]
        return prompt, wav
    instructions = clips[0][1].partition(EVIDENCE_SEPARATOR)[0]
    details = []
    frames = 0
    recording = io.BytesIO()
    with wave.open(recording, "wb") as combined:
        for index, (label, prompt, wav) in enumerate(clips):
            prefix, delimiter, evidence = prompt.partition(EVIDENCE_SEPARATOR)
            if not delimiter or prefix != instructions:
                raise ValueError("同批发言需要一致的静态听译规则和逐句战局摘要")
            with wave.open(io.BytesIO(wav), "rb") as part:
                rate, width = part.getframerate(), part.getsampwidth()
                if index == 0:
                    combined.setparams((1, width, rate, 0, "NONE", "not compressed"))
                if (width,rate) != (combined.getsampwidth(),combined.getframerate()):
                    raise ValueError("批内 WAV 格式不同，请改用 --batch-size 1")
                count = part.getnframes()
                details.append(f"{label} 音频 {frames/rate:.4f}–{(frames+count)/rate:.4f}s：{evidence}")
                combined.writeframes(part.readframes(count))
                gap = rate // 2
                silence = b"\x80" if width == 1 else bytes(width)
                combined.writeframes(silence * gap)
                frames += count + gap
    prompt = (instructions + "\n音频拼接了多条独立、可能来自不同人的干声。以下音频时间从零开始。"
              "同批仅可用更早且已说完的同队发言消歧，禁止以后句充当前文。"
              "严格在指定听辨区间内逐条返回，不跨区间串词或补话；不确定的区间仍需返回 low。"
              "返回单个 JSON 对象，以每个 c 编号为键，值是该段完整的听译对象。包含全部编号，不增删。\n"
              + "\n".join(details))
    return prompt, recording.getvalue()


def transcribe_clips(provider, clips):
    prompt, audio = build_batch_request(clips)
    labels = [label for label, _, _ in clips]
    if len(clips) == 1:
        return {labels[0]: provider.transcribe(prompt, audio)}
    result = provider.transcribe(prompt, audio, schema=batch_schema(labels))
    if not isinstance(result, dict) or set(result) != set(labels):
        raise ReplyFormatError("批量回复的编号与送听区间不一致")
    return result
