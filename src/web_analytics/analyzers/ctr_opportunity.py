"""
[INPUT]: 依赖 analyzers.base 的数据契约与装饰器，消费 ctx.gsc.cross_rows / pages / queries
[OUTPUT]: 注册内置规则 ctr_opportunity（高曝光低点击 CTR 洼地挖掘）
[POS]: 内置诊断规则 #1：按排位分桶期望 CTR 基准线定位最具 TDK 改写性价比的词与落地页
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .base import AnalysisContext, AnalysisResult, register_analyzer

DEFAULTS = {
    "min_impressions": 30,
    "max_position": 10.0,
    "benchmark_ratio": 0.65,
    "top_n": 20,
}

# 按自然搜索排位分桶的保守期望 CTR 基准线
_CTR_BENCHMARKS: list[tuple[float, float]] = [
    (1.5, 0.22),
    (3.0, 0.11),
    (5.0, 0.065),
    (8.0, 0.038),
    (10.5, 0.025),
]


def expected_ctr_for_position(position: float) -> float:
    for max_pos, ctr in _CTR_BENCHMARKS:
        if position <= max_pos:
            return ctr
    return 0.015


@register_analyzer(
    "ctr_opportunity",
    title="CTR 洼地榜（高曝光低点击）",
    description="定位排名已进入前 10、展示较高但点击率显著低于同排位基准线的页面与关键词，改 TDK 见效最快。",
    default_params=DEFAULTS,
    order=10,
)
def analyze_ctr_opportunity(ctx: AnalysisContext) -> AnalysisResult:
    if not ctx.gsc:
        return AnalysisResult(
            analyzer_id="ctr_opportunity",
            title="CTR 洼地榜（高曝光低点击）",
            skipped_reason="缺少 GSC 数据",
        )

    p = ctx.params("ctr_opportunity", DEFAULTS)
    min_impr = int(p["min_impressions"])
    max_pos = float(p["max_position"])
    ratio = float(p["benchmark_ratio"])
    top_n = int(p["top_n"])

    # 优先用 query×page 聚合（来自 4 维交叉表），精准定位到“哪个页面 + 哪个词”
    candidates = _aggregate_query_page(ctx.gsc.cross_rows) if ctx.gsc.cross_rows else []
    source_mode = "query×page"
    if not candidates:
        candidates = [
            {
                "query": r.get("query", ""),
                "page": "",
                "impressions": r["impressions"],
                "clicks": r["clicks"],
                "ctr": r["ctr"],
                "position": r["position"],
            }
            for r in ctx.gsc.queries
        ]
        source_mode = "query"

    findings: list[dict[str, Any]] = []
    for row in candidates:
        impr = int(row["impressions"])
        pos = float(row["position"])
        if impr < min_impr or pos <= 0 or pos > max_pos:
            continue
        bench = expected_ctr_for_position(pos)
        ctr = float(row["ctr"])
        if ctr >= bench * ratio:
            continue
        est_upside = max(1, int(round(impr * bench - row["clicks"])))
        findings.append(
            {
                "query": row["query"],
                "page": row["page"],
                "impressions": impr,
                "clicks": int(row["clicks"]),
                "ctr": round(ctr * 100, 2),
                "expected_ctr": round(bench * 100, 2),
                "position": round(pos, 2),
                "est_upside_clicks": est_upside,
            }
        )

    findings.sort(key=lambda x: (-x["est_upside_clicks"], -x["impressions"]))
    top_items = findings[:top_n]
    total_upside = sum(item["est_upside_clicks"] for item in top_items)

    recs: list[str] = []
    if top_items:
        lead = top_items[0]
        target_label = f"{lead['page']}（词：{lead['query']}）" if lead["page"] else f"词「{lead['query']}」"
        recs.append(
            f"优先重写 {target_label} 的 Title 与 Meta Description：当前排第 {lead['position']} 位、"
            f"展示 {lead['impressions']} 次但 CTR 仅 {lead['ctr']}%（基准约 {lead['expected_ctr']}%）。"
        )
        recs.append("检查 SERP 竞争对手标题是否包含年份、免费/在线/立即测试等强点击钩子，并核对结构化数据。")

    return AnalysisResult(
        analyzer_id="ctr_opportunity",
        title="CTR 洼地榜（高曝光低点击）",
        severity="opportunity" if top_items else "info",
        summary=(
            f"基于 {source_mode} 数据发现 {len(findings)} 个 CTR 洼地（展示 ≥ {min_impr} 且排名 ≤ {max_pos:g}），"
            f"优化 Top {len(top_items)} 预计可释放约 +{total_upside} 次周期点击。"
            if top_items
            else f"当前阈值（展示 ≥ {min_impr}，排名 ≤ {max_pos:g}）下未发现明显 CTR 洼地。"
        ),
        items=top_items,
        recommendations=recs,
        metrics={"matched_count": len(findings), "est_upside_clicks": total_upside, "source_mode": source_mode},
    )


def _aggregate_query_page(cross_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    acc: dict[tuple[str, str], dict[str, float]] = defaultdict(
        lambda: {"clicks": 0.0, "impressions": 0.0, "pos_w": 0.0}
    )
    for row in cross_rows:
        q = str(row.get("query", ""))
        pg = str(row.get("page", ""))
        if not q:
            continue
        impr = int(row.get("impressions", 0))
        b = acc[(q, pg)]
        b["clicks"] += int(row.get("clicks", 0))
        b["impressions"] += impr
        b["pos_w"] += float(row.get("position", 0.0)) * impr

    out: list[dict[str, Any]] = []
    for (q, pg), b in acc.items():
        impr = int(b["impressions"])
        clicks = int(b["clicks"])
        out.append(
            {
                "query": q,
                "page": pg,
                "clicks": clicks,
                "impressions": impr,
                "ctr": clicks / impr if impr else 0.0,
                "position": b["pos_w"] / impr if impr else 0.0,
            }
        )
    return out
