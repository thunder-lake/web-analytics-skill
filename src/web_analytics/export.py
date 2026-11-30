"""
[INPUT]: 依赖 csv/json/pathlib 标准库，消费 gsc/bing/ga4 快照与 analyzers.AnalysisResult
[OUTPUT]: 对外提供 render_site_markdown / render_fleet_markdown / export_site_bundle / write_csv
[POS]: 双轨输出与落盘层：同时生成人类可读 Markdown 报告与 AI/脚本可读 JSON + CSV 全量资产
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path
from typing import Any

from .analyzers.base import AnalysisResult
from .bing import BingSnapshot
from .ga4 import Ga4Snapshot
from .gsc import GscSnapshot

# ==============================================================================
# CSV / JSON 落盘工具
# ==============================================================================


def write_csv(path: Path, rows: list[dict[str, Any]]) -> Path | None:
    """把字典列表无损写入 UTF-8-SIG CSV（兼容 Excel 与 Python 直接读取）。"""
    if not rows:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames: list[str] = []
    for row in rows:
        for k in row:
            if k not in fieldnames:
                fieldnames.append(k)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return path


def export_site_bundle(
    export_root: Path,
    site_key: str,
    gsc: GscSnapshot | None,
    bing: BingSnapshot | None,
    ga4: Ga4Snapshot | None,
    results: list[AnalysisResult],
    markdown_report: str,
) -> Path:
    """将单站原始数据、诊断结果与 Markdown 报告打包落盘到独立目录。"""
    stamp = (gsc.end_date if gsc else "") or (bing.end_date if bing else "") or date.today().isoformat()
    out_dir = export_root / f"{site_key}-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)

    (out_dir / "report.md").write_text(markdown_report, encoding="utf-8")

    bundle = {
        "site_key": site_key,
        "generated_on": date.today().isoformat(),
        "gsc": gsc.to_dict() if gsc else None,
        "bing": bing.to_dict() if bing else None,
        "ga4": ga4.to_dict() if ga4 else None,
        "analyzers": [r.to_dict() for r in results],
    }
    (out_dir / "bundle.json").write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")

    if gsc:
        write_csv(out_dir / "gsc_daily.csv", gsc.daily)
        write_csv(out_dir / "gsc_queries.csv", gsc.queries)
        write_csv(out_dir / "gsc_pages.csv", gsc.pages)
        write_csv(out_dir / "gsc_countries.csv", gsc.countries)
        write_csv(out_dir / "gsc_devices.csv", gsc.devices)
        write_csv(out_dir / "gsc_cross.csv", gsc.cross_rows)
        write_csv(out_dir / "gsc_sitemaps.csv", gsc.sitemaps)

    if bing:
        write_csv(out_dir / "bing_daily.csv", bing.daily)
        write_csv(out_dir / "bing_queries.csv", bing.queries)
        write_csv(out_dir / "bing_pages.csv", bing.pages)
        write_csv(out_dir / "bing_crawl.csv", bing.crawl)

    if ga4:
        write_csv(out_dir / "ga4_daily.csv", ga4.daily)
        write_csv(out_dir / "ga4_sources.csv", ga4.sources)
        write_csv(out_dir / "ga4_organic_pages.csv", ga4.organic_pages)

    for res in results:
        if res.items:
            write_csv(out_dir / f"finding_{res.analyzer_id}.csv", res.items)

    return out_dir


# ==============================================================================
# Markdown 报告渲染
# ==============================================================================


def _md_table(rows: list[dict[str, Any]], max_rows: int = 10) -> str:
    if not rows:
        return "_暂无数据_"
    shown = rows[:max_rows]
    cols = list(shown[0].keys())
    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join(["---"] * len(cols)) + " |"
    body = []
    for r in shown:
        vals = [str(r.get(c, "")).replace("|", "\\|").replace("\n", " ") for c in cols]
        body.append("| " + " | ".join(vals) + " |")
    return "\n".join([header, sep, *body])


def render_site_markdown(
    site_key: str,
    gsc: GscSnapshot | None,
    bing: BingSnapshot | None,
    ga4: Ga4Snapshot | None,
    results: list[AnalysisResult],
    export_dir: Path | None = None,
) -> str:
    """渲染单站结论先行的 Markdown SEO 诊断报告。"""
    lines: list[str] = [f"# SEO 数据诊断报告 — `{site_key}`", ""]

    # 1. 核心指标总盘
    lines.append("## 一、核心总盘速览")
    overview_rows: list[dict[str, Any]] = []
    if gsc:
        ov = gsc.overall
        overview_rows.append(
            {
                "渠道": "Google (GSC)",
                "周期": f"{gsc.start_date} ~ {gsc.end_date}",
                "点击 / 会话": ov.get("clicks", 0),
                "展示 / PV": ov.get("impressions", 0),
                "CTR / 跳出率": f"{float(ov.get('ctr', 0)):.2%}",
                "均排 / 停留": f"{float(ov.get('position', 0)):.2f}",
            }
        )
    if bing:
        ov = bing.overall
        overview_rows.append(
            {
                "渠道": "Bing Webmaster",
                "周期": f"{bing.start_date} ~ {bing.end_date}",
                "点击 / 会话": ov.get("clicks", 0),
                "展示 / PV": ov.get("impressions", 0),
                "CTR / 跳出率": f"{float(ov.get('ctr', 0)):.2%}",
                "均排 / 停留": "-",
            }
        )
    if ga4 and ga4.summary:
        s = ga4.summary
        overview_rows.append(
            {
                "渠道": "GA4",
                "周期": f"{ga4.start_date} ~ {ga4.end_date}",
                "点击 / 会话": int(s.get("sessions", 0)),
                "展示 / PV": int(s.get("screenPageViews", 0)),
                "CTR / 跳出率": f"跳出 {float(s.get('bounceRate', 0)):.1%}",
                "均排 / 停留": f"{float(s.get('averageSessionDuration', 0)):.1f}s",
            }
        )
    lines.append(_md_table(overview_rows, max_rows=5))
    lines.append("")

    # 2. 优先级行动建议汇总
    all_recs = [rec for r in results if not r.skipped_reason for rec in r.recommendations]
    if all_recs:
        lines.append("## 二、高优先级行动建议")
        for idx, rec in enumerate(all_recs[:6], 1):
            lines.append(f"{idx}. {rec}")
        lines.append("")

    # 3. 各诊断规则明细
    lines.append("## 三、分模块诊断明细")
    severity_badge = {"critical": "🔴", "warning": "🟠", "opportunity": "🎯", "info": "ℹ️"}
    for res in results:
        if res.skipped_reason:
            lines.append(f"### {res.title} (`{res.analyzer_id}`) — 已跳过")
            lines.append(f"- 原因：{res.skipped_reason}")
            lines.append("")
            continue
        badge = severity_badge.get(res.severity, "ℹ️")
        lines.append(f"### {badge} {res.title} (`{res.analyzer_id}`)")
        lines.append(res.summary)
        lines.append("")
        if res.items:
            lines.append(_md_table(res.items, max_rows=10))
            lines.append("")

    if export_dir:
        lines.append(f"---\n📁 完整 CSV/JSON 数据资产已落盘：`{export_dir}`")

    return "\n".join(lines).strip() + "\n"


def render_fleet_markdown(rows: list[dict[str, Any]], days: int) -> str:
    """渲染 --all 站群巡检总览排行榜。"""
    lines = [
        f"# 站群 SEO 巡检总览（近 {days} 天，共 {len(rows)} 个站点）",
        "",
        _md_table(rows, max_rows=100),
        "",
    ]
    return "\n".join(lines)
