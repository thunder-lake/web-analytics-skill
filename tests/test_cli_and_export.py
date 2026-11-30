"""
[INPUT]: 依赖 pytest 与 web_analytics.cli / web_analytics.export
[OUTPUT]: 验证 CLI 子命令调度、Markdown 报告渲染与 JSON/CSV 全量落盘导出
[POS]: tests/ 的端到端 CLI 与导出层验证套件
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from web_analytics.analyzers import AnalysisContext, run_analyzers
from web_analytics.cli import main
from web_analytics.export import export_site_bundle, render_site_markdown
from web_analytics.gsc import GscSnapshot


def test_export_bundle_writes_markdown_json_and_csvs(tmp_path: Path):
    gsc = GscSnapshot(
        site_url="sc-domain:7dstest.app",
        start_date="2026-11-20",
        end_date="2026-11-25",
        overall={"clicks": 40, "impressions": 1007, "ctr": 0.04, "position": 9.9},
        daily=[{"date": "2026-11-25", "clicks": 18, "impressions": 493, "ctr": 0.0365, "position": 9.1}],
        queries=[{"query": "test", "clicks": 3, "impressions": 200, "ctr": 0.015, "position": 5.0}],
        pages=[{"page": "https://7dstest.app/ru/test", "clicks": 3, "impressions": 200, "ctr": 0.015, "position": 5.0}],
    )
    results = run_analyzers(AnalysisContext(site_key="7dstest", gsc=gsc))
    md = render_site_markdown("7dstest", gsc, None, None, results)
    assert "7dstest" in md
    assert "CTR 洼地榜" in md

    out_dir = export_site_bundle(tmp_path, "7dstest", gsc, None, None, results, md)
    assert (out_dir / "report.md").is_file()
    assert (out_dir / "bundle.json").is_file()
    assert (out_dir / "gsc_daily.csv").is_file()
    assert (out_dir / "gsc_queries.csv").is_file()
    assert (out_dir / "finding_ctr_opportunity.csv").is_file()

    parsed = json.loads((out_dir / "bundle.json").read_text(encoding="utf-8"))
    assert parsed["site_key"] == "7dstest"
    assert parsed["gsc"]["overall"]["clicks"] == 40


def test_cli_analyzers_list_and_auth_check(tmp_path: Path, capsys):
    code = main(["--config-dir", str(tmp_path), "--format", "json", "analyzers", "list"])
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    ids = {row["id"] for row in out}
    assert {"ctr_opportunity", "striking_distance", "period_movers", "locale_breakdown", "cross_engine", "site_health"}.issubset(ids)

    code = main(["--config-dir", str(tmp_path), "--format", "json", "auth", "check"])
    assert code == 0
    auth_out = json.loads(capsys.readouterr().out)
    assert auth_out["google"]["ready"] is False
    assert auth_out["bing"]["ready"] is False


def test_cli_report_single_site_with_mocked_gsc(tmp_path: Path, capsys):
    snap = GscSnapshot(
        site_url="sc-domain:7dstest.app",
        start_date="2026-11-20",
        end_date="2026-11-25",
        overall={"clicks": 40, "impressions": 1007, "ctr": 0.04, "position": 9.9},
        queries=[{"query": "7 deadly sins test", "clicks": 2, "impressions": 120, "ctr": 0.016, "position": 9.0}],
        pages=[{"page": "https://7dstest.app/", "clicks": 40, "impressions": 1007, "ctr": 0.04, "position": 9.9}],
    )
    export_dir = tmp_path / "exports"
    with patch("web_analytics.cli.GscClient") as mock_gsc_cls:
        mock_gsc_cls.return_value.fetch_snapshot.return_value = snap
        code = main(
            [
                "--config-dir",
                str(tmp_path),
                "report",
                "--site",
                "7dstest.app",
                "--sources",
                "gsc",
                "--export-dir",
                str(export_dir),
            ]
        )
    assert code == 0
    stdout = capsys.readouterr().out
    assert "SEO 数据诊断报告" in stdout
    assert (export_dir / "7dstest.app-2026-11-25" / "bundle.json").is_file()
