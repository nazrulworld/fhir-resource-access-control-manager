from __future__ import annotations

import base64

import pytest
from pydantic import SecretStr, ValidationError

from fracm.config import (
    ConfigurationError,
    KeySettings,
    SessionSettings,
    TokenSettings,
    UiSettings,
)
from tests.support.clients import registry_settings

KEY = SecretStr(base64.b64encode(b"k" * 32).decode())


def test_token_defaults_and_bounds() -> None:
    t = TokenSettings()
    assert (t.access_token_lifetime, t.id_token_lifetime, t.code_lifetime) == (3600, 300, 60)
    assert t.offline_refresh_lifetime == 90 * 86400
    assert t.offline_refresh_idle == 30 * 86400
    assert t.access_token_alg == "RS256"
    assert t.assertion_max_lifetime == 300
    assert t.backend_access_token_lifetime == 300
    for field, value in [
        ("code_lifetime", 61),
        ("code_lifetime", 9),
        ("access_token_lifetime", 59),
        ("access_token_lifetime", 86401),
        ("id_token_lifetime", 3601),
        ("assertion_max_lifetime", 301),
        ("backend_access_token_lifetime", 301),
        ("backend_access_token_lifetime", 59),
    ]:
        with pytest.raises(ValidationError):
            TokenSettings.model_validate({field: value})
    assert TokenSettings(code_lifetime=30).code_lifetime == 30
    assert TokenSettings(backend_access_token_lifetime=120).backend_access_token_lifetime == 120


def test_session_defaults() -> None:
    s = SessionSettings()
    assert (s.idle_timeout, s.absolute_timeout) == (1800, 43200)
    assert (s.transaction_lifetime, s.launch_lifetime) == (600, 300)
    assert s.consent_lifetime == 90 * 86400
    assert s.cookie_secure


def test_key_settings() -> None:
    k = KeySettings(master_keys={"m1": KEY}, active_master_key_id="m1")
    assert k.rsa_bits == 3072
    assert k.master_key("m1") == b"k" * 32
    with pytest.raises(ValidationError):
        KeySettings(master_keys={"m1": KEY}, active_master_key_id="m1", rsa_bits=2048)
    with pytest.raises(ConfigurationError) as info:
        KeySettings(
            master_keys={"short": SecretStr("AAAA"), "bad": SecretStr("!!")},
            active_master_key_id="missing",
        )
    assert len(info.value.problems) == 3


def test_ui_settings() -> None:
    ui = UiSettings(theme={"--fracm-color-primary": "#0050b3"})
    assert ui.default_locale == "en"
    with pytest.raises(ValidationError, match="--fracm-"):
        UiSettings(theme={"color": "red"})
    with pytest.raises(ValidationError, match="must not contain"):
        UiSettings(theme={"--fracm-bg": "red; } body {"})


def test_sections_are_optional_and_cross_checked() -> None:
    settings = registry_settings()
    assert settings.tokens == TokenSettings()
    assert settings.keys is None
    assert settings.cookie_secure
    assert not registry_settings(allow_http_loopback=True).cookie_secure
    with pytest.raises(ConfigurationError) as info:
        registry_settings(
            tokens=TokenSettings(offline_refresh_lifetime=3600, offline_refresh_idle=7200),
            session=SessionSettings(idle_timeout=7200, absolute_timeout=3600),
            ui=UiSettings(default_locale="da"),
        )
    joined = "\n".join(info.value.problems)
    assert "offline_refresh_idle" in joined
    assert "idle_timeout" in joined
    assert "default_locale" in joined
