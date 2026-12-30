"""No provider credentials, desktop input or network access required."""
import asyncio
import json

import httpx
import pytest
from starlette.testclient import TestClient

from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api.server import create_app
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, LLMConfig, VADConfig, load_config
from skydive_agent.llm.client import UnifiedDualModeLLM


@pytest.mark.parametrize("url,model", [
    ("api.deepseek.com/v1", "deepseek-flash"),
    ("api.openai.com/v1", "gpt-5.4-mini"),
    ("api.anthropic.com/v1", "claude-sonnet-4-6"),
    ("generativelanguage.googleapis.com/v1beta/openai", "gemini-3.1-flash-lite"),
    ("api.moonshot.cn/v1", "kimi-k2.6"),
    ("dashscope.aliyuncs.com/compatible-mode/v1", "qwen3-vl-plus"),
    ("open.bigmodel.cn/api/paas/v4", "glm-4.6v"),
])
def test_provider_requests(url, model):
    base = "https://" + url
    calls = []

    def mock(request):
        assert request.url == base + "/chat/completions" and request.method == "POST"
        assert request.headers["Authorization"] == "Bearer sample"
        body = json.loads(request.content)
        calls.append(body)
        assert body["model"] == model and "chat_template_kwargs" not in body
        if model.startswith("gpt-5"):
            assert body["max_completion_tokens"] > 0 and "max_tokens" not in body
            assert "temperature" not in body and body["reasoning_effort"] == "none"
        elif model.startswith("kimi"):
            assert "temperature" not in body and body["thinking"]["type"] == "disabled"
        elif model.startswith("glm"):
            assert body["thinking"]["type"] == "disabled"
        elif model.startswith("qwen"):
            assert body["enable_thinking"] is False
        elif model.startswith("gemini"):
            assert body["reasoning_effort"] == "minimal"
        elif model.startswith("claude"):
            assert "response_format" not in body
        if body["stream"]:
            assert body["messages"][0]["content"][0]["type"] == "image_url"
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"done"}}]}\n\ndata: [DONE]\n\n')
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    async def run():
        cfg = LLMConfig(dialect="openai", base_url=base, model=model, api_key_value="sample")
        async with httpx.AsyncClient(transport=httpx.MockTransport(mock)) as http:
            llm = UnifiedDualModeLLM(cfg, http_client=http)
            assert (await llm.organize_instruction([{"role": "user", "content": "JSON"}]))[0] == "{}"
            assert (await llm.reflect_low_thinking([])).content == "{}"
            messages = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,YQ=="}}]}]
            assert [part async for part in llm.stream_fast_action(messages)] == ["done"]
            assert len(calls) == 3
            cfg.api_key_cleared = True
            with pytest.raises(RuntimeError, match="API Key"):
                await anext(llm.stream_fast_action(messages))
            assert len(calls) == 3

    asyncio.run(run())


def test_desktop_key_beats_environment_only_for_saved_endpoint(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text('[llm]\nmodel="gpt-5.4-mini"\n')
    monkeypatch.setenv("DRAGONDIVE_MANAGED_LLM", "1")
    monkeypatch.setenv("SKYDIVE_API_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("SKYDIVE_DS_LLM_DIALECT", "openai")
    for key in ["SKYDIVE_LLM_API_KEY", "SKYDIVE_API_TOKEN", "OPENAI_API_KEY"]:
        monkeypatch.setenv(key, "unrelated")
    monkeypatch.setenv("DRAGONDIVE_MODEL_KEY", "selected")
    assert load_config(config).llm.api_key() == "selected"
    monkeypatch.setenv("DRAGONDIVE_MODEL_KEY", "-")
    assert load_config(config).llm.api_key() is None


def test_runtime_switch_never_transfers_credentials(tmp_path, monkeypatch):
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.context.runs_dir = str(tmp_path)
    cfg.llm = LLMConfig(base_url="https://api.deepseek.com/v1", api_key_value="secret-before")
    rt = SkyDiveRuntime(cfg, asr=MockASR())
    monkeypatch.setenv("SKYDIVE_API_TOKEN", "unrelated")
    with TestClient(create_app(runtime=rt)) as client:
        update = dict(url="https://api.openai.com/v1", model="gpt-5.4-mini", dialect="openai")
        rt._state = "running"
        assert client.post("/v1/config", json=update).status_code == 409
        assert rt.cfg.llm.api_key() == "secret-before"
        rt._state = "idle"
        assert client.post("/v1/config", json=update).json()["has_token"] is False
        assert rt.cfg.llm.api_key() is None
        result = client.post("/v1/config", json=dict(update, token="secret-after"))
        assert result.json()["has_token"] and "secret-after" not in result.text
        assert rt.llm._headers()["Authorization"] == "Bearer secret-after"
        assert client.post("/v1/config", json={"token": ""}).json()["has_token"] is False
        assert rt.cfg.llm.api_key() is None
