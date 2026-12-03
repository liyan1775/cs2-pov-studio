"""High-accuracy audio model selection and bounded, quota-aware requests."""
import base64
import hashlib
import json
import os
import random
import re
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

DEFAULT_MODEL = "gemini-3.8-flash"
LITE_MODELS = ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite")
PROJECT_ENV = Path(__file__).resolve().parents[2] / ".env"
# Keep service-requested model cooldowns across consecutive utterances in this process.
_gemini_cooldowns = {}
_cooldown_lock = Lock()


class ReplyFormatError(ValueError):
    """An audio model replied, but its JSON could not identify usable cue answers."""


class ModelCapacityError(RuntimeError):
    """The CLI can safely prepare an offline listening pack after this error."""


def _capacity(reason):
    return ModelCapacityError(
        f"{reason} 请换用有配额的付费旗舰模型，或走 agent-audio 旗舰原生精听通道（pov pack-audio）。")


def _lite(model):
    name = model.lower()
    return bool(re.search(r"(?:^|[-_./])(lite|mini|nano|tiny)(?:$|[-_./])", name)
                or re.match(r"gemini-[12](?:\.|-).*flash", name) or name == "whisper-1")


def _require_quality(model, allow_lite):
    if not allow_lite and _lite(model):
        raise ValueError("所配置的轻量模型需要本次显式传 --allow-lite；正式听译请选择旗舰型号。")


def _gemini_chain(model, allow_lite):
    primary = model or DEFAULT_MODEL
    _require_quality(primary, allow_lite)
    defaults = ",".join((DEFAULT_MODEL, *LITE_MODELS) if allow_lite else (DEFAULT_MODEL,))
    fallbacks = gemini_setting("GEMINI_FALLBACK_MODELS", defaults)
    chain = [primary]
    for field in fallbacks.split(","):
        name = field.strip()
        # An old .env may contain arbitrary cheap fallbacks. Only recognized
        # current Flash/Pro families may be added without an explicit opt-in.
        high_family = re.fullmatch(r"gemini-(?:[3-9]|\d{2,})(?:\.\d+)*-(?:flash|pro)(?:-[\w.-]+)?", name)
        if name and name not in chain and (allow_lite or (high_family and not _lite(name))):
            chain.append(name)
    return chain


def gemini_setting(name, default=None):
    """Read just the requested setting without exporting file contents to subprocesses."""
    if name in os.environ:
        return os.environ[name]
    try:
        with PROJECT_ENV.open(encoding="utf-8-sig") as stream:
            for line in stream:
                field, equals, value = line.strip().removeprefix("export ").partition("=")
                if not equals or field.strip() != name:
                    continue
                value = value.strip()
                if value.startswith(('"', "'")):
                    return value[1:].partition(value[0])[0]
                return value.split(" #", 1)[0].strip()
    except FileNotFoundError:
        pass
    return default


class GeminiResult(dict):
    """Decoded model output with service-provided provenance outside the model's JSON."""

    def __init__(self, data, model):
        super().__init__(data)
        self.model = model


def _retry_seconds(error, detail, attempt):
    delay = error.headers.get("Retry-After") if isinstance(error, HTTPError) else None
    try:
        if delay:
            if delay.isdecimal():
                return float(delay)
            return max(0., parsedate_to_datetime(delay).timestamp() - time.time())
        for item in detail.get("error", {}).get("details", []):
            if "retryDelay" in item:
                return float(item["retryDelay"].removesuffix("s"))
    except (TypeError, ValueError):
        pass
    return 2**attempt + random.random()


def _post(urls, payload, headers, cooldown=None, stream=False):
    body = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
    if cooldown is None:
        cooldown = {}
    now = time.monotonic()
    index = min(range(len(urls)), key=lambda i: max(0, cooldown.get(urls[i], 0) - now))
    initial_wait = max(0, cooldown.get(urls[index], 0) - now)
    if initial_wait > 120:
        raise _capacity(f"服务要求等待 {initial_wait:.0f} 秒。")
    if initial_wait:
        time.sleep(initial_wait)
    attempts = max(6, len(urls))
    for attempt in range(attempts):
        url = urls[index]
        request = Request(url, data=body, headers={"Content-Type": "application/json", **headers})
        try:
            with urlopen(request, timeout=120) as response:
                if stream:
                    from .compatible_audio import read_chat_stream
                    return read_chat_stream(response), index
                return json.load(response), index
        except (HTTPError, URLError, TimeoutError) as error:
            code = getattr(error, "code", None)
            detail = {}
            if isinstance(error, HTTPError):
                try:
                    detail = json.loads(error.read())
                except (ValueError, UnicodeDecodeError):
                    pass
                finally:
                    error.close()
            if isinstance(detail, dict) and code in (400, 402, 403):
                failure = detail.get("error", detail)
                if isinstance(failure, dict) and failure.get("code") == "Arrearage":
                    raise RuntimeError(f"音频账户欠费（HTTP {code} / Arrearage）。"
                                       "请恢复账户服务后从原模型缓存续跑。") from None
            if code in (429, 503) and attempt + 1 >= max(2, len(urls)):
                raise _capacity(f"所选音频服务暂不可用（HTTP {code}）。") from None
            if code not in (None, 408, 429, 500, 502, 503, 504) or attempt + 1 >= attempts:
                raise RuntimeError(f"AI 接口请求失败（{code or '网络超时'}）。请核对访问配置、模型和配额后重试。") from None
            delay = _retry_seconds(error, detail, attempt)
            if code in (429, 503):
                now = time.monotonic()
                # A succession of short clips otherwise re-probes a busy primary
                # every few seconds. Revisit it once the audio run has progressed.
                until = now + (max(60., delay) if len(urls) > 1 else delay)
                with _cooldown_lock:
                    cooldown[url] = max(until, cooldown.get(url, 0))
                index = min(range(len(urls)), key=lambda i: max(0, cooldown.get(urls[i], 0) - now))
                # Respect model-specific RetryInfo and give the service a short pause between models.
                delay = max(min(delay, 3), cooldown.get(urls[index], 0) - now)
            if delay > 120:
                raise _capacity(f"服务要求等待 {delay:.0f} 秒（HTTP {code}）。") from None
            time.sleep(delay)


def _object(text):
    if not isinstance(text, str):
        raise ReplyFormatError("AI 回复必须包含 JSON 文本")
    text = text.strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.split("\n", 1)[-1][:-3]
    def distinct_keys(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ReplyFormatError("AI 回复含重复的 JSON 键")
        return dict(pairs)
    try:
        result = json.loads(text, object_pairs_hook=distinct_keys)
    except json.JSONDecodeError as exc:
        raise ReplyFormatError("AI 回复不是完整 JSON") from exc
    if isinstance(result, list) and len(result) == 1:
        result = result[0]
    if not isinstance(result, dict):
        raise ReplyFormatError("AI 回复必须是 JSON 对象")
    return result


def gemini_json(parts: list[dict], model: str, key: str, schema=None, *, allow_lite=False) -> dict:
    key = key.strip()
    if not key or not key.isascii() or not key.isprintable():
        raise ValueError("Gemini 访问凭据格式无效。")
    chain = _gemini_chain(model, allow_lite)
    urls = ["https://generativelanguage.googleapis.com/v1beta/models/" +
            quote(name, safe="") + ":generateContent" for name in chain]
    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    if schema is not None:
        payload["generationConfig"]["responseJsonSchema"] = schema
    cooldown = _gemini_cooldowns.setdefault(hashlib.sha256(key.encode()).digest(), {})
    result, used = _post(urls, payload, {"x-goog-api-key": key}, cooldown)
    if result.get("promptFeedback", {}).get("blockReason"):
        raise ValueError("Gemini 拒绝了当前请求。")
    for candidate in result.get("candidates") or []:
        reason = candidate.get("finishReason", "STOP")
        if reason == "MAX_TOKENS":
            continue
        if reason != "STOP":
            raise ValueError("Gemini 未批准完整回复。")
        parts = [part.get("text", "") for part in candidate.get("content", {}).get("parts", [])
                 if not part.get("thought", False)]
        if any(not isinstance(part, str) for part in parts):
            raise ReplyFormatError("Gemini 听译回复必须是文本")
        text = "".join(parts)
        if text:
            version = result.get("modelVersion") or chain[used]
            _require_quality(version, allow_lite)
            return GeminiResult(_object(text), version)
    raise ReplyFormatError("Gemini 未返回完整结果，可以续跑本段")


class AudioProvider:
    """Bundle orchestration depends only on identity and transcribe(prompt, wav)."""

    def __init__(self, allow_lite=False):
        self.name = gemini_setting("CS2STUDIO_PROVIDER", "gemini").lower()
        self.allow_lite = allow_lite
        self.last_model = None
        self.supports_batch = True
        self.text_model = None
        if self.name == "gemini":
            self.model = gemini_setting("GEMINI_MODEL") or DEFAULT_MODEL
            self.models = _gemini_chain(self.model, allow_lite)
            self.url = ""
            self.key_var = "GEMINI_API_KEY"
        elif self.name in {"openai", "openai-compatible", "bailian"}:
            bailian = self.name == "bailian"
            self.key_var = "DASHSCOPE_API_KEY" if bailian else "OPENAI_API_KEY"
            self.model = gemini_setting("CS2STUDIO_AUDIO_MODEL") or (
                "qwen3.5-omni-plus" if bailian else "gpt-audio")
            default_url = ("https://dashscope.aliyuncs.com/compatible-mode/v1" if bailian
                           else "https://api.openai.com/v1")
            self.url = gemini_setting("CS2STUDIO_BASE_URL", default_url).rstrip("/")
            parsed = urlsplit(self.url)
            if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                    or parsed.username is not None or parsed.query or parsed.fragment):
                raise ValueError("CS2STUDIO_BASE_URL 需为不含凭据和查询参数的 API 基础地址。")
            self.supports_batch = not ("-transcribe" in self.model or "-asr-" in self.model)
            if not self.supports_batch:
                self.text_model = gemini_setting("CS2STUDIO_TEXT_MODEL") or (
                    "qwen-max" if bailian else "gpt-4.1")
            self.models = [self.model, *([self.text_model] if self.text_model else [])]
            for name in self.models:
                _require_quality(name, allow_lite)
        else:
            raise ValueError("CS2STUDIO_PROVIDER 可选 gemini、openai、openai-compatible、bailian")

    @property
    def identity(self):
        policy = "allow-lite" if self.allow_lite else "high-accuracy"
        return f"{self.name}/{','.join(self.models)}@{self.url}#{policy}"

    def transcribe(self, prompt, wav, schema=None):
        key = gemini_setting(self.key_var)
        if not key:
            raise ValueError(f"请设置 {self.key_var} 或使用 pov pack-audio 走 agent-audio。")
        if self.name == "gemini":
            encoded = base64.b64encode(wav).decode("ascii")
            options = {"allow_lite": True} if self.allow_lite else {}
            result = gemini_json([{"text": prompt}, {"inlineData": {"mimeType": "audio/wav", "data": encoded}}],
                                 self.model, key, **({"schema": schema} if schema is not None else {}), **options)
            self.last_model = getattr(result, "model", self.model)
            return result
        if not key.isascii() or not key.isprintable():
            raise ValueError("音频服务访问凭据格式无效。")
        from .compatible_audio import listen
        answer, models = listen(self, prompt, wav, {"Authorization": f"Bearer {key}"}, _post, _object)
        for model in models:
            _require_quality(model, self.allow_lite)
        self.last_model = " + ".join(models)
        return answer
