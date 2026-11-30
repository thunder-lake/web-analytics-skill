"""
[INPUT]: 依赖 argparse/concurrent.futures/json/sys 与 config/auth/gsc/bing/ga4/analyzers/export
[OUTPUT]: 对外提供 main() 与 build_parser()，构成 `web-analytics` 统一 CLI 入口
[POS]: 顶层命令编排器，将多站发现、多渠道并发取数、可扩展诊断与双轨导出收口为简洁子命令
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from . import __version__
from .analyzers import AnalysisContext, list_analyzers, run_analyzers, scaffold_custom_analyzer
from .auth import AuthError, check_auth_status, login_google_oauth
from .bing import BingClient, BingError, BingSnapshot
from .config import AppConfig, SiteConfig, domain_to_key, load_config, normalize_domain, resolve_site, save_sites_config
from .export import export_site_bundle, render_fleet_markdown, render_site_markdown
from .ga4 import Ga4Client, Ga4Snapshot
from .gsc import GscClient, GscSnapshot

# ==============================================================================
# 命令执行器
# ==============================================================================


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cmd_auth(args: argparse.Namespace, cfg: AppConfig) -> int:
    if args.auth_action == "login":
        login_google_oauth(cfg, open_browser=not getattr(args, "no_browser", False))
        print(f"✅ Google OAuth 2.0 授权成功，token 已保存至：{cfg.token_file}")
        return 0

    status = check_auth_status(cfg)
    if args.format == "json":
        _print_json(status)
        return 0

    g = status["google"]
    b = status["bing"]
    print(f"配置目录：{status['config_dir']}（auth_mode={status['auth_mode_setting']}）")
    if g["ready"]:
        fb = f"（由 OAuth 自动兜底：{g['fallback_reason']}）" if g["fallback_reason"] else ""
        print(f"  ✅ Google API：就绪（当前生效模式：{g['active_mode']}）{fb}")
    else:
        print(f"  ❌ Google API：未就绪 — {g['error']}")
    print(
        f"     • OAuth client_secret: {'有' if g['client_secret_exists'] else '无'} | "
        f"token: {'有' if g['token_exists'] else '无'}"
    )
    print(
        f"     • Service Account: {'有 (' + g['service_account_email'] + ')' if g['service_account_exists'] else '无'}"
    )
    print(f"  {'✅' if b['ready'] else '⚠️ '} Bing API：{'就绪 (' + b['key_preview'] + ')' if b['ready'] else '未配置 BING_API_KEY'}")
    return 0


def cmd_sites(args: argparse.Namespace, cfg: AppConfig) -> int:
    if args.sites_action == "list":
        payload = [
            {"key": s.key, "gsc": s.gsc, "bing": s.bing, "ga4": s.ga4, "auth_mode": s.auth_mode or cfg.auth_mode}
            for s in cfg.sites.values()
        ]
        if args.format == "json":
            _print_json(payload)
            return 0
        if not payload:
            print(f"尚未配置站点（{cfg.config_file}）。可运行 `web-analytics sites sync` 自动发现账号下全部站点。")
            return 0
        for row in payload:
            print(f"- {row['key']:<22} GSC={row['gsc'] or '-':<32} Bing={row['bing'] or '-':<28} GA4={row['ga4'] or '-'}")
        return 0

    # sites sync: 自动拉取 GSC + Bing 账号下所有站点，按归一化域名合并
    merged: dict[str, SiteConfig] = dict(cfg.sites)
    by_domain: dict[str, str] = {}
    for k, s in merged.items():
        for raw in (s.gsc, s.bing):
            if raw:
                by_domain[normalize_domain(raw)] = k

    gsc_count = 0
    bing_count = 0

    try:
        gsc_sites = GscClient(cfg, auth_mode=args.auth_mode).list_sites()
        gsc_count = len(gsc_sites)
        for item in gsc_sites:
            url = item["site_url"]
            dom = normalize_domain(url)
            key = by_domain.get(dom) or domain_to_key(dom)
            prev = merged.get(key)
            # 优先保留 sc-domain:* 域资源（覆盖全子域与协议）
            chosen_gsc = url if (not prev or not prev.gsc or url.startswith("sc-domain:")) else prev.gsc
            merged[key] = SiteConfig(
                key=key,
                gsc=chosen_gsc,
                bing=prev.bing if prev else "",
                ga4=prev.ga4 if prev else "",
                launch_date=prev.launch_date if prev else "",
                auth_mode=prev.auth_mode if prev else "",
            )
            by_domain[dom] = key
    except AuthError as exc:
        print(f"[sync] 跳过 GSC 自动发现：{exc}", file=sys.stderr)

    try:
        bing_sites = BingClient(cfg).list_sites()
        bing_count = len(bing_sites)
        for item in bing_sites:
            url = item["site_url"]
            dom = normalize_domain(url)
            key = by_domain.get(dom) or domain_to_key(dom)
            prev = merged.get(key)
            merged[key] = SiteConfig(
                key=key,
                gsc=prev.gsc if prev else "",
                bing=url,
                ga4=prev.ga4 if prev else "",
                launch_date=prev.launch_date if prev else "",
                auth_mode=prev.auth_mode if prev else "",
            )
            by_domain[dom] = key
    except BingError as exc:
        print(f"[sync] 跳过 Bing 自动发现：{exc}", file=sys.stderr)

    out_path = save_sites_config(cfg, merged)
    print(f"✅ 同步完成：发现 GSC {gsc_count} 个资源、Bing {bing_count} 个站点，合并后共 {len(merged)} 个站点。")
    print(f"📄 已写入：{out_path}")
    return 0


def cmd_gsc(args: argparse.Namespace, cfg: AppConfig) -> int:
    site = resolve_site(cfg, args.site)
    client = GscClient(cfg, auth_mode=args.auth_mode or site.auth_mode)

    if args.gsc_action == "inspect":
        data = client.inspect_url(site.gsc, args.url)
        if args.format == "json":
            _print_json(data)
            return 0
        print(f"URL 收录检查：{data['url']}")
        for k, v in data.items():
            if k != "url":
                print(f"  - {k}: {v or '-'}")
        return 0

    snap = client.fetch_snapshot(
        site_url=site.gsc,
        days=args.days,
        start_date=args.start or "",
        end_date=args.end or "",
        compare=args.compare,
        fresh=args.fresh,
        include_cross=not args.no_cross,
    )
    if args.format == "json":
        _print_json(snap.to_dict())
        return 0

    ctx = AnalysisContext(site_key=site.key, gsc=snap, config_params=cfg.analyzer_params)
    results = run_analyzers(ctx, enabled=cfg.analyzers_enabled, disabled=cfg.analyzers_disabled, custom_dir=cfg.custom_analyzers_dir)
    md = render_site_markdown(site.key, snap, None, None, results)
    if not args.no_export:
        out_dir = export_site_bundle(Path(args.export_dir) if args.export_dir else cfg.export_dir, site.key, snap, None, None, results, md)
        md = render_site_markdown(site.key, snap, None, None, results, export_dir=out_dir)
    print(md)
    return 0


def cmd_bing(args: argparse.Namespace, cfg: AppConfig) -> int:
    client = BingClient(cfg)
    if args.bing_action == "keyword":
        rows = client.fetch_keyword_stats(args.query, country=args.country, language=args.language)
        if args.format == "json":
            _print_json(rows)
            return 0
        print(f"Bing 关键词搜索量 — '{args.query}' ({args.country}/{args.language})：")
        for r in rows[:25]:
            print(f"  - {r['query']:<42} Exact={r['impressions']:>7}  Broad={r['broad_impressions']:>7}  ({r['date']})")
        return 0

    site = resolve_site(cfg, args.site)
    snap = client.fetch_snapshot(site.bing, days=args.days, start_date=args.start or "", end_date=args.end or "")
    if args.format == "json":
        _print_json(snap.to_dict())
        return 0
    md = render_site_markdown(site.key, None, snap, None, [])
    print(md)
    return 0


def cmd_ga4(args: argparse.Namespace, cfg: AppConfig) -> int:
    site = resolve_site(cfg, args.site)
    prop_id = args.property_id or site.ga4
    if not prop_id:
        print(f"站点 {site.key} 未配置 GA4 property_id，可通过 --property-id 或 config.yaml 指定。", file=sys.stderr)
        return 1
    snap = Ga4Client(cfg, auth_mode=args.auth_mode or site.auth_mode).fetch_snapshot(
        prop_id, days=args.days, start_date=args.start or "", end_date=args.end or ""
    )
    if args.format == "json":
        _print_json(snap.to_dict())
        return 0
    print(render_site_markdown(site.key, None, None, snap, []))
    return 0


def _run_single_site_report(
    cfg: AppConfig,
    site: SiteConfig,
    *,
    days: int,
    start_date: str,
    end_date: str,
    compare: bool,
    fresh: bool,
    sources: set[str],
    analyzers_override: list[str],
    auth_mode: str,
    export_root: Path | None,
) -> dict[str, Any]:
    gsc_snap: GscSnapshot | None = None
    bing_snap: BingSnapshot | None = None
    ga4_snap: Ga4Snapshot | None = None
    warnings: list[str] = []

    effective_auth = auth_mode or site.auth_mode

    if "gsc" in sources and site.gsc:
        try:
            gsc_snap = GscClient(cfg, auth_mode=effective_auth).fetch_snapshot(
                site.gsc, days=days, start_date=start_date, end_date=end_date, compare=compare, fresh=fresh
            )
        except Exception as exc:
            warnings.append(f"GSC 拉取失败：{exc}")

    # 若 GSC 拉取成功，让 Bing 与 GA4 对齐同一日期窗口，保证跨引擎对比同口径
    aligned_start = start_date or (gsc_snap.start_date if gsc_snap else "")
    aligned_end = end_date or (gsc_snap.end_date if gsc_snap else "")

    if "bing" in sources and site.bing and cfg.bing_api_key:
        try:
            bing_snap = BingClient(cfg).fetch_snapshot(
                site.bing, days=days, start_date=aligned_start, end_date=aligned_end
            )
        except Exception as exc:
            warnings.append(f"Bing 拉取失败：{exc}")

    if "ga4" in sources and site.ga4:
        try:
            ga4_snap = Ga4Client(cfg, auth_mode=effective_auth).fetch_snapshot(
                site.ga4, days=days, start_date=aligned_start, end_date=aligned_end
            )
        except Exception as exc:
            warnings.append(f"GA4 拉取失败：{exc}")

    ctx = AnalysisContext(
        site_key=site.key,
        gsc=gsc_snap,
        bing=bing_snap,
        ga4=ga4_snap,
        config_params=cfg.analyzer_params,
    )
    enabled = analyzers_override or cfg.analyzers_enabled
    results = run_analyzers(ctx, enabled=enabled, disabled=cfg.analyzers_disabled, custom_dir=cfg.custom_analyzers_dir)

    md = render_site_markdown(site.key, gsc_snap, bing_snap, ga4_snap, results)
    exported_path: Path | None = None
    if export_root is not None:
        exported_path = export_site_bundle(export_root, site.key, gsc_snap, bing_snap, ga4_snap, results, md)
        md = render_site_markdown(site.key, gsc_snap, bing_snap, ga4_snap, results, export_dir=exported_path)

    return {
        "site_key": site.key,
        "gsc": gsc_snap,
        "bing": bing_snap,
        "ga4": ga4_snap,
        "results": results,
        "warnings": warnings,
        "markdown": md,
        "export_dir": str(exported_path) if exported_path else "",
    }


def cmd_report(args: argparse.Namespace, cfg: AppConfig) -> int:
    sources = {s.strip().lower() for s in args.sources.split(",") if s.strip()}
    analyzers_override = [a.strip() for a in (args.analyzers or "").split(",") if a.strip()]
    export_root = None if args.no_export else (Path(args.export_dir) if args.export_dir else cfg.export_dir)
    days = args.days or cfg.default_days

    if not args.all:
        if not args.site:
            print("请指定 --site <域名或别名> 或使用 --all 巡检全部站点。", file=sys.stderr)
            return 2
        site = resolve_site(cfg, args.site)
        report = _run_single_site_report(
            cfg,
            site,
            days=days,
            start_date=args.start or "",
            end_date=args.end or "",
            compare=args.compare,
            fresh=args.fresh,
            sources=sources,
            analyzers_override=analyzers_override,
            auth_mode=args.auth_mode or "",
            export_root=export_root,
        )
        for w in report["warnings"]:
            print(f"[warn] {w}", file=sys.stderr)
        if args.format == "json":
            _print_json(
                {
                    "site_key": report["site_key"],
                    "warnings": report["warnings"],
                    "export_dir": report["export_dir"],
                    "gsc": report["gsc"].to_dict() if report["gsc"] else None,
                    "bing": report["bing"].to_dict() if report["bing"] else None,
                    "ga4": report["ga4"].to_dict() if report["ga4"] else None,
                    "analyzers": [r.to_dict() for r in report["results"]],
                }
            )
            return 0
        print(report["markdown"])
        return 0

    # --all 并发站群巡检
    targets = list(cfg.sites.values())
    if not targets:
        print("config.yaml 中尚无站点，请先运行 `web-analytics sites sync`。", file=sys.stderr)
        return 1

    fleet_reports: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(4, len(targets))) as pool:
        futures = {
            pool.submit(
                _run_single_site_report,
                cfg,
                s,
                days=days,
                start_date=args.start or "",
                end_date=args.end or "",
                compare=args.compare,
                fresh=args.fresh,
                sources=sources,
                analyzers_override=analyzers_override,
                auth_mode=args.auth_mode or "",
                export_root=export_root,
            ): s
            for s in targets
        }
        for fut in as_completed(futures):
            fleet_reports.append(fut.result())

    summary_rows: list[dict[str, Any]] = []
    for rep in fleet_reports:
        gsc: GscSnapshot | None = rep["gsc"]
        bing: BingSnapshot | None = rep["bing"]
        movers = next((r for r in rep["results"] if r.analyzer_id == "period_movers"), None)
        delta_txt = "-"
        if movers and not movers.skipped_reason:
            pct = movers.metrics.get("clicks_pct")
            delta_txt = f"{pct:+.1f}%" if pct is not None else f"{movers.metrics.get('clicks_delta', 0):+d}"
        top_rec = next((rec for r in rep["results"] for rec in r.recommendations), "-")
        summary_rows.append(
            {
                "站点": rep["site_key"],
                "GSC点击": gsc.overall.get("clicks", 0) if gsc else "-",
                "GSC展示": gsc.overall.get("impressions", 0) if gsc else "-",
                "CTR": f"{float(gsc.overall.get('ctr', 0)):.2%}" if gsc else "-",
                "均排": f"{float(gsc.overall.get('position', 0)):.1f}" if gsc else "-",
                "点击环比": delta_txt,
                "Bing点击": bing.overall.get("clicks", 0) if bing else "-",
                "头号建议": top_rec[:55] + ("…" if len(top_rec) > 55 else ""),
            }
        )
    summary_rows.sort(key=lambda r: -(r["GSC点击"] if isinstance(r["GSC点击"], int) else -1))

    if args.format == "json":
        _print_json(summary_rows)
        return 0
    print(render_fleet_markdown(summary_rows, days))
    return 0


def cmd_analyzers(args: argparse.Namespace, cfg: AppConfig) -> int:
    if args.analyzers_action == "scaffold":
        path = scaffold_custom_analyzer(cfg.custom_analyzers_dir, args.rule_id)
        print(f"✅ 已生成自定义规则模板：{path}")
        print("编辑保存后，下次运行 `web-analytics report` 或 `analyzers list` 会自动热加载生效。")
        return 0

    specs = list_analyzers(cfg.custom_analyzers_dir)
    payload = [
        {
            "id": s.id,
            "title": s.title,
            "order": s.order,
            "source": s.source,
            "description": s.description,
            "default_params": s.default_params,
        }
        for s in specs
    ]
    if args.format == "json":
        _print_json(payload)
        return 0
    print(f"已注册 SEO 诊断规则（共 {len(specs)} 条，自定义目录：{cfg.custom_analyzers_dir}）：")
    for s in specs:
        tag = "内置" if s.source == "builtin" else "自定义"
        print(f"  [{s.order:>3}] {s.id:<20} ({tag}) — {s.title}")
        print(f"        {s.description}")
    return 0


# ==============================================================================
# 参数解析器构建
# ==============================================================================


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="web-analytics",
        description="多站 SEO 与流量分析 CLI（GSC + Bing Webmaster + GA4 + 可扩展诊断引擎）",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config-dir", default="", help="覆盖配置目录（默认 ~/.config/web-analytics）")
    parser.add_argument("--auth-mode", default="", choices=["", "auto", "oauth", "service_account"], help="覆盖 Google 认证模式")
    parser.add_argument("--format", default="md", choices=["md", "json"], help="输出格式：md 或 json")

    sub = parser.add_subparsers(dest="command", required=True)

    # auth
    p_auth = sub.add_parser("auth", help="管理并检查 Google / Bing 认证状态")
    p_auth.add_argument("auth_action", choices=["login", "check"])
    p_auth.add_argument("--no-browser", action="store_true", help="仅打印授权链接不自动拉起默认浏览器（适合指定 Profile 授权）")

    # sites
    p_sites = sub.add_parser("sites", help="查看或自动同步多站点配置")
    p_sites.add_argument("sites_action", choices=["list", "sync"])

    # gsc
    p_gsc = sub.add_parser("gsc", help="Google Search Console 数据拉取与单 URL 收录抽查")
    gsc_sub = p_gsc.add_subparsers(dest="gsc_action", required=True)
    p_gsc_fetch = gsc_sub.add_parser("fetch", help="拉取单站全维度 GSC 数据")
    p_gsc_fetch.add_argument("--site", required=True)
    p_gsc_fetch.add_argument("--days", type=int, default=None)
    p_gsc_fetch.add_argument("--start", default="")
    p_gsc_fetch.add_argument("--end", default="")
    p_gsc_fetch.add_argument("--compare", action=argparse.BooleanOptionalAction, default=True)
    p_gsc_fetch.add_argument("--fresh", action="store_true", help="包含近 24 小时未完全结算的新鲜数据")
    p_gsc_fetch.add_argument("--no-cross", action="store_true", help="跳过 query×page×country×device 四维交叉拉取")
    p_gsc_fetch.add_argument("--export-dir", default="")
    p_gsc_fetch.add_argument("--no-export", action="store_true")

    p_gsc_inspect = gsc_sub.add_parser("inspect", help="抽查单条 URL 收录状态")
    p_gsc_inspect.add_argument("--site", required=True)
    p_gsc_inspect.add_argument("--url", required=True)

    # bing
    p_bing = sub.add_parser("bing", help="Bing Webmaster 数据拉取与官方关键词搜索量调研")
    bing_sub = p_bing.add_subparsers(dest="bing_action", required=True)
    p_bing_fetch = bing_sub.add_parser("fetch", help="拉取单站 Bing 数据")
    p_bing_fetch.add_argument("--site", required=True)
    p_bing_fetch.add_argument("--days", type=int, default=None)
    p_bing_fetch.add_argument("--start", default="")
    p_bing_fetch.add_argument("--end", default="")

    p_bing_kw = bing_sub.add_parser("keyword", help="查询 Bing 官方关键词月度搜索量")
    p_bing_kw.add_argument("query")
    p_bing_kw.add_argument("--country", default="us")
    p_bing_kw.add_argument("--language", default="en-US")

    # ga4
    p_ga4 = sub.add_parser("ga4", help="Google Analytics 4 数据拉取")
    ga4_sub = p_ga4.add_subparsers(dest="ga4_action", required=True)
    p_ga4_fetch = ga4_sub.add_parser("fetch", help="拉取单站 GA4 数据")
    p_ga4_fetch.add_argument("--site", required=True)
    p_ga4_fetch.add_argument("--property-id", default="")
    p_ga4_fetch.add_argument("--days", type=int, default=None)
    p_ga4_fetch.add_argument("--start", default="")
    p_ga4_fetch.add_argument("--end", default="")

    # report
    p_rep = sub.add_parser("report", help="综合取数 + 运行可扩展 SEO 诊断引擎并导出资产")
    p_rep.add_argument("--site", default="", help="站点别名或域名")
    p_rep.add_argument("--all", action="store_true", help="并发巡检 config.yaml 中的全部站点")
    p_rep.add_argument("--days", type=int, default=None)
    p_rep.add_argument("--start", default="")
    p_rep.add_argument("--end", default="")
    p_rep.add_argument("--compare", action=argparse.BooleanOptionalAction, default=True)
    p_rep.add_argument("--fresh", action="store_true")
    p_rep.add_argument("--sources", default="gsc,bing,ga4", help="逗号分隔启用的数据源：gsc,bing,ga4")
    p_rep.add_argument("--analyzers", default="", help="逗号分隔只运行指定规则 ID")
    p_rep.add_argument("--export-dir", default="")
    p_rep.add_argument("--no-export", action="store_true")

    # analyzers
    p_ana = sub.add_parser("analyzers", help="查看已注册 SEO 诊断规则或生成自定义规则模板")
    ana_sub = p_ana.add_subparsers(dest="analyzers_action", required=True)
    ana_sub.add_parser("list", help="列出全部内置与自定义规则")
    p_ana_sc = ana_sub.add_parser("scaffold", help="生成自定义规则模板")
    p_ana_sc.add_argument("rule_id")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = load_config(args.config_dir or None)

    handlers = {
        "auth": cmd_auth,
        "sites": cmd_sites,
        "gsc": cmd_gsc,
        "bing": cmd_bing,
        "ga4": cmd_ga4,
        "report": cmd_report,
        "analyzers": cmd_analyzers,
    }
    try:
        return handlers[args.command](args, cfg)
    except (AuthError, BingError, ValueError, FileExistsError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
