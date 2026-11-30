"""
[INPUT]: 依赖 pytest 与 web_analytics.gsc / web_analytics.bing / web_analytics.ga4
[OUTPUT]: 验证 GSC 自动分页/交叉/环比/Sitemap/Inspect、Bing 日期解析与窗口过滤、GA4 报告解析
[POS]: tests/ 的 API 客户端 Mock 单元测试套件
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from web_analytics.bing import BingClient, parse_bing_date
from web_analytics.config import load_config
from web_analytics.ga4 import Ga4Client
from web_analytics.gsc import GscClient


def test_parse_bing_microsoft_date():
    assert parse_bing_date("/Date(1763596800000-0800)/") == "2025-11-20"
    assert parse_bing_date("2026-11-25T00:00:00Z") == "2026-11-25"
    assert parse_bing_date("") == ""


def test_gsc_pagination_and_snapshot(tmp_path: Path):
    cfg = load_config(tmp_path)

    session = MagicMock()

    def fake_get(url: str, timeout: int = 30):
        resp = MagicMock()
        if url.endswith("/sites"):
            resp.json.return_value = {
                "siteEntry": [{"siteUrl": "sc-domain:7dstest.app", "permissionLevel": "siteOwner"}]
            }
        elif url.endswith("/sitemaps"):
            resp.json.return_value = {
                "sitemap": [
                    {
                        "path": "https://7dstest.app/sitemap.xml",
                        "errors": 0,
                        "warnings": 0,
                        "contents": [{"type": "web", "submitted": "44", "indexed": "19"}],
                    }
                ]
            }
        return resp

    def fake_post(url: str, json: dict, timeout: int = 30):
        resp = MagicMock()
        if "urlInspection" in url:
            resp.json.return_value = {
                "inspectionResult": {
                    "indexStatusResult": {
                        "verdict": "PASS",
                        "coverageState": "Submitted and indexed",
                        "googleCanonical": "https://7dstest.app/",
                    }
                }
            }
            return resp
        dims = json.get("dimensions") or []
        if not dims:
            resp.json.return_value = {"rows": [{"clicks": 40, "impressions": 1007, "ctr": 0.0397, "position": 9.9}]}
        elif dims == ["date"]:
            resp.json.return_value = {
                "rows": [
                    {"keys": ["2026-11-24"], "clicks": 9, "impressions": 235, "ctr": 0.038, "position": 10.9},
                    {"keys": ["2026-11-25"], "clicks": 18, "impressions": 493, "ctr": 0.0365, "position": 9.1},
                ]
            }
        elif dims == ["query"]:
            resp.json.return_value = {
                "rows": [
                    {"keys": ["тест на 7 добродетелей"], "clicks": 3, "impressions": 243, "ctr": 0.0123, "position": 8.02}
                ]
            }
        elif dims == ["page"]:
            resp.json.return_value = {
                "rows": [
                    {"keys": ["https://7dstest.app/ru/test-7-dobrodetelei"], "clicks": 3, "impressions": 243, "ctr": 0.0123, "position": 8.02}
                ]
            }
        elif dims == ["query", "page", "country", "device"]:
            resp.json.return_value = {
                "rows": [
                    {
                        "keys": ["тест на 7 добродетелей", "https://7dstest.app/ru/test-7-dobrodetelei", "rus", "MOBILE"],
                        "clicks": 3,
                        "impressions": 243,
                        "ctr": 0.0123,
                        "position": 8.02,
                    }
                ]
            }
        else:
            resp.json.return_value = {"rows": []}
        return resp

    session.get.side_effect = fake_get
    session.post.side_effect = fake_post

    client = GscClient(cfg, session=session)
    assert client.list_sites()[0]["site_url"] == "sc-domain:7dstest.app"

    snap = client.fetch_snapshot("sc-domain:7dstest.app", days=7, compare=True)
    assert snap.end_date == "2026-11-25"
    assert snap.overall["clicks"] == 40
    assert len(snap.cross_rows) == 1
    assert snap.sitemaps[0]["indexed"] == 19

    inspected = client.inspect_url("sc-domain:7dstest.app", "https://7dstest.app/")
    assert inspected["verdict"] == "PASS"


def test_bing_client_window_filter_and_keywords(tmp_path: Path):
    (tmp_path / ".env").write_text("BING_API_KEY=fake_key\n", encoding="utf-8")
    cfg = load_config(tmp_path)

    session = MagicMock()

    def fake_get(url: str, timeout: int = 30):
        resp = MagicMock()
        if "GetUserSites" in url:
            resp.json.return_value = {"d": [{"Url": "https://7dstest.app/", "IsVerified": True}]}
        elif "GetRankAndTrafficStats" in url:
            resp.json.return_value = {
                "d": [
                    {"Date": "2026-11-24T00:00:00Z", "Clicks": 5, "Impressions": 100},
                    {"Date": "2026-10-01T00:00:00Z", "Clicks": 99, "Impressions": 999},  # 窗口外，应被过滤
                ]
            }
        elif "GetQueryStats" in url:
            resp.json.return_value = {
                "d": [
                    {"Date": "2026-11-24T00:00:00Z", "Query": "7 deadly sins test", "Clicks": 5, "Impressions": 80, "AvgImpressionPosition": 4.2}
                ]
            }
        elif "GetPageStats" in url:
            resp.json.return_value = {
                "d": [
                    {"Date": "2026-11-24T00:00:00Z", "Query": "https://7dstest.app/", "Clicks": 5, "Impressions": 80, "AvgImpressionPosition": 4.2}
                ]
            }
        elif "GetCrawlStats" in url:
            resp.json.return_value = {
                "d": [
                    {"Date": "2026-11-24T00:00:00Z", "CrawledPages": 20, "CrawlErrors": 0, "InIndex": 15, "Code5xx": 0}
                ]
            }
        elif "GetKeywordStats" in url:
            resp.json.return_value = {
                "d": [{"Query": "7 deadly sins test", "Date": "2026-11-01T00:00:00Z", "Impressions": 1200, "BroadImpressions": 4500}]
            }
        return resp

    session.get.side_effect = fake_get
    client = BingClient(cfg, session=session)
    assert client.list_sites()[0]["site_url"] == "https://7dstest.app/"

    snap = client.fetch_snapshot("https://7dstest.app/", start_date="2026-11-20", end_date="2026-11-25")
    assert snap.overall["clicks"] == 5  # 确认窗口外 10-01 的 99 点击被正确排除
    assert snap.queries[0]["query"] == "7 deadly sins test"
    assert snap.crawl[0]["in_index"] == 15

    kws = client.fetch_keyword_stats("7 deadly sins test")
    assert kws[0]["impressions"] == 1200


def test_ga4_client_organic_pages(tmp_path: Path):
    cfg = load_config(tmp_path)
    session = MagicMock()
    resp = MagicMock()
    resp.json.return_value = {
        "rows": [
            {
                "dimensionValues": [{"value": "/ru/test-7-dobrodetelei"}],
                "metricValues": [{"value": "25"}, {"value": "20"}, {"value": "0.8"}, {"value": "0.2"}, {"value": "18.5"}],
            }
        ]
    }
    session.post.return_value = resp

    client = Ga4Client(cfg, session=session, token="fake_token")
    rows = client.run_report(
        "123456",
        "2026-11-01",
        "2026-11-25",
        ["sessions", "totalUsers", "bounceRate", "engagementRate", "averageSessionDuration"],
        ["landingPagePlusQueryString"],
    )
    assert rows[0]["landingPagePlusQueryString"] == "/ru/test-7-dobrodetelei"
    assert rows[0]["bounceRate"] == 0.8
