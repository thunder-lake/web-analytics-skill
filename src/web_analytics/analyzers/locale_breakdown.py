"""
[INPUT]: 依赖 urllib.parse/re 与 analyzers.base，消费 ctx.gsc.pages
[OUTPUT]: 注册内置规则 locale_breakdown（出海多语种目录聚合表现）
[POS]: 内置诊断规则 #4：按 URL 语言前缀自动聚合出海多语种站点表现，快速看清各语种起量与 CTR 差异
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any
from urllib.parse import urlparse

from .base import AnalysisContext, AnalysisResult, register_analyzer

DEFAULTS = {
    "top_n": 20,
}

# 匹配标准两字母语种或地区变体前缀：/vi/ /ru/ /es/ /zh-cn/ /pt-br/
_LOCALE_RE = re.compile(r"^[a-z]{2}(?:-[a-z]{2,4})?$", re.IGNORECASE)
_COMMON_NON_LOCALES = {"js", "css", "img", "api", "cdn", "app", "faq", "tos", "tag", "doc", "go", "me"}


def detect_locale_prefix(url: str) -> str:
    """从页面 URL 提取语言目录前缀；根路径或非语种路径归为 default。"""
    path = urlparse(url).path.strip("/")
    if not path:
        return "default(/)"
    first = path.split("/", 1)[0].lower()
    if _LOCALE_RE.match(first) and first not in _COMMON_NON_LOCALES:
        return f"/{first}/"
    return "default(/)"


@register_analyzer(
    "locale_breakdown",
    title="多语种目录表现汇总",
    description="按 URL 语言前缀（/vi/、/ru/、/es/ 等）汇总各语种页面数、点击、展示、CTR 与均排。",
    default_params=DEFAULTS,
    order=40,
)
def analyze_locale_breakdown(ctx: AnalysisContext) -> AnalysisResult:
    if not ctx.gsc or not ctx.gsc.pages:
        return AnalysisResult(
            analyzer_id="locale_breakdown",
            title="多语种目录表现汇总",
            skipped_reason="缺少 GSC 页面数据",
        )

    p = ctx.params("locale_breakdown", DEFAULTS)
    top_n = int(p["top_n"])

    buckets: dict[str, dict[str, float]] = defaultdict(
        lambda: {"pages": 0.0, "clicks": 0.0, "impressions": 0.0, "pos_w": 0.0}
    )
    for row in ctx.gsc.pages:
        loc = detect_locale_prefix(str(row.get("page", "")))
        impr = int(row.get("impressions", 0))
        b = buckets[loc]
        b["pages"] += 1
        b["clicks"] += int(row.get("clicks", 0))
        b["impressions"] += impr
        b["pos_w"] += float(row.get("position", 0.0)) * impr

    items: list[dict[str, Any]] = []
    for loc, b in buckets.items():
        impr = int(b["impressions"])
        clicks = int(b["clicks"])
        items.append(
            {
                "locale": loc,
                "pages": int(b["pages"]),
                "clicks": clicks,
                "impressions": impr,
                "ctr": round(clicks / impr * 100, 2) if impr else 0.0,
                "avg_position": round(b["pos_w"] / impr, 2) if impr else 0.0,
            }
        )

    items.sort(key=lambda x: (-x["clicks"], -x["impressions"]))
    top_items = items[:top_n]

    recs: list[str] = []
    if len(top_items) > 1:
        low_ctr_high_impr = [
            x for x in top_items if x["impressions"] >= 50 and x["ctr"] < 3.0 and x["avg_position"] <= 12
        ]
        if low_ctr_high_impr:
            best = low_ctr_high_impr[0]
            recs.append(
                f"语种目录 {best['locale']} 曝光 {best['impressions']}、均排 {best['avg_position']}，"
                f"但 CTR 仅 {best['ctr']}%，优先母语级润色该语种核心落地页 TDK。"
            )

    return AnalysisResult(
        analyzer_id="locale_breakdown",
        title="多语种目录表现汇总",
        severity="opportunity" if recs else "info",
        summary=f"共识别到 {len(items)} 个语种/根目录分组（含 default），主力出单目录：{top_items[0]['locale']}（{top_items[0]['clicks']} 点击）。",
        items=top_items,
        recommendations=recs,
        metrics={"locale_count": len(items)},
    )
