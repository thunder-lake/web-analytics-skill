"""
[INPUT]: 依赖 dataclasses/importlib/pathlib 标准库，消费 gsc/bing/ga4 快照结构
[OUTPUT]: 对外提供 AnalysisContext / AnalysisResult / AnalyzerSpec / register_analyzer / list_analyzers / load_custom_analyzers / run_analyzers / scaffold_custom_analyzer
[POS]: 可扩展 SEO 诊断引擎内核：定义统一数据契约、声明式插件注册表与外部自定义规则热加载机制
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from __future__ import annotations

import importlib.util
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..bing import BingSnapshot
from ..ga4 import Ga4Snapshot
from ..gsc import GscSnapshot

# ==============================================================================
# 统一输入/输出数据契约
# ==============================================================================


@dataclass
class AnalysisContext:
    """传递给每个 SEO 诊断规则的标准化只读数据上下文。"""

    site_key: str
    gsc: GscSnapshot | None = None
    bing: BingSnapshot | None = None
    ga4: Ga4Snapshot | None = None
    config_params: dict[str, dict[str, Any]] = field(default_factory=dict)
    runtime_params: dict[str, dict[str, Any]] = field(default_factory=dict)

    def params(self, analyzer_id: str, defaults: dict[str, Any] | None = None) -> dict[str, Any]:
        """按优先级合并规则参数：内置默认 < config.yaml < 运行期覆盖。"""
        merged: dict[str, Any] = dict(defaults or {})
        merged.update(self.config_params.get(analyzer_id) or {})
        merged.update(self.runtime_params.get(analyzer_id) or {})
        return merged


@dataclass
class AnalysisResult:
    """单个 SEO 诊断规则的标准化输出结果（同时驱动 Markdown 报告与 JSON/CSV 导出）。"""

    analyzer_id: str
    title: str
    severity: str = "info"  # info | opportunity | warning | critical
    summary: str = ""
    items: list[dict[str, Any]] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    skipped_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


AnalyzerFn = Callable[[AnalysisContext], AnalysisResult]


@dataclass(frozen=True)
class AnalyzerSpec:
    """已注册规则的元信息。"""

    id: str
    title: str
    description: str
    fn: AnalyzerFn
    default_params: dict[str, Any] = field(default_factory=dict)
    order: int = 100
    source: str = "builtin"


# ==============================================================================
# 插件注册表与热加载机制
# ==============================================================================

_REGISTRY: dict[str, AnalyzerSpec] = {}
_LOADED_CUSTOM_PATHS: set[Path] = set()
_CURRENT_LOAD_SOURCE = "builtin"


def register_analyzer(
    analyzer_id: str,
    *,
    title: str,
    description: str,
    default_params: dict[str, Any] | None = None,
    order: int = 100,
) -> Callable[[AnalyzerFn], AnalyzerFn]:
    """声明式注册一个 SEO 诊断规则，新增规则只需写一个纯函数并挂此装饰器。"""

    def decorator(fn: AnalyzerFn) -> AnalyzerFn:
        _REGISTRY[analyzer_id] = AnalyzerSpec(
            id=analyzer_id,
            title=title,
            description=description,
            fn=fn,
            default_params=dict(default_params or {}),
            order=order,
            source=_CURRENT_LOAD_SOURCE,
        )
        return fn

    return decorator


def load_custom_analyzers(custom_dir: Path | None) -> list[str]:
    """动态加载 ~/.config/web-analytics/analyzers/*.py 下的外部自定义规则。"""
    global _CURRENT_LOAD_SOURCE
    loaded: list[str] = []
    if not custom_dir or not custom_dir.is_dir():
        return loaded

    for py_file in sorted(custom_dir.glob("*.py")):
        if py_file.name.startswith("_"):
            continue
        resolved = py_file.resolve()
        if resolved in _LOADED_CUSTOM_PATHS:
            continue
        module_name = f"web_analytics_custom_{py_file.stem}"
        spec = importlib.util.spec_from_file_location(module_name, resolved)
        if spec is None or spec.loader is None:
            continue
        prev_source = _CURRENT_LOAD_SOURCE
        _CURRENT_LOAD_SOURCE = f"custom:{resolved}"
        try:
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            _LOADED_CUSTOM_PATHS.add(resolved)
            loaded.append(str(resolved))
        finally:
            _CURRENT_LOAD_SOURCE = prev_source
    return loaded


def list_analyzers(custom_dir: Path | None = None) -> list[AnalyzerSpec]:
    """按 order 排序列出所有已注册规则（含内置 + 用户自定义）。"""
    load_custom_analyzers(custom_dir)
    return sorted(_REGISTRY.values(), key=lambda s: (s.order, s.id))


def run_analyzers(
    ctx: AnalysisContext,
    *,
    enabled: list[str] | None = None,
    disabled: list[str] | None = None,
    custom_dir: Path | None = None,
) -> list[AnalysisResult]:
    """按顺序执行已启用的规则，单条规则报错会被隔离记录而不中断整份报告。"""
    specs = list_analyzers(custom_dir)
    enabled_set = {x.strip() for x in (enabled or []) if x.strip()}
    disabled_set = {x.strip() for x in (disabled or []) if x.strip()}

    results: list[AnalysisResult] = []
    for spec in specs:
        if enabled_set and spec.id not in enabled_set:
            continue
        if spec.id in disabled_set:
            continue
        try:
            res = spec.fn(ctx)
        except Exception as exc:
            res = AnalysisResult(
                analyzer_id=spec.id,
                title=spec.title,
                severity="warning",
                summary=f"规则执行异常：{exc}",
                skipped_reason=str(exc),
            )
        results.append(res)
    return results


# ==============================================================================
# 自定义规则脚手架（方便后续零成本扩展新 SEO 规则）
# ==============================================================================


def scaffold_custom_analyzer(custom_dir: Path, rule_id: str) -> Path:
    """在 ~/.config/web-analytics/analyzers/ 下生成即开即用的自定义规则模板。"""
    safe_id = re.sub(r"[^a-z0-9_]+", "_", rule_id.strip().lower()).strip("_")
    if not safe_id:
        raise ValueError("规则 ID 不能为空且需包含字母或数字")
    custom_dir.mkdir(parents=True, exist_ok=True)
    target = custom_dir / f"{safe_id}.py"
    if target.exists():
        raise FileExistsError(f"自定义规则已存在：{target}")

    template = f'''"""自定义 SEO 诊断规则：{safe_id}（放置于 ~/.config/web-analytics/analyzers/ 会被自动加载）。"""

from web_analytics.analyzers.base import AnalysisContext, AnalysisResult, register_analyzer

DEFAULTS = {{
    "min_impressions": 20,
    "top_n": 15,
}}


@register_analyzer(
    "{safe_id}",
    title="自定义规则：{safe_id}",
    description="示例：在此描述该规则检查什么 SEO 机会或风险。",
    default_params=DEFAULTS,
    order=200,
)
def analyze_{safe_id}(ctx: AnalysisContext) -> AnalysisResult:
    if not ctx.gsc:
        return AnalysisResult(
            analyzer_id="{safe_id}",
            title="自定义规则：{safe_id}",
            skipped_reason="缺少 GSC 数据",
        )

    p = ctx.params("{safe_id}", DEFAULTS)
    min_impr = int(p["min_impressions"])
    top_n = int(p["top_n"])

    # 在此编写你的过滤/诊断逻辑（可自由访问 ctx.gsc / ctx.bing / ctx.ga4）
    items = [
        {{
            "query": row["query"],
            "impressions": row["impressions"],
            "clicks": row["clicks"],
            "ctr": f"{{row['ctr']:.2%}}",
            "position": row["position"],
        }}
        for row in ctx.gsc.queries
        if row["impressions"] >= min_impr
    ][:top_n]

    return AnalysisResult(
        analyzer_id="{safe_id}",
        title="自定义规则：{safe_id}",
        severity="opportunity" if items else "info",
        summary=f"命中 {{len(items)}} 条符合条件的候选记录。",
        items=items,
        recommendations=["根据业务目标补充该规则的具体落地动作建议。"],
    )
'''
    target.write_text(template, encoding="utf-8")
    return target
