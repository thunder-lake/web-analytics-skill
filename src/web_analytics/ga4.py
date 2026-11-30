"""
[INPUT]: 依赖 requests、google.auth.transport.requests 与 auth.get_google_credentials
[OUTPUT]: 对外提供 Ga4Client 与 Ga4Snapshot，支持全盘、日趋势、来源、国家与自然搜索着陆页质量分析
[POS]: Google Analytics 4 可选增强引擎，复用统一双模式 Google 凭证，站点未配置 GA4 时优雅跳过
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import requests
from google.auth.transport.requests import Request as GoogleAuthRequest

from .auth import get_google_credentials
from .config import AppConfig

# ==============================================================================
# 数据结构定义
# ==============================================================================

GA4_ENDPOINT_TMPL = "https://analyticsdata.googleapis.com/v1beta/properties/{property_id}:runReport"


@dataclass
class Ga4Snapshot:
    """单站 GA4 数据快照（着重补充进站后的自然搜索质量指标）。"""

    property_id: str
    start_date: str
    end_date: str
    summary: dict[str, Any] = field(default_factory=dict)
    daily: list[dict[str, Any]] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    countries: list[dict[str, Any]] = field(default_factory=list)
    organic_pages: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ==============================================================================
# GA4 客户端实现
# ==============================================================================


class Ga4Client:
    """GA4 Data API v1beta 客户端，透明兼容 OAuth 2.0 与 Service Account。"""

    def __init__(self, cfg: AppConfig, auth_mode: str = "", session: Any = None, token: str = "") -> None:
        self.cfg = cfg
        self._session = session or requests
        self._static_token = token
        self._creds = None
        if not token:
            res = get_google_credentials(cfg, mode_override=auth_mode, allow_interactive=False)
            self._creds = res.credentials
            self.auth_mode_used = res.mode_used
        else:
            self.auth_mode_used = "injected"

    def _headers(self) -> dict[str, str]:
        if self._static_token:
            token = self._static_token
        else:
            if not self._creds.valid or not self._creds.token:
                self._creds.refresh(GoogleAuthRequest())
            token = self._creds.token
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def run_report(
        self,
        property_id: str,
        start_date: str,
        end_date: str,
        metrics: list[str],
        dimensions: list[str] | None = None,
        dimension_filter: dict[str, Any] | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {
            "dateRanges": [{"startDate": start_date, "endDate": end_date}],
            "metrics": [{"name": m} for m in metrics],
            "limit": limit,
        }
        if dimensions:
            payload["dimensions"] = [{"name": d} for d in dimensions]
        if dimension_filter:
            payload["dimensionFilter"] = dimension_filter

        url = GA4_ENDPOINT_TMPL.format(property_id=property_id)
        resp = self._session.post(url, headers=self._headers(), json=payload, timeout=30)
        resp.raise_for_status()
        raw_rows = resp.json().get("rows") or []

        parsed: list[dict[str, Any]] = []
        dims = dimensions or []
        for row in raw_rows:
            item: dict[str, Any] = {}
            for idx, d_name in enumerate(dims):
                item[d_name] = row.get("dimensionValues", [{}])[idx].get("value", "")
            for idx, m_name in enumerate(metrics):
                raw_val = row.get("metricValues", [{}])[idx].get("value", "0")
                item[m_name] = float(raw_val)
            parsed.append(item)
        return parsed

    def fetch_snapshot(
        self,
        property_id: str,
        days: int | None = None,
        start_date: str = "",
        end_date: str = "",
    ) -> Ga4Snapshot:
        """拉取 GA4 总览、日趋势、来源、国家与 Organic Search 着陆页质量。"""
        window_days = days or self.cfg.default_days
        end_dt = (
            datetime.strptime(end_date, "%Y-%m-%d").date()
            if end_date
            else date.today() - timedelta(days=1)
        )
        start_dt = (
            datetime.strptime(start_date, "%Y-%m-%d").date()
            if start_date
            else end_dt - timedelta(days=window_days - 1)
        )
        s_str, e_str = start_dt.isoformat(), end_dt.isoformat()

        summary_rows = self.run_report(
            property_id,
            s_str,
            e_str,
            ["sessions", "totalUsers", "screenPageViews", "bounceRate", "engagementRate", "averageSessionDuration"],
            limit=1,
        )
        summary = summary_rows[0] if summary_rows else {}

        daily_raw = self.run_report(
            property_id, s_str, e_str, ["sessions", "totalUsers", "screenPageViews"], ["date"], limit=400
        )
        daily = sorted(
            [
                {
                    "date": _fmt_ga4_date(r["date"]),
                    "sessions": int(r["sessions"]),
                    "users": int(r["totalUsers"]),
                    "pageviews": int(r["screenPageViews"]),
                }
                for r in daily_raw
            ],
            key=lambda x: x["date"],
        )

        sources = self.run_report(
            property_id, s_str, e_str, ["sessions", "totalUsers", "engagementRate"], ["sessionSourceMedium"], limit=20
        )
        countries = self.run_report(
            property_id, s_str, e_str, ["sessions", "totalUsers"], ["country"], limit=20
        )

        organic_filter = {
            "filter": {
                "fieldName": "sessionDefaultChannelGroup",
                "stringFilter": {"matchType": "EXACT", "value": "Organic Search"},
            }
        }
        organic_pages = self.run_report(
            property_id,
            s_str,
            e_str,
            ["sessions", "totalUsers", "bounceRate", "engagementRate", "averageSessionDuration"],
            ["landingPagePlusQueryString"],
            dimension_filter=organic_filter,
            limit=50,
        )

        return Ga4Snapshot(
            property_id=property_id,
            start_date=s_str,
            end_date=e_str,
            summary=summary,
            daily=daily,
            sources=sources,
            countries=countries,
            organic_pages=organic_pages,
        )


def _fmt_ga4_date(raw: str) -> str:
    if len(raw) == 8 and raw.isdigit():
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
    return raw
