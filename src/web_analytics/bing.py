"""
[INPUT]: 依赖 requests 与 config.AppConfig（读取 BING_API_KEY）
[OUTPUT]: 对外提供 BingClient / BingSnapshot / parse_bing_date，支持多站枚举、日趋势、词/页、抓取统计与关键词搜索量
[POS]: Bing Webmaster Tools 官方 JSON API 取数引擎，补齐日趋势与抓取监控并支持时间窗口对齐
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import requests

from .config import AppConfig

# ==============================================================================
# 常量与数据结构
# ==============================================================================

BING_API_BASE = "https://ssl.bing.com/webmaster/api.svc/json/"
_MS_DATE_RE = re.compile(r"/Date\((-?\d+)(?:[+-]\d{4})?\)/")


class BingError(RuntimeError):
    """Bing Webmaster API 配置缺失或请求失败。"""


@dataclass
class BingSnapshot:
    """单站 Bing Webmaster 数据快照（已按目标日期窗口过滤聚合）。"""

    site_url: str
    start_date: str
    end_date: str
    overall: dict[str, Any] = field(default_factory=dict)
    daily: list[dict[str, Any]] = field(default_factory=list)
    queries: list[dict[str, Any]] = field(default_factory=list)
    pages: list[dict[str, Any]] = field(default_factory=list)
    crawl: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ==============================================================================
# 日期解析（兼容微软 JSON /Date(ms-0800)/ 格式）
# ==============================================================================


def parse_bing_date(raw: Any) -> str:
    """把 Bing 返回的 /Date(1700000000000-0800)/ 或 ISO 字符串统一转为 YYYY-MM-DD。"""
    if not raw:
        return ""
    text = str(raw).strip()
    match = _MS_DATE_RE.search(text)
    if match:
        ms = int(match.group(1))
        dt = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
        return dt.strftime("%Y-%m-%d")
    return text[:10]


# ==============================================================================
# Bing 客户端实现
# ==============================================================================


class BingClient:
    """Bing Webmaster JSON API 客户端。"""

    def __init__(self, cfg: AppConfig, session: Any = None) -> None:
        self.cfg = cfg
        self.api_key = cfg.bing_api_key
        if not self.api_key or self.api_key == "your_bing_api_key_here":
            raise BingError(
                "未配置有效的 BING_API_KEY。\n"
                "请在 Bing Webmaster Tools -> 右上角设置 -> API 访问 -> API 密钥 生成 Key，"
                f"写入 {cfg.env_file} 中的 BING_API_KEY=..."
            )
        self._session = session or requests

    def _get(self, endpoint: str, params: dict[str, Any] | None = None) -> Any:
        query = dict(params or {})
        query["apikey"] = self.api_key
        qs = "&".join(f"{k}={quote(str(v), safe='')}" for k, v in query.items())
        url = f"{BING_API_BASE}{endpoint}?{qs}"
        resp = self._session.get(url, timeout=30)
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("d", [])

    def list_sites(self) -> list[dict[str, Any]]:
        """自动枚举 Bing 账号下所有已验证站点。"""
        rows = self._get("GetUserSites") or []
        return [
            {
                "site_url": str(r.get("Url", "")),
                "is_verified": bool(r.get("IsVerified", False)),
            }
            for r in sorted(rows, key=lambda x: str(x.get("Url", "")))
        ]

    def fetch_keyword_stats(
        self,
        query: str,
        country: str = "us",
        language: str = "en-US",
    ) -> list[dict[str, Any]]:
        """查询 Bing 官方关键词月度搜索曝光（Exact / Broad）。"""
        rows = self._get(
            "GetKeywordStats",
            {"q": query, "country": country, "language": language},
        ) or []
        latest_by_kw: dict[str, dict[str, Any]] = {}
        for row in rows:
            kw = str(row.get("Query", "")).strip()
            if not kw:
                continue
            d_str = parse_bing_date(row.get("Date"))
            prev = latest_by_kw.get(kw)
            if prev is None or d_str >= prev["date"]:
                latest_by_kw[kw] = {
                    "query": kw,
                    "date": d_str,
                    "impressions": int(row.get("Impressions") or 0),
                    "broad_impressions": int(row.get("BroadImpressions") or 0),
                }
        return sorted(latest_by_kw.values(), key=lambda x: -x["impressions"])

    def fetch_snapshot(
        self,
        site_url: str,
        days: int | None = None,
        start_date: str = "",
        end_date: str = "",
    ) -> BingSnapshot:
        """一次拉取并按目标日期窗口过滤 Bing 的日趋势、查询词、页面与抓取统计。"""
        window_days = days or self.cfg.default_days
        end_dt = datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else date.today()
        start_dt = (
            datetime.strptime(start_date, "%Y-%m-%d").date()
            if start_date
            else end_dt - timedelta(days=window_days - 1)
        )
        s_str, e_str = start_dt.isoformat(), end_dt.isoformat()

        daily = self._fetch_daily(site_url, s_str, e_str)
        queries = self._fetch_aggregated("GetQueryStats", site_url, "query", s_str, e_str)
        pages = self._fetch_aggregated("GetPageStats", site_url, "page", s_str, e_str)
        crawl = self._fetch_crawl(site_url, s_str, e_str)

        # 以日趋势或页面聚合计算总盘
        base = daily or pages
        total_clicks = sum(int(r.get("clicks", 0)) for r in base)
        total_impr = sum(int(r.get("impressions", 0)) for r in base)
        overall = {
            "clicks": total_clicks,
            "impressions": total_impr,
            "ctr": round(total_clicks / total_impr, 6) if total_impr else 0.0,
        }

        return BingSnapshot(
            site_url=site_url,
            start_date=s_str,
            end_date=e_str,
            overall=overall,
            daily=daily,
            queries=queries,
            pages=pages,
            crawl=crawl,
        )

    # --------------------------------------------------------------------------
    # 内部数据清洗与窗口过滤
    # --------------------------------------------------------------------------

    def _fetch_daily(self, site_url: str, start_date: str, end_date: str) -> list[dict[str, Any]]:
        try:
            rows = self._get("GetRankAndTrafficStats", {"siteUrl": site_url}) or []
        except Exception:
            return []

        result: list[dict[str, Any]] = []
        for row in rows:
            d_str = parse_bing_date(row.get("Date"))
            if d_str and not (start_date <= d_str <= end_date):
                continue
            clicks = int(row.get("Clicks") or 0)
            impr = int(row.get("Impressions") or 0)
            result.append(
                {
                    "date": d_str,
                    "clicks": clicks,
                    "impressions": impr,
                    "ctr": round(clicks / impr, 6) if impr else 0.0,
                }
            )
        return sorted(result, key=lambda x: x["date"])

    def _fetch_aggregated(
        self,
        endpoint: str,
        site_url: str,
        key_name: str,
        start_date: str,
        end_date: str,
    ) -> list[dict[str, Any]]:
        rows = self._get(endpoint, {"siteUrl": site_url}) or []
        acc: dict[str, dict[str, float]] = defaultdict(
            lambda: {"clicks": 0.0, "impressions": 0.0, "pos_weighted": 0.0, "pos_weight": 0.0}
        )
        for row in rows:
            d_str = parse_bing_date(row.get("Date"))
            if d_str and not (start_date <= d_str <= end_date):
                continue
            key = str(row.get("Query") or "").strip()
            if not key:
                continue
            clicks = int(row.get("Clicks") or 0)
            impr = int(row.get("Impressions") or 0)
            avg_pos = float(row.get("AvgImpressionPosition") or row.get("AvgClickPosition") or 0.0)
            bucket = acc[key]
            bucket["clicks"] += clicks
            bucket["impressions"] += impr
            if avg_pos > 0 and impr > 0:
                bucket["pos_weighted"] += avg_pos * impr
                bucket["pos_weight"] += impr

        items: list[dict[str, Any]] = []
        for key, b in acc.items():
            clicks = int(b["clicks"])
            impr = int(b["impressions"])
            pos = round(b["pos_weighted"] / b["pos_weight"], 2) if b["pos_weight"] > 0 else 0.0
            items.append(
                {
                    key_name: key,
                    "clicks": clicks,
                    "impressions": impr,
                    "ctr": round(clicks / impr, 6) if impr else 0.0,
                    "position": pos,
                }
            )
        return sorted(items, key=lambda x: (-x["clicks"], -x["impressions"]))

    def _fetch_crawl(self, site_url: str, start_date: str, end_date: str) -> list[dict[str, Any]]:
        try:
            rows = self._get("GetCrawlStats", {"siteUrl": site_url}) or []
        except Exception:
            return []
        result: list[dict[str, Any]] = []
        for row in rows:
            d_str = parse_bing_date(row.get("Date"))
            if d_str and not (start_date <= d_str <= end_date):
                continue
            result.append(
                {
                    "date": d_str,
                    "crawled_pages": int(row.get("CrawledPages") or 0),
                    "crawl_errors": int(row.get("CrawlErrors") or 0),
                    "in_index": int(row.get("InIndex") or 0),
                    "blocked_by_robots": int(row.get("BlockedByRobotsTxt") or 0),
                    "code_4xx": int(row.get("Code4xx") or 0),
                    "code_5xx": int(row.get("Code5xx") or 0),
                }
            )
        return sorted(result, key=lambda x: x["date"])
