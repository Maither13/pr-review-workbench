from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.llm.settings_service import LLMSettingsService, mask_api_key
from app.main import create_app


def test_mask_api_key():
    assert mask_api_key("") == ""
    assert mask_api_key("short") == "****"
    assert mask_api_key("sk-1234567890abcdef") == "sk-****cdef"


def test_llm_settings_crud_and_persistence(test_settings):
    app = create_app(settings=test_settings)
    with TestClient(app) as client:
        # Initial state from env/defaults
        resp = client.get("/api/v1/settings/llm")
        assert resp.status_code == 200
        body = resp.json()
        assert body["provider"] == "mock"
        assert body["has_api_key"] is False
        assert body["api_key_masked"] == ""

        # Reject invalid URL scheme
        bad_url = client.put(
            "/api/v1/settings/llm",
            json={"provider": "openai_compatible", "base_url": "ftp://evil.example/v1", "model": "x", "api_key": "sk-1234567890"},
        )
        assert bad_url.status_code == 400

        # Reject missing key for remote host
        no_key = client.put(
            "/api/v1/settings/llm",
            json={"provider": "openai_compatible", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat", "api_key": ""},
        )
        assert no_key.status_code == 400

        # Save real key -> masked only, never raw key in response or /health
        secret = "sk-testsecretkey9876"
        saved = client.put(
            "/api/v1/settings/llm",
            json={
                "provider": "openai_compatible",
                "base_url": "https://api.deepseek.com/v1/",
                "model": "deepseek-chat",
                "api_key": secret,
            },
        )
        assert saved.status_code == 200
        assert secret not in saved.text
        data = saved.json()
        assert data["provider"] == "openai_compatible"
        assert data["base_url"] == "https://api.deepseek.com/v1"
        assert data["has_api_key"] is True
        assert data["api_key_masked"] == "sk-****9876"
        assert data["source"] == "saved"

        health = client.get("/health").json()
        assert health["llm_provider"] == "openai_compatible"
        assert health["llm_model"] == "deepseek-chat"

        # Empty api_key preserves existing saved key when changing model
        updated_model = client.put(
            "/api/v1/settings/llm",
            json={
                "provider": "openai_compatible",
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-reasoner",
                "api_key": "",
            },
        )
        assert updated_model.status_code == 200
        assert updated_model.json()["model"] == "deepseek-reasoner"
        assert updated_model.json()["has_api_key"] is True
        assert updated_model.json()["api_key_masked"] == "sk-****9876"

        # Clear key explicitly & allow keyless loopback (Ollama/vLLM)
        local = client.put(
            "/api/v1/settings/llm",
            json={
                "provider": "openai_compatible",
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "qwen2.5-coder:7b",
                "clear_api_key": True,
            },
        )
        assert local.status_code == 200
        assert local.json()["has_api_key"] is False

    # Reload from disk in a fresh app instance
    reloaded = create_app(settings=test_settings)
    with TestClient(reloaded) as client:
        info = client.get("/api/v1/settings/llm").json()
        assert info["source"] == "saved"
        assert info["model"] == "qwen2.5-coder:7b"
        assert info["base_url"] == "http://127.0.0.1:11434/v1"


@pytest.mark.asyncio
async def test_llm_settings_test_connection(test_settings):
    def handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("Authorization", "")
        if auth == "Bearer sk-goodkey12345":
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
        return httpx.Response(401, json={"error": {"message": "invalid"}})

    svc = LLMSettingsService(test_settings, transport=httpx.MockTransport(handler))
    from app.api.schemas import LLMTestRequest

    ok_res = await svc.test_connection(
        LLMTestRequest(base_url="https://api.deepseek.com/v1", model="deepseek-chat", api_key="sk-goodkey12345")
    )
    assert ok_res.ok is True
    assert "连接成功" in ok_res.message

    bad_res = await svc.test_connection(
        LLMTestRequest(base_url="https://api.deepseek.com/v1", model="deepseek-chat", api_key="sk-wrongkey1234")
    )
    assert bad_res.ok is False
    assert "401" in bad_res.message
    assert "sk-wrongkey1234" not in bad_res.message

    saved_file = test_settings.database_path.parent / "llm_settings.json"
    assert not saved_file.exists() or json.loads(saved_file.read_text(encoding="utf-8"))
