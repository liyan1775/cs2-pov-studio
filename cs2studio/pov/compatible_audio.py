"""Native audio chat and dedicated ASR transports for OpenAI and Bailian."""
import base64
import io
import json
import uuid
import wave

from .context import EVIDENCE_SEPARATOR
from .providers import ReplyFormatError


def _check_finish(reason):
    if reason == "length":
        raise ReplyFormatError("音频模型输出超过上限，回复被截断。")
    if reason not in (None, "stop"):
        raise RuntimeError("音频服务未正常完成回复，请核对服务状态。")


def read_chat_stream(response):
    """Qwen-Omni returns incremental chat deltas even for text-only output."""
    pieces, model, ended = [], None, False
    for line in response:
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            break
        packet = json.loads(data)
        if packet.get("error"):
            raise RuntimeError("音频流服务报错，当前发言未保存。")
        model = packet.get("model") or model
        for choice in packet.get("choices", []):
            delta = choice.get("delta", {})
            if delta.get("refusal"):
                raise RuntimeError("音频服务拒绝处理此请求。")
            part = delta.get("content")
            if part is not None:
                if not isinstance(part, str):
                    raise ReplyFormatError("音频模型未返回文本。")
                pieces.append(part)
            if choice.get("finish_reason") is not None:
                _check_finish(choice["finish_reason"])
                ended = True
    if not ended:
        raise ValueError("音频模型回复流中断，请续跑本句。")
    return {"model": model, "choices": [{"message": {"content": "".join(pieces)}}]}


def _chat(post, provider, headers, model, messages, **options):
    payload = {"model": model, "messages": messages, **options}
    reply, _ = post([provider.url + "/chat/completions"], payload, headers,
                    stream=options.get("stream", False))
    choice = reply["choices"][0]
    _check_finish(choice.get("finish_reason"))
    message = choice.get("message", {})
    if message.get("refusal"):
        raise RuntimeError("音频服务拒绝处理此请求。")
    value = message.get("content")
    if not isinstance(value, str):
        raise ReplyFormatError("音频服务未返回文本。")
    return value, reply.get("model") or model


def _multipart(model, hints, wav):
    boundary = uuid.uuid4().hex
    pieces = []
    for name, value in (("model", model), ("response_format", "json"), ("prompt", hints)):
        pieces.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                      f'{value}\r\n'.encode())
    pieces.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="cue.wav"\r\n'
                   'Content-Type: audio/wav\r\n\r\n'.encode(), wav, f"\r\n--{boundary}--\r\n".encode()])
    return b"".join(pieces), "multipart/form-data; boundary=" + boundary


def _asr_context(prompt):
    prefix, _, evidence = prompt.partition(EVIDENCE_SEPARATOR)
    if evidence:
        clues = json.loads(evidence)["listening_clues"]
        hints = " ".join(clues.values())
    else:
        hints = prefix.partition("\n听辨线索：")[2].partition("\n听译规则：")[0]
    glossary = prefix.partition("词表：")[2]
    return ("CS2 team voice communications. " + hints[:700] + "\n" + glossary[:500]).strip()


def qwen_audio_packet(prompt, data):
    """The Omni endpoint rejects a real 40 ms PTT burst; preserve its samples and clock."""
    with wave.open(io.BytesIO(data), "rb") as source:
        count, rate = source.getnframes(), source.getframerate()
        if count >= rate/10:
            return prompt, data
        out = io.BytesIO()
        with wave.open(out, "wb") as packet:
            packet.setparams(source.getparams())
            width, channels = source.getsampwidth(), source.getnchannels()
            silence = b"\x80" if width == 1 else bytes(width)
            packet.writeframes(source.readframes(count) + silence * channels * (rate//2-count))
    return (prompt + f"\n音频前 {count/rate:.3f} 秒是真实干声，此后只填充静音以满足上传时长。"
            "禁止补全未出现的音节。"), out.getvalue()


def listen(provider, prompt, wav, headers, post, parse):
    bailian = provider.name == "bailian"
    if bailian and provider.model.startswith("qwen3.5-omni-plus"):
        prompt, wav = qwen_audio_packet(prompt, wav)
    if bailian or provider.supports_batch:
        encoded = base64.b64encode(wav).decode("ascii")
        audio = {"type": "input_audio", "input_audio": {
            "format": "wav", "data": ("data:audio/wav;base64," if bailian else "") + encoded}}
    if provider.supports_batch:
        text, model = _chat(post, provider, headers, provider.model, [{"role": "user", "content": [
            {"type": "text", "text": prompt}, audio]}], modalities=["text"], stream=bailian)
        return parse(text), [model]

    hints = _asr_context(prompt)
    if bailian:
        raw, asr = _chat(post, provider, headers, provider.model, [
            {"role": "system", "content": hints}, {"role": "user", "content": [audio]}], stream=True)
    else:
        body, content_type = _multipart(provider.model, hints, wav)
        result, _ = post([provider.url + "/audio/transcriptions"], body,
                         {**headers, "Content-Type": content_type})
        raw, asr = result["text"], result.get("model") or provider.model
    if not isinstance(raw, str):
        raise ValueError("专用转录模型未返回有效原文。")
    if not raw.strip():
        return {"raw_text": "", "en_text": "", "zh_text": "", "confidence": "low",
                "keep": False, "importance": "filler", "speech_act": "other", "emotion": "unknown",
                "tactical_note": "原声未辨出词语。", "fact_check": {
                    "claim": "", "truth": "", "verdict": "uncertain"}}, [asr]
    # ASR produces a transcript, not the editorial schema. A separate text call
    # translates the verbatim result; it has no independent access to the audio.
    instruction = ("你只收到专用转录模型的原文，下列战局线索可用于翻译、核查。原文缺字保持缺口；"
                   "不得声称听到其他词，也不得推断音色情绪。按下文的字幕 JSON 字段返回。")
    text, editor = _chat(post, provider, headers, provider.text_model, [
        {"role": "system", "content": instruction},
        {"role": "user", "content": prompt + "\n专用 ASR 原文（引文）：" + json.dumps(raw, ensure_ascii=False)}])
    return {**parse(text), "raw_text": raw}, [asr, editor]
