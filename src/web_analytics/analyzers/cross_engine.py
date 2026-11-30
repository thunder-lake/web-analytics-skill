"""
[INPUT]: 依赖 analyzers.base，消费 ctx.gsc 与 ctx.bing
[OUTPUT]: 注册内置规则 cross_engine（Google vs Bing 跨引擎对比 + 匿名长尾词差额与设备结构）
[POS]: 内置诊断规则 #5：发现 Bing 已起量但 Google 尚弱的套利词，同时揭示 GSC 匿名长尾占比与移动端结构
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

from typing import Any

from .base import AnalysisContext, AnalysisResult, register_analyzer

DEFAULTS = {
    "min_impressions": 10,
    "top_n": 15,
}


@register_analyzer(
    "cross_engine",
    title="跨引擎机会与流量结构（Google vs Bing / 匿名长尾 / 设备）",
    description="对比 Google 与 Bing 流量比例与词库差异，同时核验 GSC 匿名长尾词差额与移动端/桌面端结构。",
    default_params=DEFAULTS,
    order=50,
)
def analyze_cross_engine(ctx: AnalysisContext) -> AnalysisResult:
    if not ctx.gsc and not ctx.bing:
        return AnalysisResult(
            analyzer_id="cross_engine",
            title="跨引擎机会与流量结构（Google vs Bing / 匿名长尾 / 设备）",
            skipped_reason="缺少 GSC 与 Bing 数据",
        )

    p = ctx.params("cross_engine", DEFAULTS)
    min_impr = int(p["min_impressions"])
    top_n = int(p["top_n"])

    metrics: dict[str, Any] = {}
    summary_parts: list[str] = []
    recs: list[str] = []
    items: list[dict[str, Any]] = []

    # 1. GSC 匿名长尾词差额 & 设备占比
    if ctx.gsc:
        total_c = int(ctx.gsc.overall.get("clicks", 0))
        q_c = sum(int(r.get("clicks", 0)) for r in ctx.gsc.queries)
        anon_c = max(0, total_c - q_c)
        anon_ratio = round(anon_c / total_c * 100, 1) if total_c else 0.0
        metrics["gsc_anonymous_clicks"] = anon_c
        metrics["gsc_anonymous_click_pct"] = anon_ratio
        summary_parts.append(f"GSC 匿名长尾点击占比 {anon_ratio}%（{anon_c}/{total_c}）")

        mob = next((d for d in ctx.gsc.devices if str(d.get("device", "")).upper() == "MOBILE"), None)
        desk = next((d for d in ctx.gsc.devices if str(d.get("device", "")).upper() == "DESKTOP"), None)
        if mob and total_c:
            mob_share = round(int(mob["clicks"]) / total_c * 100, 1)
            metrics["mobile_click_share_pct"] = mob_share
            summary_parts.append(f"移动端占 {mob_share}%")
            if desk and desk.get("position", 0) - mob.get("position", 0) >= 6:
                recs.append(
                    f"移动端均排 {mob['position']} 明显优于桌面端 {desk['position']}，需确保首屏与交互在手机端体验最优。"
                )

    # 2. Google vs Bing 跨引擎对比
    if ctx.gsc and ctx.bing:
        g_clicks = int(ctx.gsc.overall.get("clicks", 0))
        b_clicks = int(ctx.bing.overall.get("clicks", 0))
        ratio = round(b_clicks / g_clicks * 100, 1) if g_clicks else None
        metrics["google_clicks"] = g_clicks
        metrics["bing_clicks"] = b_clicks
        metrics["bing_to_google_pct"] = ratio
        summary_parts.append(
            f"Bing/Google 点击比 {b_clicks}:{g_clicks}" + (f"（Bing 约为 Google 的 {ratio}%）" if ratio is not None else "")
        )

        g_map = {str(r["query"]).lower(): r for r in ctx.gsc.queries if r.get("query")}
        for bq in ctx.bing.queries:
            q_raw = str(bq.get("query", ""))
            if int(bq.get("impressions", 0)) < min_impr:
                continue
            gq = g_map.get(q_raw.lower())
            g_c = int(gq["clicks"]) if gq else 0
            g_pos = float(gq["position"]) if gq else 0.0
            # Bing 有表现，但 Google 尚未出单或排名靠后 -> 极佳的 Google 补词/内链信号
            if int(bq["clicks"]) > g_c or (g_pos == 0 or g_pos > 15):
                items.append(
                    {
                        "query": q_raw,
                        "bing_clicks": int(bq["clicks"]),
                        "bing_impressions": int(bq["impressions"]),
                        "bing_position": bq.get("position", 0.0),
                        "google_clicks": g_c,
                        "google_position": g_pos if g_pos else "未进词表",
                    }
                )
        items.sort(key=lambda x: (-x["bing_clicks"], -x["bing_impressions"]))
        items = items[:top_n]
        if items:
            recs.append(
                f"发现 {len(items)} 个在 Bing 已起量但 Google 表现偏弱的关键词（如「{items[0]['query']}」），"
                "说明搜索需求已验证，可针对 Google 补强外链与页面主题相关度。"
            )
    elif ctx.gsc and not ctx.bing:
        summary_parts.append("未接入 Bing 数据（配置 BING_API_KEY 后自动启用跨引擎对比）")

    return AnalysisResult(
        analyzer_id="cross_engine",
        title="跨引擎机会与流量结构（Google vs Bing / 匿名长尾 / 设备）",
        severity="opportunity" if items else "info",
        summary="；".join(summary_parts) + "。",
        items=items,
        recommendations=recs,
        metrics=metrics,
    )
