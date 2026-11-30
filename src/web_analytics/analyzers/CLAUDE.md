# analyzers/
> L2 | 父级: ../CLAUDE.md

成员清单
__init__.py: 子包入口，导入内置 6 大规则触发声明式注册并重导出契约与调度 API
base.py: 诊断引擎内核，定义 AnalysisContext/AnalysisResult、@register_analyzer 注册表、外部规则热加载与脚手架生成
ctr_opportunity.py: 内置规则 #1（order=10），基于排位期望 CTR 基准线与 query×page 交叉表定位 TDK 优化洼地
striking_distance.py: 内置规则 #2（order=20），挖掘排名 8–20 位高曝光冲刺潜力词及主力落地页
period_movers.py: 内置规则 #3（order=30），对比上一等长周期计算总盘环比增速并捕捉暴涨/掉量页面
locale_breakdown.py: 内置规则 #4（order=40），按 URL 语言目录前缀聚合多语种出海站点表现
cross_engine.py: 内置规则 #5（order=50），输出 Google vs Bing 词库套利机会、GSC 匿名长尾占比与设备结构差异
site_health.py: 内置规则 #6（order=60），联动 GSC Sitemap、Bing 抓取异常与 GA4 自然着陆页高跳出诊断

[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
