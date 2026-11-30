---
name: web-analytics-skill
description: 多站 SEO 与网站流量分析技能（Google Search Console + Bing Webmaster Tools + GA4 官方 API + 可扩展 SEO 诊断引擎）。当用户需要查 GSC/Bing/GA4 流量数据、多站群一键巡检、做周期环比复盘、挖高曝光低点击 CTR 洼地、找第 2 页冲刺词、对比多语种/跨引擎表现、查询 Bing 关键词搜索量或抽查重点 URL 收录状态时使用。
---

# Web Analytics Skill（Thunder Lake 升级版）

通过官方 API 以毫秒级速度拉取 **Google Search Console (GSC)**、**Bing Webmaster Tools** 与 **Google Analytics 4 (GA4)** 全量数据，并调用内置及可扩展的本地 SEO 诊断引擎，输出结构化 Markdown 报告与完整 CSV/JSON 数据资产。

## 与 `/web-access` 浏览器的分工边界

| 任务类型 | 首选方式 | 原因 |
|---|---|---|
| 日常看盘、周期复盘、多站群巡检（`--all`）、`query×page×country×device` 交叉分析、CTR 洼地/冲刺词挖掘、Google vs Bing 对比、Sitemap 状态、单 URL 收录抽查 | **本技能（`web-analytics` CLI）** | 速度极快（1–5 秒）、突破网页 1,000 行上限（自动翻页至 25,000+ 行）、原生支持多维交叉与双认证自动兜底 |
| 查看全站「网页编入索引」未收录分类详情清单（如“已抓取-尚未编入索引”的具体 25 个 URL）、手动请求编入索引、验证修复、站点权限管理 | **`/web-access`（`thunder-lake` Profile 12，端口 `3457`）** | Google 官方 API 未开放全站未收录分类汇总清单与后台写入动作 |

## 前置检查与凭证目录

所有密钥与站点映射**统一存放在 `~/.config/web-analytics/`**（与代码仓库隔离，防止误提交）：

- `~/.config/web-analytics/.env`：`BING_API_KEY`、`WEB_ANALYTICS_AUTH_MODE=auto`
- `~/.config/web-analytics/client_secret.json` + `token.json`：Google OAuth 2.0 桌面端（一次登录覆盖账号下全部站点）
- `~/.config/web-analytics/service_account.json`：Google Service Account 兜底凭证（当 OAuth 测试态 7 天过期时自动无感切换）
- `~/.config/web-analytics/config.yaml`：多站点对齐映射与分析器阈值（可由 `sites sync` 自动生成）
- `~/.config/web-analytics/analyzers/*.py`：用户自定义 SEO 诊断规则目录（自动热加载）

执行任何取数前，先校验命令与认证状态（沙箱内若 `$HOME` 被重定向，请显式传入 `HOME=/Users/qishen-zhen`）：

```bash
web-analytics auth check
# 若当前 PATH 未含 web-analytics，使用：
# uv --directory /Users/qishen-zhen/Projects/web-analytics-skill run web-analytics auth check
```

若 Google 未就绪：
- 已有 `client_secret.json` → 引导用户执行 `web-analytics auth login` 完成一次浏览器授权；
- 或放置 `service_account.json` 并将服务账号邮箱添加到目标 GSC 站点权限（受限用户即可）。

## 标准工作流命令

### 1. 首次同步账号下全部站点（GSC + Bing 自动合并）
```bash
web-analytics sites sync
web-analytics sites list
```

### 2. 单站深度 SEO 诊断（推荐主力命令）
自动对齐 GSC + Bing + GA4（未配自动跳过），拉取 28 天数据 + 上一周期环比 + 4 维交叉表，运行全部诊断规则并导出 CSV/JSON/Markdown：
```bash
web-analytics report --site 7dstest.app --days 28 --compare
```
- 仅查近 7 天含最新未结算数据：`web-analytics report --site 7dstest.app --days 7 --fresh`
- 只输出机器可读 JSON：`web-analytics --format json report --site 7dstest.app --no-export`
- 只运行特定诊断规则：`web-analytics report --site 7dstest.app --analyzers ctr_opportunity,striking_distance`

### 3. 全站群一键并发巡检
```bash
web-analytics report --all --days 7 --compare
```

### 4. 单点功能速查
```bash
# 抽查重点 URL 的实时收录状态与 Canonical
web-analytics gsc inspect --site 7dstest.app --url https://7dstest.app/ru/test-7-dobrodetelei

# 查询 Bing 官方关键词月度搜索量（Exact / Broad）
web-analytics bing keyword "7 deadly sins test" --country us --language en-US

# 查看已注册的全部内置 + 自定义 SEO 诊断规则
web-analytics analyzers list

# 一键生成自定义 SEO 诊断规则模板（自动热加载）
web-analytics analyzers scaffold cannibalization
```

## 交付规范（Agent 回复时遵守）

1. **先给结论再给证据**：总结「整体盘面与环比变化 → 核心亮点/风险 → Top 2–3 最高性价比落地动作」。
2. **口径透明**：自动结合 `cross_engine` 诊断结果提示 GSC 匿名长尾词差额（以全站 `overall`/`daily`/`pages` 为总盘口径，不把 `queries` 求和当全站总数）。
3. **附上资产路径**：给出本次落盘的导出目录（含 `report.md`、`bundle.json` 及全套 CSV）方便用户复核。
