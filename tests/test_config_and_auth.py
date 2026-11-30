"""
[INPUT]: 依赖 pytest 与 web_analytics.config / web_analytics.auth
[OUTPUT]: 验证配置目录隔离、域名归一化、多站写入与 Google 双认证自动兜底逻辑
[POS]: tests/ 的配置与认证单元测试套件
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from web_analytics.auth import AuthError, check_auth_status, get_google_credentials
from web_analytics.config import SiteConfig, load_config, normalize_domain, resolve_site, save_sites_config


def test_normalize_domain_variants():
    assert normalize_domain("sc-domain:7dstest.app") == "7dstest.app"
    assert normalize_domain("https://www.7dstest.app/vi/test") == "7dstest.app"
    assert normalize_domain("http://7dstest.app/") == "7dstest.app"


def test_config_roundtrip_and_site_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("BING_API_KEY", raising=False)
    (tmp_path / ".env").write_text("BING_API_KEY=test_bing_key_123\nWEB_ANALYTICS_AUTH_MODE=auto\n", encoding="utf-8")

    cfg = load_config(tmp_path)
    assert cfg.bing_api_key == "test_bing_key_123"
    assert cfg.auth_mode == "auto"

    sites = {
        "7dstest": SiteConfig(key="7dstest", gsc="sc-domain:7dstest.app", bing="https://7dstest.app/"),
    }
    save_sites_config(cfg, sites)

    reloaded = load_config(tmp_path)
    assert "7dstest" in reloaded.sites
    # 支持按短别名、完整 sc-domain 或裸域名解析
    assert resolve_site(reloaded, "7dstest").gsc == "sc-domain:7dstest.app"
    assert resolve_site(reloaded, "7dstest.app").key == "7dstest"
    assert resolve_site(reloaded, "https://www.7dstest.app/").key == "7dstest"
    # 未登记域名支持即传即查
    adhoc = resolve_site(reloaded, "newsite.com")
    assert adhoc.gsc == "sc-domain:newsite.com"
    assert adhoc.bing == "https://newsite.com/"


def test_dual_auth_auto_fallback_to_service_account(tmp_path: Path):
    (tmp_path / "token.json").write_text('{"expired": true}', encoding="utf-8")
    (tmp_path / "service_account.json").write_text('{"client_email": "bot@test.iam.gserviceaccount.com"}', encoding="utf-8")
    cfg = load_config(tmp_path)

    fake_sa_creds = MagicMock(name="sa_creds")
    with (
        patch("web_analytics.auth._try_load_oauth_creds", side_effect=AuthError("OAuth 7天过期")),
        patch("web_analytics.auth._load_service_account_creds", return_value=fake_sa_creds),
    ):
        res = get_google_credentials(cfg, mode_override="auto")
        assert res.mode_used == "service_account"
        assert "7天过期" in res.fallback_reason
        assert res.credentials is fake_sa_creds

        status = check_auth_status(cfg)
        assert status["google"]["ready"] is True
        assert status["google"]["active_mode"] == "service_account"
        assert status["google"]["service_account_email"] == "bot@test.iam.gserviceaccount.com"


def test_dual_auth_explicit_oauth_does_not_fallback(tmp_path: Path):
    (tmp_path / "service_account.json").write_text("{}", encoding="utf-8")
    cfg = load_config(tmp_path)
    with patch("web_analytics.auth._try_load_oauth_creds", side_effect=AuthError("oauth missing")):
        with pytest.raises(AuthError, match="oauth missing"):
            get_google_credentials(cfg, mode_override="oauth")
