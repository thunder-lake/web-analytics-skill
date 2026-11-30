"""
[INPUT]: 依赖 os/pathlib/re/urllib/dataclasses 标准库，依赖 dotenv 与 yaml 解析本地配置
[OUTPUT]: 对外提供 SiteConfig/AppConfig/normalize_domain/load_config/save_sites_config/resolve_site
[POS]: 全局配置与凭证路径的单一真相源，被 auth/gsc/bing/ga4/cli 共同消费
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from dotenv import load_dotenv

# ==============================================================================
# 数据结构定义
# ==============================================================================


@dataclass(frozen=True)
class SiteConfig:
    """单个逻辑站点在 GSC / Bing / GA4 中的统一映射。"""

    key: str
    gsc: str = ""
    bing: str = ""
    ga4: str = ""
    launch_date: str = ""
    auth_mode: str = ""  # 空字符串表示继承全局 defaults.auth_mode


@dataclass
class AppConfig:
    """运行期全局配置，所有密钥路径收口于 config_dir（默认 ~/.config/web-analytics）。"""

    config_dir: Path
    auth_mode: str = "auto"  # auto | oauth | service_account
    client_secret_file: Path = field(init=False)
    token_file: Path = field(init=False)
    service_account_file: Path = field(init=False)
    bing_api_key: str = ""
    default_days: int = 28
    max_rows: int = 25000
    cross_max_rows: int = 25000
    export_dir: Path = field(default_factory=lambda: Path("./exports"))
    sites: dict[str, SiteConfig] = field(default_factory=dict)
    analyzers_enabled: list[str] = field(default_factory=list)
    analyzers_disabled: list[str] = field(default_factory=list)
    analyzer_params: dict[str, dict[str, Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.client_secret_file = _resolve_path(
            os.environ.get("GOOGLE_CLIENT_SECRET_FILE"),
            self.config_dir / "client_secret.json",
        )
        self.token_file = _resolve_path(
            os.environ.get("GOOGLE_TOKEN_FILE"),
            self.config_dir / "token.json",
        )
        self.service_account_file = _resolve_path(
            os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE"),
            self.config_dir / "service_account.json",
        )

    @property
    def config_file(self) -> Path:
        return self.config_dir / "config.yaml"

    @property
    def env_file(self) -> Path:
        return self.config_dir / ".env"

    @property
    def custom_analyzers_dir(self) -> Path:
        return self.config_dir / "analyzers"


# ==============================================================================
# 域名标准化与路径解析
# ==============================================================================


def _resolve_path(override: str | None, default: Path) -> Path:
    if override and override.strip():
        return Path(override.strip()).expanduser()
    return default


def normalize_domain(raw: str) -> str:
    """将 sc-domain:example.com / https://www.example.com/ 归一化为裸域名 example.com。"""
    text = raw.strip().lower()
    if text.startswith("sc-domain:"):
        text = text[len("sc-domain:") :]
    if "://" in text:
        text = urlparse(text).netloc or text
    text = text.split("/")[0].split(":")[0]
    return text[4:] if text.startswith("www.") else text


def domain_to_key(raw: str) -> str:
    """把域名转为合法的短别名，例如 7dstest.app -> 7dstest-app（或保留字母数字短横线）。"""
    host = normalize_domain(raw)
    return re.sub(r"[^a-z0-9.-]+", "-", host).strip("-")


def get_config_dir(override: str | Path | None = None) -> Path:
    """解析统一配置目录，优先顺序：函数参数 > 环境变量 > ~/.config/web-analytics。"""
    if override:
        return Path(override).expanduser()
    env_dir = os.environ.get("WEB_ANALYTICS_CONFIG_DIR")
    if env_dir and env_dir.strip():
        return Path(env_dir.strip()).expanduser()
    return Path.home() / ".config" / "web-analytics"


# ==============================================================================
# 配置加载与写入
# ==============================================================================


def load_config(config_dir: str | Path | None = None) -> AppConfig:
    """加载 .env 与 config.yaml，环境变量优先级高于 YAML 默认值。"""
    base_dir = get_config_dir(config_dir)

    # 先加载配置目录 .env，再兼容当前工作目录 .env（不覆盖已有 shell 环境变量）
    for env_path in (base_dir / ".env", Path.cwd() / ".env"):
        if env_path.is_file():
            load_dotenv(env_path, override=False)

    raw_yaml: dict[str, Any] = {}
    yaml_path = base_dir / "config.yaml"
    if yaml_path.is_file():
        loaded = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            raw_yaml = loaded

    defaults = raw_yaml.get("defaults") or {}
    analyzers = raw_yaml.get("analyzers") or {}

    auth_mode = (
        os.environ.get("WEB_ANALYTICS_AUTH_MODE")
        or str(defaults.get("auth_mode") or "auto")
    ).strip().lower()

    export_raw = os.environ.get("WEB_ANALYTICS_EXPORT_DIR") or defaults.get("export_dir") or "./exports"
    sites = _parse_sites(raw_yaml.get("sites") or {})

    return AppConfig(
        config_dir=base_dir,
        auth_mode=auth_mode,
        bing_api_key=os.environ.get("BING_API_KEY", "").strip(),
        default_days=int(defaults.get("days", 28)),
        max_rows=int(defaults.get("max_rows", 25000)),
        cross_max_rows=int(defaults.get("cross_max_rows", 25000)),
        export_dir=Path(str(export_raw)).expanduser(),
        sites=sites,
        analyzers_enabled=list(analyzers.get("enabled") or []),
        analyzers_disabled=list(analyzers.get("disabled") or []),
        analyzer_params=dict(analyzers.get("params") or {}),
    )


def _parse_sites(raw_sites: dict[str, Any]) -> dict[str, SiteConfig]:
    result: dict[str, SiteConfig] = {}
    for key, val in raw_sites.items():
        if not isinstance(val, dict):
            continue
        result[str(key)] = SiteConfig(
            key=str(key),
            gsc=str(val.get("gsc") or "").strip(),
            bing=str(val.get("bing") or "").strip(),
            ga4=str(val.get("ga4") or "").strip(),
            launch_date=str(val.get("launch_date") or "").strip(),
            auth_mode=str(val.get("auth_mode") or "").strip().lower(),
        )
    return result


def resolve_site(cfg: AppConfig, target: str) -> SiteConfig:
    """按别名、完整 GSC URL 或裸域名解析站点；未登记时按域名自动推导默认映射。"""
    needle = target.strip()
    if needle in cfg.sites:
        return cfg.sites[needle]

    norm = normalize_domain(needle)
    for site in cfg.sites.values():
        candidates = {
            site.key.lower(),
            normalize_domain(site.gsc) if site.gsc else "",
            normalize_domain(site.bing) if site.bing else "",
        }
        if norm and norm in candidates:
            return site

    # 未在 config.yaml 中配置时，允许直接传域名即时查询（零阻塞）
    gsc_url = needle if needle.startswith(("sc-domain:", "http://", "https://")) else f"sc-domain:{norm}"
    bing_url = needle if needle.startswith(("http://", "https://")) else f"https://{norm}/"
    return SiteConfig(key=domain_to_key(norm), gsc=gsc_url, bing=bing_url)


def save_sites_config(cfg: AppConfig, merged_sites: dict[str, SiteConfig]) -> Path:
    """将合并后的站点映射写回 ~/.config/web-analytics/config.yaml，保留其他用户配置。"""
    cfg.config_dir.mkdir(parents=True, exist_ok=True)
    existing: dict[str, Any] = {}
    if cfg.config_file.is_file():
        loaded = yaml.safe_load(cfg.config_file.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            existing = loaded

    existing.setdefault(
        "defaults",
        {
            "days": cfg.default_days,
            "auth_mode": cfg.auth_mode,
            "max_rows": cfg.max_rows,
            "cross_max_rows": cfg.cross_max_rows,
            "export_dir": str(cfg.export_dir),
        },
    )

    sites_payload: dict[str, dict[str, str]] = {}
    for key in sorted(merged_sites):
        s = merged_sites[key]
        entry: dict[str, str] = {"gsc": s.gsc, "bing": s.bing, "ga4": s.ga4}
        if s.launch_date:
            entry["launch_date"] = s.launch_date
        if s.auth_mode:
            entry["auth_mode"] = s.auth_mode
        sites_payload[key] = entry

    existing["sites"] = sites_payload
    cfg.config_file.write_text(
        yaml.safe_dump(existing, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return cfg.config_file
