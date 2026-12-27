from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.schemas import SandboxSettingsUpdateRequest
from app.main import create_app
from app.sandbox.settings_service import (
    DockerProbeResult,
    DynamicSandboxRunner,
    SandboxSettingsService,
    validate_image_ref,
)


def test_validate_image_ref():
    assert validate_image_ref("  python:3.13-alpine ") == "python:3.13-alpine"
    assert validate_image_ref("ghcr.io/org/app:v1.0") == "ghcr.io/org/app:v1.0"
    for bad in ("", "bad image", "foo;rm -rf /", "a/../b:latest"):
        with pytest.raises(ValueError):
            validate_image_ref(bad)


def test_sandbox_settings_api_mock_local_and_persistence(test_settings):
    app = create_app(settings=test_settings)
    with TestClient(app) as client:
        res = client.get("/api/v1/settings/sandbox")
        assert res.status_code == 200
        body = res.json()
        assert body["mode"] == "mock"
        assert [p["id"] for p in body["presets"]] == ["debian", "alpine", "ubuntu"]

        saved = client.put(
            "/api/v1/settings/sandbox",
            json={"mode": "local", "preset": "alpine", "custom_image": ""},
        )
        assert saved.status_code == 200
        assert saved.json()["mode"] == "local"
        assert saved.json()["preset"] == "alpine"
        assert saved.json()["image"] == "pr-workbench-sandbox:alpine"

        health = client.get("/health").json()
        assert health["sandbox_mode"] == "local"
        assert health["sandbox_image"] == "pr-workbench-sandbox:alpine"

    reloaded = create_app(settings=test_settings)
    with TestClient(reloaded) as client:
        info = client.get("/api/v1/settings/sandbox").json()
        assert info["source"] == "saved"
        assert info["mode"] == "local"
        assert info["preset"] == "alpine"


@pytest.mark.asyncio
async def test_sandbox_settings_docker_guards(test_settings):
    # Offline Docker blocks switching to docker mode.
    offline_svc = SandboxSettingsService(
        test_settings,
        docker_probe=lambda: DockerProbeResult(False, None, "Docker 引擎未启动", frozenset()),
    )
    with pytest.raises(ValueError, match="未启动"):
        await offline_svc.update(
            SandboxSettingsUpdateRequest(mode="docker", preset="debian"),
            DynamicSandboxRunner(offline_svc.build_runner()),
        )

    # Online Docker with only Debian built blocks Alpine with build hint, allows Debian.
    online_svc = SandboxSettingsService(
        test_settings,
        docker_probe=lambda: DockerProbeResult(
            True,
            "29.4.2",
            None,
            frozenset({"pr-workbench-sandbox:latest"}),
        ),
    )
    with pytest.raises(ValueError, match="Dockerfile.sandbox.alpine"):
        await online_svc.update(
            SandboxSettingsUpdateRequest(mode="docker", preset="alpine"),
            DynamicSandboxRunner(online_svc.build_runner()),
        )

    holder = DynamicSandboxRunner(online_svc.build_runner())
    ok = await online_svc.update(
        SandboxSettingsUpdateRequest(mode="docker", preset="debian"),
        holder,
    )
    assert ok.mode == "docker"
    assert ok.image == "pr-workbench-sandbox:latest"
    assert ok.docker_available is True
    assert next(p for p in ok.presets if p.id == "debian").installed is True
    assert next(p for p in ok.presets if p.id == "alpine").installed is False
