"""
[INPUT]: 依赖 analyzers.base，消费 ctx.gsc.cross_rows / queries
[OUTPUT]: 注册内置规则 striking_distance（第 2 页潜力冲刺词榜）
[POS]: 内置诊断规则 #2：挖掘排名在 8–20 位、曝光充沛、补内链/微调内容即可冲首页的高潜力词
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .base import AnalysisContext, AnalysisResult, register_analyzer

DEFAULTS = {
    "min_position": 8.0,
    "max_position": 20.0,
    "min_impressions": 20,
    "top_n": 20,
}


@register_analyzer(
    "striking_distance",
    title="第 2 页冲刺词榜（排名 8–20）",
    description="找出离首页仅一步之遥的高曝光词与落地页，补充内链、FAQ 或内容深度即可快速提排。",
    default_params=DEFAULTS,
    order=20,
)
def analyze_striking_distance(ctx: AnalysisContext) -> AnalysisResult:
    if not ctx.gsc:
        return AnalysisResult(
            analyzer_id="striking_distance",
            title="第 2 页冲刺词榜（排名 8–20）",
            skipped_reason="缺少 GSC 数据",
        )

    p = ctx.params("striking_distance", DEFAULTS)
    min_pos = float(p["min_position"])
    max_pos = float(p["max_position"])
    min_impr = int(p["min_impressions"])
    top_n = int(p["top_n"])

    # 从交叉表为每个 query 找出主力落地页
    top_page_by_query = _best_page_map(ctx.gsc.cross_rows)

    candidates: list[dict[str, Any]] = []
    for row in ctx.gsc.queries:
        pos = float(row.get("position", 0.0))
        impr = int(row.get("impressions", 0))
        if impr < min_impr or not (min_pos <= pos <= max_pos):
            continue
        score = round(impr / max(pos, 1.0), 2)
        q = str(row["query"])
        candidates.append(
            {
                "query": q,
                "page": top_page_by_query.get(q, ""),
                "impressions": impr,
                "clicks": int(row["clicks"]),
                "ctr": round(float(row["ctr"]) * 100, 2),
                "position": round(pos, 2),
                "priority_score": score,
            }
        )

    candidates.sort(key=lambda x: (-x["priority_score"], -x["impressions"]))
    top_items = candidates[:top_n]

    recs: list[str] = []
    if top_items:
        top3 = "、".join(f"「{i['query']}」(第{i['position']}位)" for i in top_items[:3])
        recs.append(f"重点推进冲首页词：{top3}。")
        recs.append("给对应落地页增加站内高权重页（首页/导航/相关文章）的精确锚文本内链，并在 H2/FAQ 中直接回应搜索意图。")

    return AnalysisResult(
        analyzer_id="striking_distance",
        title="第 2 页冲刺词榜（排名 8–20）",
        severity="opportunity" if top_items else "info",
        summary=(
            f"共筛选出 {len(candidates)} 个冲刺潜力词（排名 {min_pos:g}–{max_pos:g}，展示 ≥ {min_impr}），已展示 Top {len(top_items)}。"
            if top_items
            else f"当前区间（排名 {min_pos:g}–{max_pos:g}，展示 ≥ {min_impr}）暂无冲刺词。"
        ),
        items=top_items,
        recommendations=recs,
        metrics={"matched_count": len(candidates)},
    )


def _best_page_map(cross_rows: list[dict[str, Any]]) -> dict[str, str]:
    page_impr: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in cross_rows:
        q = str(row.get("query", ""))
        pg = str(row.get("page", ""))
        if q and pg:
            page_impr[q][pg] += int(row.get("impressions", 0))
    return {q: max(pgs.items(), key=lambda kv: kv[1])[0] for q, pgs in page_impr.items() if pgs}
