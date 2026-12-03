import io
import json
from urllib.error import HTTPError

import pytest

from cs2studio.pov import providers


def test_project_setting_ignores_cwd_and_prefers_environment(tmp_path, monkeypatch):
    file = tmp_path / ".env"
    file.write_text("export GEMINI_MODEL = 'file-model' # deployment\n", encoding="utf-8-sig")
    monkeypatch.setattr(providers, "PROJECT_ENV", file)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert providers.gemini_setting("GEMINI_MODEL") == "file-model"
    monkeypatch.setenv("GEMINI_MODEL", "shell-model")
    assert providers.gemini_setting("GEMINI_MODEL") == "shell-model"


def test_gemini_fallback_reports_successful_version_and_unwraps_list(tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "PROJECT_ENV", tmp_path / ".env")
    monkeypatch.setenv("CS2STUDIO_PROVIDER", "gemini")
    first, second, third = "gemini-4-pro", "gemini-4-flash", "gemini-3.8-flash"
    monkeypatch.setenv("GEMINI_MODEL", first)
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", f"{first}, {second}, {third},{second}")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    attempted = []
    waits = []

    def fake_service(request, timeout):
        model = request.full_url.rsplit("/", 1)[1].split(":")[0]
        attempted.append(model)
        if model in (first, second):
            code = 503 if model == first else 429
            raise HTTPError(request.full_url, code, "busy", {"Retry-After": "20"}, io.BytesIO(b"{}"))
        response = {"modelVersion": "third-002", "candidates": [
            {"content": {"parts": [{"text": '[{"raw_text":"hold"}]'}]}}]}
        return io.BytesIO(json.dumps(response).encode())

    monkeypatch.setattr(providers, "urlopen", fake_service)
    monkeypatch.setattr(providers.time, "sleep", waits.append)
    provider = providers.AudioProvider()
    assert provider.transcribe("listen", b"audio") == {"raw_text": "hold"}
    assert provider.last_model == "third-002"
    assert attempted == [first, second, third] and all(d > 0 for d in waits)
    provider.transcribe("next utterance", b"audio")
    assert attempted[-2:] == [third, third]


def test_malformed_response_and_permanent_error_do_not_fan_out(monkeypatch):
    for raw in ("[]", "[{},{}]", "[42]"):
        with pytest.raises(ValueError):
            providers._object(raw)

    calls = []
    def forbidden(request, timeout):
        calls.append(request.full_url)
        raise HTTPError(request.full_url, 403, "forbidden", {}, io.BytesIO(b"{}"))

    monkeypatch.setattr(providers, "urlopen", forbidden)
    with pytest.raises(RuntimeError, match="403"):
        providers.gemini_json([], "first", "fixture")
    assert len(calls) == 1


@pytest.mark.parametrize("code", [429, 503])
def test_quota_rejects_legacy_lite_fallback_and_preserves_opt_in(code, tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "PROJECT_ENV", tmp_path / ".env")
    monkeypatch.setattr(providers, "_gemini_cooldowns", {})
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "gemini-3.1-flash-lite,gemini-3.5-flash-lite")
    monkeypatch.setenv("GEMINI_MODEL", providers.DEFAULT_MODEL)
    monkeypatch.setenv("CS2STUDIO_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setattr(providers.time, "sleep", lambda delay: None)
    models = []

    def service(request, timeout):
        model = request.full_url.split("/")[-1].split(":")[0]
        models.append(model)
        if "lite" not in model:
            raise HTTPError(request.full_url, code, "busy", {}, io.BytesIO(b"{}"))
        return io.BytesIO(b'{"candidates":[{"content":{"parts":[{"text":"{}"}]}}]}')

    monkeypatch.setattr(providers, "urlopen", service)
    strict = providers.AudioProvider()
    permitted = providers.AudioProvider(allow_lite=True)
    with pytest.raises(providers.ModelCapacityError, match=f"{code}.*agent-audio"):
        strict.transcribe("listen", b"audio")
    assert set(models) == {providers.DEFAULT_MODEL}
    assert strict.identity != permitted.identity
    assert permitted.transcribe("listen", b"audio") == {}
    assert permitted.last_model == "gemini-3.1-flash-lite"
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    with pytest.raises(ValueError, match="allow-lite"):
        providers.AudioProvider()


@pytest.mark.parametrize("reply", [
    {"candidates": []}, {"candidates": [{"finishReason": "MAX_TOKENS"}]},
    {"candidates": [{"content": {"parts": [{"text": [42]}]}}]},
])
def test_gemini_unusable_batch_output_can_be_split(reply, monkeypatch):
    monkeypatch.setattr(providers, "_post", lambda *a, **k: (reply, 0))
    with pytest.raises(providers.ReplyFormatError):
        providers.gemini_json([], "model", "fixture")


@pytest.mark.parametrize("reply", [
    {"promptFeedback": {"blockReason": "SAFETY"}}, {"candidates": [{"finishReason": "SAFETY"}]},
])
def test_gemini_declined_batch_must_not_be_split(reply, monkeypatch):
    monkeypatch.setattr(providers, "_post", lambda *a, **k: (reply, 0))
    with pytest.raises(ValueError) as info:
        providers.gemini_json([], "model", "fixture")
    assert not isinstance(info.value, providers.ReplyFormatError)


def _stream(model, contents):
    data = [{"model": model, "choices": [{"delta": {"content": c}, "finish_reason": None}]}
            for c in contents]
    data.append({"model": model, "choices": [{"delta": {}, "finish_reason": "stop"}]})
    return io.BytesIO(("".join("data: " + json.dumps(d) + "\n\n" for d in data)
                       + "data: [DONE]\n\n").encode())


@pytest.mark.parametrize(("service", "model", "key"), [
    ("openai", "gpt-4o-audio-preview", "OPENAI_API_KEY"),
    ("bailian", "qwen3.5-omni-plus", "DASHSCOPE_API_KEY"),
    ("openai", "gpt-4o-transcribe", "OPENAI_API_KEY"),
    ("bailian", "qwen3-asr-flash", "DASHSCOPE_API_KEY"),
])
def test_native_and_dedicated_audio_protocols(service, model, key, tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(f"CS2STUDIO_PROVIDER={service}\nCS2STUDIO_AUDIO_MODEL={model}\n{key}=fixture\n")
    monkeypatch.setattr(providers, "PROJECT_ENV", env_file)
    for var in ["CS2STUDIO_PROVIDER", "CS2STUDIO_AUDIO_MODEL", key]:
        monkeypatch.delenv(var, raising=False)
    url_paths = []
    import wave
    wav = io.BytesIO()
    with wave.open(wav, "wb") as clip:
        clip.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        clip.writeframes(bytes([42, 0])*960)
    audio = wav.getvalue()
    utt = "I molly Heaven."
    editor = {"raw_text": "invented", "zh_text": "我烧三楼。"}

    def receive(request, timeout):
        assert request.get_header("Authorization") == "Bearer fixture"
        url_paths.append(request.full_url.split("/")[-1])
        if url_paths[-1] == "transcriptions":
            assert b"multipart/form-data" in request.get_header("Content-type").encode()
            assert audio in request.data and b"HutRoof" in request.data
            return io.BytesIO(json.dumps({"text": utt}).encode())
        msg = json.loads(request.data)
        if len(url_paths) == 2:
            assert utt in msg["messages"][-1]["content"]
            return io.BytesIO(json.dumps({"choices": [{"message": {"content": json.dumps(editor)}}]}).encode())
        content = msg["messages"][-1]["content"]
        assert content[-1]["input_audio"]["data"].startswith("data:audio/wav;") == (service == "bailian")
        if model == "qwen3-asr-flash":
            assert len(content) == 1 and "HutRoof" in msg["messages"][0]["content"]
            return _stream(model, ["I molly ", "Heaven."])
        if service == "bailian":
            assert msg["stream"]
            import base64
            sent = base64.b64decode(content[-1]["input_audio"]["data"].split(",")[1])
            with wave.open(io.BytesIO(sent), "rb") as packet:
                assert packet.getnframes() == 12000
                assert packet.readframes(960) == bytes([42, 0])*960
                assert not any(packet.readframes(12000))
            assert "0.040 秒" in content[0]["text"]
            return _stream(model, ['{"raw_text":', '"native"}'])
        return io.BytesIO(b'{"choices":[{"message":{"content":"{\\"raw_text\\":\\"native\\"}"}}]}')

    monkeypatch.setattr(providers, "urlopen", receive)
    provider = providers.AudioProvider()
    answer = provider.transcribe("指令\n听辨线索：HutRoof\n听译规则：另文", audio)
    if provider.supports_batch:
        assert answer["raw_text"] == "native" and len(url_paths) == 1
    else:
        assert answer["raw_text"] == utt and answer["zh_text"] == "我烧三楼。"
        assert len(url_paths) == 2 and provider.text_model in provider.last_model
def test_arrearage_is_actionable_and_never_retries(monkeypatch):
    calls = []
    def reject(request, timeout):
        calls.append(1)
        raise HTTPError(request.full_url, 400, "bad request", {},
                        io.BytesIO(b'{"error":{"code":"Arrearage","message":"private-detail"}}'))
    monkeypatch.setattr(providers, "urlopen", reject)
    with pytest.raises(RuntimeError, match="Arrearage") as exc:
        providers._post(["https://example.invalid/audio"], {}, {})
    assert len(calls) == 1 and "private-detail" not in str(exc.value)


@pytest.mark.parametrize(("reason", "content", "error"), [
    ("length", "partial", "format"),
    ("stop", ["non-text"], "format"),
    ("content_filter", "", "policy"),
    (None, "partial", "stream"),
])
def test_omni_stream_only_falls_back_on_answer_format(reason, content, error):
    from cs2studio.pov.compatible_audio import read_chat_stream
    from cs2studio.pov.providers import ReplyFormatError
    packet = {"choices": [{"delta": {"content": content}, "finish_reason": reason}]}
    with pytest.raises({"format": ReplyFormatError, "policy": RuntimeError, "stream": ValueError}[error]) as caught:
        read_chat_stream([b"data: " + json.dumps(packet).encode()])
    assert isinstance(caught.value, ReplyFormatError) == (error == "format")
