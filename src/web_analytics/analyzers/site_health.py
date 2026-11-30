"""
[INPUT]: 依赖 analyzers.base，消费 ctx.gsc.sitemaps / ctx.bing.crawl / ctx.ga4.organic_pages
[OUTPUT]: 注册内置规则 site_health（Sitemap 收录率、Bing 抓取异常与 GA4 自然搜索着陆页质量联动）
[POS]: 内置诊断规则 #6：把技术收录健康与进站后留存质量串起来，提示需要去浏览器后台深度排查的异常
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

from typing import Any

from .base import AnalysisContext, AnalysisResult, register_analyzer

DEFAULTS = {
    "min_organic_sessions": 5,
    "high_bounce_rate": 0.70,
}


@register_analyzer(
    "site_health",
    title="技术健康与进站质量（Sitemap / Bing 抓取 / GA4 自然流量）",
    description="检查 GSC Sitemap 报错、Bing 抓取错误率，并联动 GA4 找出高跳出率的自然搜索着陆页。",
    default_params=DEFAULTS,
    order=60,
)
def analyze_site_health(ctx: AnalysisContext) -> AnalysisResult:
    p = ctx.params("site_health", DEFAULTS)
    min_sess = int(p["min_organic_sessions"])
    high_bounce = float(p["high_bounce_rate"])

    items: list[dict[str, Any]] = []
    recs: list[str] = []
    notes: list[str] = []
    severity = "info"

    # 1. GSC Sitemaps
    if ctx.gsc and ctx.gsc.sitemaps:
        sm_errors = sum(int(s.get("errors", 0)) for s in ctx.gsc.sitemaps)
        sm_submitted = sum(int(s.get("submitted", 0)) for s in ctx.gsc.sitemaps)
        sm_indexed = sum(int(s.get("indexed", 0)) for s in ctx.gsc.sitemaps)
        notes.append(f"GSC Sitemap {len(ctx.gsc.sitemaps)} 个（提交 {sm_submitted} / 已编入 {sm_indexed} / 错误 {sm_errors}）")
        for s in ctx.gsc.sitemaps:
            if s.get("errors", 0) > 0 or s.get("warnings", 0) > 0:
                severity = "warning"
            items.append(
                {
                    "source": "GSC Sitemap",
                    "target": s["path"],
                    "metric": f"提交 {s['submitted']} / 收录 {s['indexed']}",
                    "status": f"错误 {s['errors']} / 警告 {s['warnings']}",
                }
            )
        if sm_errors > 0:
            recs.append("GSC Sitemap 存在错误，请立即通过 /web-access 登录 GSC 后台查看报错详情并重新提交。")

    # 2. Bing Crawl Stats
    if ctx.bing and ctx.bing.crawl:
        latest_crawl = ctx.bing.crawl[-1]
        total_err = sum(int(c.get("crawl_errors", 0)) for c in ctx.bing.crawl)
        total_5xx = sum(int(c.get("code_5xx", 0)) for c in ctx.bing.crawl)
        notes.append(f"Bing 最新收录 {latest_crawl['in_index']} 页（窗口期抓取错误 {total_err}，5xx {total_5xx}）")
        if total_5xx > 0 or total_err > 10:
            severity = "warning"
            recs.append(f"Bing 抓取存在异常（错误 {total_err}，5xx {total_5xx}），需检查服务器响应与 robots.txt。")

    # 3. GA4 Organic Search Landing Pages
    if ctx.ga4 and ctx.ga4.organic_pages:
        leaky_pages = [
            row
            for row in ctx.ga4.organic_pages
            if row.get("sessions", 0) >= min_sess and row.get("bounceRate", 0) >= high_bounce
        ]
        notes.append(f"GA4 自然着陆页 {len(ctx.ga4.organic_pages)} 个，高跳出（≥{high_bounce:.0%}）页面 {len(leaky_pages)} 个")
        for row in sorted(leaky_pages, key=lambda x: -x["sessions"])[:10]:
            items.append(
                {
                    "source": "GA4 Organic",
                    "target": row.get("landingPagePlusQueryString", ""),
                    "metric": f"会话 {int(row['sessions'])} / 停留 {row['averageSessionDuration']:.1f}s",
                    "status": f"跳出率 {row['bounceRate']:.1%}",
                }
            )
        if leaky_pages:
            if severity == "info":
                severity = "opportunity"
            recs.append("有自然搜索流量进站后跳出率偏高，建议核查首屏加载速度、标题与内容预期是否一致。")

    if not notes:
        return AnalysisResult(
            analyzer_id="site_health",
            title="技术健康与进站质量（Sitemap / Bing 抓取 / GA4 自然流量）",
            skipped_reason="未提供 Sitemap / Bing 抓取或 GA4 数据",
        )

    return AnalysisResult(
        analyzer_id="site_health",
        title="技术健康与进站质量（Sitemap / Bing 抓取 / GA4 自然流量）",
        severity=severity,
        summary="；".join(notes) + "。",
        items=items,
        recommendations=recs,
    )
