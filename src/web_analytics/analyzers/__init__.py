"""
[INPUT]: 导入内置 6 大诊断规则模块以完成声明式注册，转发 base 契约与调度接口
[OUTPUT]: 对外提供 AnalysisContext / AnalysisResult / register_analyzer / list_analyzers / run_analyzers / scaffold_custom_analyzer
[POS]: analyzers 子包入口，确保所有内置规则在导入包时自动注册完成
[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
"""

from . import (
    cross_engine,
    ctr_opportunity,
    locale_breakdown,
    period_movers,
    site_health,
    striking_distance,
)
from .base import (
    AnalysisContext,
    AnalysisResult,
    AnalyzerSpec,
    list_analyzers,
    load_custom_analyzers,
    register_analyzer,
    run_analyzers,
    scaffold_custom_analyzer,
)

__all__ = [
    "AnalysisContext",
    "AnalysisResult",
    "AnalyzerSpec",
    "list_analyzers",
    "load_custom_analyzers",
    "register_analyzer",
    "run_analyzers",
    "scaffold_custom_analyzer",
    "ctr_opportunity",
    "striking_distance",
    "period_movers",
    "locale_breakdown",
    "cross_engine",
    "site_health",
]
