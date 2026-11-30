# web_analytics/
> L2 | 父级: ../../CLAUDE.md

成员清单
__init__.py: 包版本元信息声明，暴露 __version__
config.py: 配置与密钥路径单一真相源，管理 ~/.config/web-analytics/、域名归一化、sites.yaml 读写与解析
auth.py: Google 双模式认证层，支持 OAuth 2.0 桌面端与 Service Account，auto 模式失效自动兜底切换
gsc.py: Google Search Console REST API 客户端（基于 AuthorizedSession/requests 原生支持系统代理），支持多站枚举、25,000 行自动翻页、4维交叉、环比、Sitemap 与 URL 抽查
bing.py: Bing Webmaster JSON API 客户端，含微软 /Date(...)/ 窗口解析、多站枚举、日趋势、抓取统计与关键词搜索量
ga4.py: GA4 Data API v1beta 可选客户端，透明复用双模式 Google 凭证，补充自然搜索着陆页留存质量
export.py: 双轨输出与落盘层，渲染单站/站群 Markdown 报告并写出 bundle.json 与全套 UTF-8-SIG CSV
cli.py: 统一 `web-analytics` CLI 编排器，提供 auth/sites/gsc/bing/ga4/report/analyzers 七大子命令与站群并发巡检
analyzers/: 插件化可扩展 SEO 诊断引擎子包（详见 analyzers/CLAUDE.md）

[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
