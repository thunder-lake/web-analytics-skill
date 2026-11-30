"""
[INPUT]: 依赖 pytest 与 web_analytics.analyzers / gsc / bing / ga4
[OUTPUT]: 验证 6 大内置诊断规则、参数覆盖机制、自定义外部规则热加载与脚手架生成
[POS]: tests/ 的可扩展 SEO 诊断引擎测试套件
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

from pathlib import Path

from web_analytics.analyzers import (
    AnalysisContext,
    list_analyzers,
    run_analyzers,
    scaffold_custom_analyzer,
)
from web_analytics.bing import BingSnapshot
from web_analytics.ga4 import Ga4Snapshot
from web_analytics.gsc import GscSnapshot


def _sample_context() -> AnalysisContext:
    gsc = GscSnapshot(
        site_url="sc-domain:7dstest.app",
        start_date="2026-11-20",
        end_date="2026-11-25",
        prev_start_date="2026-11-14",
        prev_end_date="2026-11-19",
        overall={"clicks": 40, "impressions": 1007, "ctr": 0.0397, "position": 9.9},
        prev_overall={"clicks": 10, "impressions": 300, "ctr": 0.0333, "position": 14.0},
        queries=[
            {"query": "тест на 7 добродетелей", "clicks": 3, "impressions": 243, "ctr": 0.0123, "position": 8.02},
            {"query": "7 deadly sins test", "clicks": 2, "impressions": 90, "ctr": 0.022, "position": 12.4},
            {"query": "trac nghiem 7 toi loi", "clicks": 6, "impressions": 110, "ctr": 0.0545, "position": 6.1},
        ],
        pages=[
            {"page": "https://7dstest.app/ru/test-7-dobrodetelei", "clicks": 3, "impressions": 243, "ctr": 0.0123, "position": 8.02},
            {"page": "https://7dstest.app/vi/trac-nghiem-7-toi-loi", "clicks": 13, "impressions": 210, "ctr": 0.0619, "position": 7.5},
            {"page": "https://7dstest.app/", "clicks": 13, "impressions": 207, "ctr": 0.0628, "position": 11.4},
        ],
        prev_pages=[
            {"page": "https://7dstest.app/vi/trac-nghiem-7-toi-loi", "clicks": 2, "impressions": 40, "ctr": 0.05, "position": 12.0},
            {"page": "https://7dstest.app/old-page", "clicks": 8, "impressions": 120, "ctr": 0.066, "position": 8.0},
        ],
        devices=[
            {"device": "MOBILE", "clicks": 36, "impressions": 838, "ctr": 0.043, "position": 8.29},
            {"device": "DESKTOP", "clicks": 4, "impressions": 146, "ctr": 0.0274, "position": 19.79},
        ],
        cross_rows=[
            {
                "query": "тест на 7 добродетелей",
                "page": "https://7dstest.app/ru/test-7-dobrodetelei",
                "country": "rus",
                "device": "MOBILE",
                "clicks": 3,
                "impressions": 243,
                "ctr": 0.0123,
                "position": 8.02,
            },
            {
                "query": "7 deadly sins test",
                "page": "https://7dstest.app/",
                "country": "usa",
                "device": "MOBILE",
                "clicks": 2,
                "impressions": 90,
                "ctr": 0.022,
                "position": 12.4,
            },
        ],
        sitemaps=[{"path": "https://7dstest.app/sitemap.xml", "submitted": 44, "indexed": 19, "errors": 0, "warnings": 0}],
    )
    bing = BingSnapshot(
        site_url="https://7dstest.app/",
        start_date="2026-11-20",
        end_date="2026-11-25",
        overall={"clicks": 12, "impressions": 300, "ctr": 0.04},
        queries=[
            {"query": "7 deadly sins quiz", "clicks": 8, "impressions": 120, "ctr": 0.0667, "position": 3.5},
        ],
        crawl=[{"date": "2026-11-25", "crawled_pages": 30, "crawl_errors": 0, "in_index": 22, "code_5xx": 0}],
    )
    ga4 = Ga4Snapshot(
        property_id="12345",
        start_date="2026-11-20",
        end_date="2026-11-25",
        summary={"sessions": 60, "totalUsers": 50, "screenPageViews": 180, "bounceRate": 0.45, "averageSessionDuration": 95.0},
        organic_pages=[
            {"landingPagePlusQueryString": "/ru/test-7-dobrodetelei", "sessions": 15, "totalUsers": 14, "bounceRate": 0.82, "engagementRate": 0.18, "averageSessionDuration": 12.0}
        ],
    )
    return AnalysisContext(site_key="7dstest", gsc=gsc, bing=bing, ga4=ga4)


def test_builtin_six_analyzers_produce_expected_insights():
    ctx = _sample_context()
    results = run_analyzers(ctx)
    by_id = {r.analyzer_id: r for r in results}

    # 1. CTR 洼地应精准命中俄语页（排名 8.02，展示 243，CTR 1.23%）
    ctr = by_id["ctr_opportunity"]
    assert ctr.severity == "opportunity"
    assert ctr.items[0]["query"] == "тест на 7 добродетелей"
    assert "/ru/test-7-dobrodetelei" in ctr.items[0]["page"]

    # 2. 第 2 页冲刺词应命中 7 deadly sins test（12.4 位）
    sd = by_id["striking_distance"]
    assert any(i["query"] == "7 deadly sins test" for i in sd.items)

    # 3. 环比异动应算出 +300% 点击涨幅并捕捉上涨与下跌页
    pm = by_id["period_movers"]
    assert pm.metrics["clicks_delta"] == 30
    assert pm.metrics["rising_pages"] >= 1
    assert pm.metrics["dropping_pages"] >= 1

    # 4. 多语种汇总应拆出 /vi/、/ru/、default(/)
    loc = by_id["locale_breakdown"]
    locales = {i["locale"] for i in loc.items}
    assert {"/vi/", "/ru/", "default(/)"}.issubset(locales)

    # 5. 跨引擎与结构诊断：发现 Bing 强词 7 deadly sins quiz + 匿名长尾占比 + 移动端 90%
    ce = by_id["cross_engine"]
    assert ce.metrics["mobile_click_share_pct"] == 90.0
    assert ce.metrics["gsc_anonymous_clicks"] == 29
    assert any(i["query"] == "7 deadly sins quiz" for i in ce.items)

    # 6. 技术健康与 GA4 联动：捕获高跳出俄语着陆页
    sh = by_id["site_health"]
    assert any(i["source"] == "GA4 Organic" for i in sh.items)


def test_scaffold_and_hot_load_custom_analyzer(tmp_path: Path):
    custom_dir = tmp_path / "analyzers"
    rule_path = scaffold_custom_analyzer(custom_dir, "brand_split")
    assert rule_path.is_file()

    specs = list_analyzers(custom_dir)
    ids = [s.id for s in specs]
    assert "brand_split" in ids

    ctx = _sample_context()
    results = run_analyzers(ctx, enabled=["brand_split"], custom_dir=custom_dir)
    assert len(results) == 1
    assert results[0].analyzer_id == "brand_split"
    assert len(results[0].items) == 3
