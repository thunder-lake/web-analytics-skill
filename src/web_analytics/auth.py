"""
[INPUT]: 依赖 google.oauth2 / google_auth_oauthlib 与 config.AppConfig
[OUTPUT]: 对外提供 AuthError / AuthResolution / get_google_credentials / login_google_oauth / check_auth_status
[POS]: Google 统一认证层，支持 OAuth 2.0 桌面端与 Service Account 双模式及自动兜底切换
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any

from google.auth.credentials import Credentials as BaseCredentials
from google.auth.transport.requests import Request
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials as OAuthCredentials
from google_auth_oauthlib.flow import InstalledAppFlow

from .config import AppConfig

# ==============================================================================
# Scope 与异常定义
# ==============================================================================

GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/webmasters.readonly",
    "https://www.googleapis.com/auth/analytics.readonly",
]


class AuthError(RuntimeError):
    """认证凭证缺失、过期或校验失败。"""


@dataclass(frozen=True)
class AuthResolution:
    """实际生效的 Google 凭证及其来源说明。"""

    credentials: BaseCredentials
    mode_used: str  # "oauth" | "service_account"
    fallback_reason: str = ""


# ==============================================================================
# OAuth 2.0 与 Service Account 凭证构建
# ==============================================================================


def _load_service_account_creds(cfg: AppConfig) -> BaseCredentials:
    path = cfg.service_account_file
    if not path.is_file():
        raise AuthError(
            f"未找到 Service Account 凭证文件：{path}\n"
            "请在 Google Cloud Console -> IAM 与管理 -> 服务账号 中创建 JSON 密钥，"
            f"保存为 {path}，并将服务账号邮箱添加到 GSC（受限权限）/ GA4（查看者）。"
        )
    return service_account.Credentials.from_service_account_file(str(path), scopes=GOOGLE_SCOPES)


def _try_load_oauth_creds(cfg: AppConfig, allow_interactive: bool) -> OAuthCredentials:
    creds: OAuthCredentials | None = None
    if cfg.token_file.is_file():
        try:
            creds = OAuthCredentials.from_authorized_user_file(str(cfg.token_file), GOOGLE_SCOPES)
        except Exception as exc:
            raise AuthError(f"读取 OAuth token 失败（{cfg.token_file}）：{exc}") from exc

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            _save_oauth_token(cfg, creds)
            return creds
        except Exception as exc:
            raise AuthError(
                f"OAuth token 刷新失败（若 GCP 应用处于 Testing 测试态，refresh_token 每 7 天会过期）：{exc}"
            ) from exc

    if not allow_interactive:
        raise AuthError(
            f"未找到有效 OAuth token（{cfg.token_file}）。请先运行 `web-analytics auth login` 完成一次授权。"
        )

    return login_google_oauth(cfg)


def _save_oauth_token(cfg: AppConfig, creds: OAuthCredentials) -> None:
    cfg.token_file.parent.mkdir(parents=True, exist_ok=True)
    cfg.token_file.write_text(creds.to_json(), encoding="utf-8")


def login_google_oauth(cfg: AppConfig, *, open_browser: bool = True) -> OAuthCredentials:
    """主动拉起本地浏览器执行一次 OAuth 2.0 桌面端登录并落盘 token.json。"""
    if not cfg.client_secret_file.is_file():
        raise AuthError(
            f"未找到 OAuth 客户端凭证：{cfg.client_secret_file}\n"
            "获取步骤：\n"
            "  1. 打开 Google Cloud Console -> 启用 Search Console API 与 Google Analytics Data API\n"
            "  2. 配置 OAuth 同意屏幕（加入自己邮箱为测试用户，或发布应用避免 7 天过期）\n"
            "  3. 创建凭据 -> OAuth 客户端 ID（类型选 Desktop app）-> 下载 JSON\n"
            f"  4. 保存到 {cfg.client_secret_file}"
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(cfg.client_secret_file), GOOGLE_SCOPES)
    creds = flow.run_local_server(port=0, open_browser=open_browser)
    _save_oauth_token(cfg, creds)
    return creds


# ==============================================================================
# 双模式统一调度（OAuth 优先 + Service Account 兜底）
# ==============================================================================


def get_google_credentials(
    cfg: AppConfig,
    mode_override: str = "",
    allow_interactive: bool = False,
) -> AuthResolution:
    """
    获取 Google 凭证：
    - oauth: 严格走 OAuth 2.0
    - service_account: 严格走 Service Account
    - auto: 优先 OAuth 2.0（一次登录通吃全部站点）；若 OAuth 不可用或刷新失效且存在
            service_account.json，则自动无感回退到 Service Account，避免 7 天过期中断。
    """
    mode = (mode_override or cfg.auth_mode or "auto").strip().lower()
    if mode == "service_account":
        return AuthResolution(_load_service_account_creds(cfg), "service_account")
    if mode == "oauth":
        return AuthResolution(_try_load_oauth_creds(cfg, allow_interactive), "oauth")
    if mode != "auto":
        raise AuthError(f"不支持的 auth_mode：{mode}（仅支持 auto / oauth / service_account）")

    # auto 模式：优先 OAuth（若 token 或 client_secret 可用），失败则回退 Service Account
    oauth_err = ""
    if cfg.token_file.is_file() or (allow_interactive and cfg.client_secret_file.is_file()):
        try:
            return AuthResolution(_try_load_oauth_creds(cfg, allow_interactive), "oauth")
        except AuthError as exc:
            oauth_err = str(exc)

    if cfg.service_account_file.is_file():
        if oauth_err:
            print(f"[auth] OAuth 暂不可用，已自动切换 Service Account 兜底：{oauth_err}", file=sys.stderr)
        return AuthResolution(
            _load_service_account_creds(cfg),
            "service_account",
            fallback_reason=oauth_err,
        )

    detail = f"OAuth 失败：{oauth_err}" if oauth_err else "未检测到 token.json 或 service_account.json"
    raise AuthError(
        f"Google 认证未就绪（{detail}）。\n"
        f"配置目录：{cfg.config_dir}\n"
        "任选其一（推荐两者同时配齐，实现自动兜底）：\n"
        f"  • OAuth 2.0：放置 {cfg.client_secret_file} 后运行 `web-analytics auth login`\n"
        f"  • Service Account：放置 {cfg.service_account_file}"
    )


def check_auth_status(cfg: AppConfig) -> dict[str, Any]:
    """检查 OAuth 2.0、Service Account 与 Bing API Key 的就绪状态。"""
    sa_email = ""
    if cfg.service_account_file.is_file():
        try:
            sa_email = json.loads(cfg.service_account_file.read_text(encoding="utf-8")).get("client_email", "")
        except Exception:
            sa_email = "<JSON 解析失败>"

    google_ok = False
    google_mode = ""
    google_error = ""
    fallback_reason = ""
    try:
        res = get_google_credentials(cfg, allow_interactive=False)
        google_ok = True
        google_mode = res.mode_used
        fallback_reason = res.fallback_reason
    except AuthError as exc:
        google_error = str(exc)

    bing_ok = bool(cfg.bing_api_key and cfg.bing_api_key != "your_bing_api_key_here")

    return {
        "config_dir": str(cfg.config_dir),
        "auth_mode_setting": cfg.auth_mode,
        "google": {
            "ready": google_ok,
            "active_mode": google_mode,
            "fallback_reason": fallback_reason,
            "error": google_error,
            "client_secret_exists": cfg.client_secret_file.is_file(),
            "token_exists": cfg.token_file.is_file(),
            "service_account_exists": cfg.service_account_file.is_file(),
            "service_account_email": sa_email,
        },
        "bing": {
            "ready": bing_ok,
            "key_preview": f"{cfg.bing_api_key[:6]}..." if bing_ok else "",
        },
    }
