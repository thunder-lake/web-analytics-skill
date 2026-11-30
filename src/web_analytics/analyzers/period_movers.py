"""
[INPUT]: 依赖 analyzers.base，消费 ctx.gsc 当期与上期对比数据 (overall/pages/queries)
[OUTPUT]: 注册内置规则 period_movers（周期环比异动榜）
[POS]: 内置诊断规则 #3：对比上一等长周期，快速捕捉总盘增速与暴涨/暴跌页面及关键词
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

from typing import Any

from .base import AnalysisContext, AnalysisResult, register_analyzer

DEFAULTS = {
    "min_base_impressions": 10,
    "top_n": 10,
}


def _pct_change(curr: float, prev: float) -> float | None:
    if prev <= 0:
        return None
    return round((curr - prev) / prev * 100, 1)


@register_analyzer(
    "period_movers",
    title="周期环比异动榜（涨跌归因）",
    description="对比上一等长周期的总盘、页面与关键词变化，及时发现放量爆款与异常掉量风险。",
    default_params=DEFAULTS,
    order=30,
)
def analyze_period_movers(ctx: AnalysisContext) -> AnalysisResult:
    if not ctx.gsc or not ctx.gsc.prev_start_date:
        return AnalysisResult(
            analyzer_id="period_movers",
            title="周期环比异动榜（涨跌归因）",
            skipped_reason="未开启 --compare 或缺少上周期对照数据",
        )

    p = ctx.params("period_movers", DEFAULTS)
    min_base = int(p["min_base_impressions"])
    top_n = int(p["top_n"])

    ov = ctx.gsc.overall
    pov = ctx.gsc.prev_overall
    clicks_delta = int(ov.get("clicks", 0)) - int(pov.get("clicks", 0))
    impr_delta = int(ov.get("impressions", 0)) - int(pov.get("impressions", 0))
    clicks_pct = _pct_change(ov.get("clicks", 0), pov.get("clicks", 0))
    impr_pct = _pct_change(ov.get("impressions", 0), pov.get("impressions", 0))

    page_diffs = _diff_dimension(ctx.gsc.pages, ctx.gsc.prev_pages, "page", min_base)
    rising = sorted([r for r in page_diffs if r["clicks_delta"] > 0 or r["impressions_delta"] > 0],
                    key=lambda x: (-x["clicks_delta"], -x["impressions_delta"]))[:top_n]
    dropping = sorted([r for r in page_diffs if r["clicks_delta"] < 0 or r["impressions_delta"] < 0],
                      key=lambda x: (x["clicks_delta"], x["impressions_delta"]))[:top_n]

    combined = [{"trend": "↑ 暴涨", **r} for r in rising] + [{"trend": "↓ 掉量", **r} for r in dropping]

    severity = "warning" if (clicks_pct is not None and clicks_pct <= -20) else "info"
    c_pct_txt = f"{clicks_pct:+.1f}%" if clicks_pct is not None else "新起量"
    i_pct_txt = f"{impr_pct:+.1f}%" if impr_pct is not None else "新起量"

    recs: list[str] = []
    if dropping:
        worst = dropping[0]
        recs.append(
            f"优先排查掉量最大页面 {worst['target']}（点击 {worst['clicks_delta']:+d} / 展示 {worst['impressions_delta']:+d}），"
            "检查是否改过标题、丢失收录或出现 SERP 竞争对手。"
        )
    if rising and rising[0]["clicks_delta"] > 0:
        best = rising[0]
        recs.append(f"放大起量势头：{best['target']} 本周期点击 {best['clicks_delta']:+d}，可围绕该页衍生关联内链与长尾词。")
    elif rising and rising[0]["impressions_delta"] >= 20:
        best = rising[0]
        recs.append(f"新曝光起量：{best['target']} 本周期展示 {best['impressions_delta']:+d}（尚未出点击），可顺手优化标题吸引首批点击。")

    return AnalysisResult(
        analyzer_id="period_movers",
        title="周期环比异动榜（涨跌归因）",
        severity=severity,
        summary=(
            f"环比 {ctx.gsc.prev_start_date}..{ctx.gsc.prev_end_date}："
            f"点击 {clicks_delta:+d}（{c_pct_txt}），展示 {impr_delta:+d}（{i_pct_txt}）；"
            f"定位到 {len(rising)} 个显著上涨页与 {len(dropping)} 个下滑页。"
        ),
        items=combined,
        recommendations=recs,
        metrics={
            "clicks_delta": clicks_delta,
            "clicks_pct": clicks_pct,
            "impressions_delta": impr_delta,
            "impressions_pct": impr_pct,
            "rising_pages": len(rising),
            "dropping_pages": len(dropping),
        },
    )


def _diff_dimension(
    curr_rows: list[dict[str, Any]],
    prev_rows: list[dict[str, Any]],
    key_field: str,
    min_base: int,
) -> list[dict[str, Any]]:
    curr_map = {str(r[key_field]): r for r in curr_rows if r.get(key_field)}
    prev_map = {str(r[key_field]): r for r in prev_rows if r.get(key_field)}
    all_keys = set(curr_map) | set(prev_map)

    diffs: list[dict[str, Any]] = []
    for k in all_keys:
        c = curr_map.get(k, {"clicks": 0, "impressions": 0, "position": 0.0})
        pr = prev_map.get(k, {"clicks": 0, "impressions": 0, "position": 0.0})
        if max(int(c["impressions"]), int(pr["impressions"])) < min_base:
            continue
        c_delta = int(c["clicks"]) - int(pr["clicks"])
        i_delta = int(c["impressions"]) - int(pr["impressions"])
        if c_delta == 0 and i_delta == 0:
            continue
        diffs.append(
            {
                "target": k,
                "curr_clicks": int(c["clicks"]),
                "prev_clicks": int(pr["clicks"]),
                "clicks_delta": c_delta,
                "curr_impressions": int(c["impressions"]),
                "prev_impressions": int(pr["impressions"]),
                "impressions_delta": i_delta,
                "curr_position": round(float(c.get("position", 0.0)), 2),
            }
        )
    return diffs
