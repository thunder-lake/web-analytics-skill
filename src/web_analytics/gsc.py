"""
[INPUT]: 依赖 urllib.parse 与 google.auth.transport.requests.AuthorizedSession / auth.get_google_credentials
[OUTPUT]: 对外提供 GscClient 与 GscSnapshot，支持多站枚举、自动分页、多维交叉、环比、Sitemap 与 URL 抽查
[POS]: Google Search Console REST API 取数引擎，原生走 requests 栈（完整支持系统代理与多线程并发）
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote

from google.auth.transport.requests import AuthorizedSession

from .auth import get_google_credentials
from .config import AppConfig

# ==============================================================================
# 常量与数据结构
# ==============================================================================

GSC_WEBMASTERS_BASE = "https://searchconsole.googleapis.com/webmasters/v3"
GSC_INSPECT_URL = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"


@dataclass
class GscSnapshot:
    """单个站点在一个周期内的完整 GSC 数据快照。"""

    site_url: str
    start_date: str
    end_date: str
    prev_start_date: str = ""
    prev_end_date: str = ""
    data_state: str = "final"
    overall: dict[str, Any] = field(default_factory=dict)
    prev_overall: dict[str, Any] = field(default_factory=dict)
    daily: list[dict[str, Any]] = field(default_factory=list)
    queries: list[dict[str, Any]] = field(default_factory=list)
    prev_queries: list[dict[str, Any]] = field(default_factory=list)
    pages: list[dict[str, Any]] = field(default_factory=list)
    prev_pages: list[dict[str, Any]] = field(default_factory=list)
    countries: list[dict[str, Any]] = field(default_factory=list)
    devices: list[dict[str, Any]] = field(default_factory=list)
    cross_rows: list[dict[str, Any]] = field(default_factory=list)
    sitemaps: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ==============================================================================
# GSC 客户端实现（原生 requests / AuthorizedSession，完整支持 HTTP/HTTPS 代理）
# ==============================================================================


class GscClient:
    """Google Search Console REST API 客户端封装。"""

    def __init__(self, cfg: AppConfig, auth_mode: str = "", session: Any = None) -> None:
        self.cfg = cfg
        if session is not None:
            self._session = session
            self.auth_mode_used = "injected"
        else:
            res = get_google_credentials(cfg, mode_override=auth_mode, allow_interactive=False)
            self.auth_mode_used = res.mode_used
            self._session = AuthorizedSession(res.credentials)

    def _get(self, url: str) -> dict[str, Any]:
        resp = self._session.get(url, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def _post(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        resp = self._session.post(url, json=payload, timeout=30)
        resp.raise_for_status()
        return resp.json()

    # --------------------------------------------------------------------------
    # 站点列表与日期探测
    # --------------------------------------------------------------------------

    def list_sites(self) -> list[dict[str, str]]:
        """返回当前 Google 凭证可访问的全部 GSC 资源列表。"""
        resp = self._get(f"{GSC_WEBMASTERS_BASE}/sites")
        entries = resp.get("siteEntry") or []
        return [
            {
                "site_url": str(item.get("siteUrl", "")),
                "permission": str(item.get("permissionLevel", "")),
            }
            for item in sorted(entries, key=lambda x: str(x.get("siteUrl", "")))
        ]

    def detect_latest_date(self, site_url: str, fresh: bool = False) -> date:
        """探测 GSC 最新有数据的日期，避免 2–3 天官方结算延迟导致空窗。"""
        today = date.today()
        probe_start = (today - timedelta(days=10)).isoformat()
        rows = self.query(
            site_url=site_url,
            start_date=probe_start,
            end_date=today.isoformat(),
            dimensions=["date"],
            max_rows=30,
            fresh=fresh,
        )
        if rows:
            latest = max(r["date"] for r in rows if r.get("date"))
            return datetime.strptime(latest, "%Y-%m-%d").date()
        return today - timedelta(days=2)

    # --------------------------------------------------------------------------
    # 自动分页核心查询
    # --------------------------------------------------------------------------

    def query(
        self,
        site_url: str,
        start_date: str,
        end_date: str,
        dimensions: list[str],
        max_rows: int = 25000,
        fresh: bool = False,
        search_type: str = "web",
    ) -> list[dict[str, Any]]:
        """自动翻页查询 Search Analytics，突破网页 CSV 的 1,000 行截断上限。"""
        collected: list[dict[str, Any]] = []
        start_row = 0
        page_size = min(25000, max(1, max_rows))
        endpoint = f"{GSC_WEBMASTERS_BASE}/sites/{quote(site_url, safe='')}/searchAnalytics/query"

        while len(collected) < max_rows:
            batch_limit = min(page_size, max_rows - len(collected))
            body: dict[str, Any] = {
                "startDate": start_date,
                "endDate": end_date,
                "dimensions": dimensions,
                "rowLimit": batch_limit,
                "startRow": start_row,
                "type": search_type,
                "dataState": "all" if fresh else "final",
            }
            resp = self._post(endpoint, body)
            raw_rows = resp.get("rows") or []
            if not raw_rows:
                break

            for row in raw_rows:
                collected.append(_normalize_row(row, dimensions))

            if len(raw_rows) < batch_limit or not dimensions:
                break
            start_row += len(raw_rows)

        return collected

    # --------------------------------------------------------------------------
    # 全维度快照（支持环比 + query×page×country×device 交叉）
    # --------------------------------------------------------------------------

    def fetch_snapshot(
        self,
        site_url: str,
        days: int | None = None,
        start_date: str = "",
        end_date: str = "",
        compare: bool = True,
        fresh: bool = False,
        include_cross: bool = True,
        include_sitemaps: bool = True,
        max_rows: int | None = None,
    ) -> GscSnapshot:
        """一次拉齐单站的 6 组核心 GSC 诊断表，供分析引擎与导出层消费。"""
        window_days = days or self.cfg.default_days
        row_cap = max_rows or self.cfg.max_rows

        if end_date:
            end_dt = datetime.strptime(end_date, "%Y-%m-%d").date()
        else:
            end_dt = self.detect_latest_date(site_url, fresh=fresh)

        if start_date:
            start_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
        else:
            start_dt = end_dt - timedelta(days=window_days - 1)

        s_str, e_str = start_dt.isoformat(), end_dt.isoformat()
        span = (end_dt - start_dt).days + 1

        overall_rows = self.query(site_url, s_str, e_str, [], max_rows=1, fresh=fresh)
        overall = overall_rows[0] if overall_rows else _empty_metrics()

        daily = sorted(
            self.query(site_url, s_str, e_str, ["date"], max_rows=max(span + 5, 400), fresh=fresh),
            key=lambda r: r.get("date", ""),
        )
        queries = self.query(site_url, s_str, e_str, ["query"], max_rows=row_cap, fresh=fresh)
        pages = self.query(site_url, s_str, e_str, ["page"], max_rows=row_cap, fresh=fresh)
        countries = self.query(site_url, s_str, e_str, ["country"], max_rows=500, fresh=fresh)
        devices = self.query(site_url, s_str, e_str, ["device"], max_rows=10, fresh=fresh)

        cross_rows: list[dict[str, Any]] = []
        if include_cross:
            cross_rows = self.query(
                site_url,
                s_str,
                e_str,
                ["query", "page", "country", "device"],
                max_rows=min(row_cap, self.cfg.cross_max_rows),
                fresh=fresh,
            )

        prev_start_str = ""
        prev_end_str = ""
        prev_overall: dict[str, Any] = {}
        prev_queries: list[dict[str, Any]] = []
        prev_pages: list[dict[str, Any]] = []
        if compare:
            prev_end_dt = start_dt - timedelta(days=1)
            prev_start_dt = prev_end_dt - timedelta(days=span - 1)
            prev_start_str, prev_end_str = prev_start_dt.isoformat(), prev_end_dt.isoformat()
            prev_ov = self.query(site_url, prev_start_str, prev_end_str, [], max_rows=1, fresh=False)
            prev_overall = prev_ov[0] if prev_ov else _empty_metrics()
            prev_queries = self.query(
                site_url, prev_start_str, prev_end_str, ["query"], max_rows=min(row_cap, 5000), fresh=False
            )
            prev_pages = self.query(
                site_url, prev_start_str, prev_end_str, ["page"], max_rows=min(row_cap, 5000), fresh=False
            )

        sitemaps: list[dict[str, Any]] = []
        if include_sitemaps:
            try:
                sitemaps = self.list_sitemaps(site_url)
            except Exception:
                sitemaps = []

        return GscSnapshot(
            site_url=site_url,
            start_date=s_str,
            end_date=e_str,
            prev_start_date=prev_start_str,
            prev_end_date=prev_end_str,
            data_state="all" if fresh else "final",
            overall=overall,
            prev_overall=prev_overall,
            daily=daily,
            queries=queries,
            prev_queries=prev_queries,
            pages=pages,
            prev_pages=prev_pages,
            countries=countries,
            devices=devices,
            cross_rows=cross_rows,
            sitemaps=sitemaps,
        )

    # --------------------------------------------------------------------------
    # Sitemap 健康状态与单 URL 收录抽查
    # --------------------------------------------------------------------------

    def list_sitemaps(self, site_url: str) -> list[dict[str, Any]]:
        """列出站点的 Sitemap 提交数、已编入索引数及错误/警告数。"""
        url = f"{GSC_WEBMASTERS_BASE}/sites/{quote(site_url, safe='')}/sitemaps"
        resp = self._get(url)
        items: list[dict[str, Any]] = []
        for sm in resp.get("sitemap") or []:
            submitted = sum(int(c.get("submitted") or 0) for c in (sm.get("contents") or []))
            indexed = sum(int(c.get("indexed") or 0) for c in (sm.get("contents") or []))
            items.append(
                {
                    "path": sm.get("path", ""),
                    "last_submitted": sm.get("lastSubmitted", ""),
                    "last_downloaded": sm.get("lastDownloaded", ""),
                    "is_pending": bool(sm.get("isPending", False)),
                    "warnings": int(sm.get("warnings") or 0),
                    "errors": int(sm.get("errors") or 0),
                    "submitted": submitted,
                    "indexed": indexed,
                }
            )
        return items

    def inspect_url(self, site_url: str, inspection_url: str, language_code: str = "zh-CN") -> dict[str, Any]:
        """调用 URL Inspection API 抽查单条网址的实时索引状态与规范网址。"""
        body = {
            "inspectionUrl": inspection_url,
            "siteUrl": site_url,
            "languageCode": language_code,
        }
        resp = self._post(GSC_INSPECT_URL, body)
        result = (resp.get("inspectionResult") or {}).get("indexStatusResult") or {}
        return {
            "url": inspection_url,
            "verdict": result.get("verdict", ""),
            "coverage_state": result.get("coverageState", ""),
            "indexing_state": result.get("indexingState", ""),
            "robots_txt_state": result.get("robotsTxtState", ""),
            "page_fetch_state": result.get("pageFetchState", ""),
            "crawled_as": result.get("crawledAs", ""),
            "last_crawl_time": result.get("lastCrawlTime", ""),
            "google_canonical": result.get("googleCanonical", ""),
            "user_canonical": result.get("userCanonical", ""),
        }


# ==============================================================================
# 内部辅助函数
# ==============================================================================


def _empty_metrics() -> dict[str, Any]:
    return {"clicks": 0, "impressions": 0, "ctr": 0.0, "position": 0.0}


def _normalize_row(row: dict[str, Any], dimensions: list[str]) -> dict[str, Any]:
    item: dict[str, Any] = {}
    keys = row.get("keys") or []
    for idx, dim in enumerate(dimensions):
        item[dim] = keys[idx] if idx < len(keys) else ""
    item["clicks"] = int(round(float(row.get("clicks", 0))))
    item["impressions"] = int(round(float(row.get("impressions", 0))))
    item["ctr"] = round(float(row.get("ctr", 0.0)), 6)
    item["position"] = round(float(row.get("position", 0.0)), 2)
    return item
