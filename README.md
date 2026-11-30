# web-analytics-skill

> 基于 [SeoToolkit/web-analytics-agent-skill](https://github.com/SeoToolkit/web-analytics-agent-skill) 深度重构升级的 **多站 SEO 数据引擎 & AI Agent Skill**（由 `thunder-lake` 维护）。

对接 **Google Search Console (GSC)**、**Bing Webmaster Tools** 与 **Google Analytics 4 (GA4)** 官方 API，专为多站点矩阵与 AI Agent 自动化 SEO 诊断设计。

---

## 核心升级亮点（对比原版）

| 能力 | 原版脚本 | `web-analytics-skill` v2.0 |
|---|---|---|
| **多站点支持** | `.env` 写死单站 | `sites sync` 自动枚举并合并 GSC + Bing 全部站点，`report --all` 并发巡检全站群 |
| **Google 认证** | 仅 OAuth 2.0（测试态 7 天过期即断） | **OAuth 2.0 + Service Account 双模式**：默认 OAuth 一键通吃全站，刷新失效自动无感切 Service Account 兜底 |
| **GSC 数据完整度** | 仅总盘 + Top 3 查询词 | 自动翻页突破 1,000 行（至 25,000+ 行），拉齐日趋势、全量词/页/国家/设备、**`query×page×country×device` 四维交叉表**、周期环比、Sitemap 状态与单 URL 收录抽查 |
| **Bing Webmaster** | 缺少 `.env` 加载、仅词/页 | 自动多站枚举、修复微软 `/Date(...)/` 日期窗口对齐，补齐 **日趋势 (`GetRankAndTrafficStats`)**、**抓取监控 (`GetCrawlStats`)** 与 **CLI 关键词搜索量调研** |
| **GA4 联动** | 未配置直接报错退出 | 优雅可选跳过；已配站点自动补充 **Organic Search 自然着陆页跳出率与停留时长** |
| **SEO 诊断引擎** | 无（仅打印原始文本） | **插件化可扩展诊断引擎**：内置 6 大规则 + 支持 `config.yaml` 调参 + `~/.config/web-analytics/analyzers/*.py` 热加载自定义规则 |
| **安全与工程化** | 密钥放仓库目录、路径易错位 | 凭证统一隔离在 `~/.config/web-analytics/`，支持 `uv` 安装为全局 `web-analytics` CLI，双轨输出 Markdown + JSON/CSV |

---

## 一、快速安装

本机已装 `uv`（推荐，一行装成全局可编辑 CLI，代码改动实时生效）：

```bash
git clone https://github.com/thunder-lake/web-analytics-skill.git
cd web-analytics-skill
uv tool install --editable .
```

验证安装：

```bash
web-analytics --version
web-analytics analyzers list
```

> 若使用常规 Python venv：`python3 -m venv .venv && source .venv/bin/activate && pip install -e .`

---

## 二、凭证配置（一次性完成，安全隔离在 `~/.config/web-analytics/`）

初始化配置目录：

```bash
mkdir -p ~/.config/web-analytics/analyzers
cp .env.example ~/.config/web-analytics/.env
cp config.example.yaml ~/.config/web-analytics/config.yaml
```

### 1. Google 凭证（OAuth 2.0 主力 + Service Account 兜底）

#### A. OAuth 2.0 桌面端（推荐先配：一次登录通吃账号下所有站）
1. 进入 [Google Cloud Console](https://console.cloud.google.com/) 创建或选择一个项目。
2. 在 **API 和服务 → 库** 中启用：
   - **Google Search Console API**
   - **Google Analytics Data API**（如使用 GA4）
3. 配置 **OAuth 同意屏幕**：选择外部（External），将你的 Google 账号邮箱加入测试用户（如果希望长期不触发 7 天过期，可在同意屏幕将应用状态切换为“发布”，或在下面同时配好 Service Account 兜底）。
4. 进入 **凭据 → + 创建凭据 → OAuth 客户端 ID**，类型选择 **桌面应用 (Desktop app)**，下载 JSON 保存为：
   ```text
   ~/.config/web-analytics/client_secret.json
   ```
5. 执行一次登录：
   ```bash
   web-analytics auth login
   ```

#### B. Service Account 服务账号（强烈建议同时配齐：永不过期自动兜底）
1. 在同一个 GCP 项目进入 **IAM 与管理 → 服务账号 → 创建服务账号**，生成 JSON 密钥并保存为：
   ```text
   ~/.config/web-analytics/service_account.json
   ```
2. 复制 JSON 里的 `client_email`（形如 `xxx@project.iam.gserviceaccount.com`），添加到 GSC 站点的「设置 → 用户和权限 → 添加用户（受限权限即可）」（以及 GA4 的「查看者」）。
3. 当 `WEB_ANALYTICS_AUTH_MODE=auto`（默认）时：日常优先使用 OAuth 2.0；若 OAuth 7 天过期或刷新失败，自动无感切换到 Service Account，绝不中断任务。也可随时通过 `--auth-mode service_account` 或 `--auth-mode oauth` 强制指定。

### 2. Bing Webmaster API Key（30 秒搞定）
1. 登录 [Bing Webmaster Tools](https://www.bing.com/webmasters/)。
2. 点击右上角齿轮 **设置 → API 访问 → API 密钥 → 生成**。
3. 填入 `~/.config/web-analytics/.env` 的 `BING_API_KEY=...`。

### 3. 检查状态 & 自动同步全部站点
```bash
web-analytics auth check
web-analytics sites sync
web-analytics sites list
```

---

## 三、常用命令速查

```bash
# 单站深度诊断（GSC + Bing + GA4 联动 + 环比 + 导出完整 CSV/JSON + Markdown 报告）
web-analytics report --site 7dstest.app --days 28 --compare

# 全站群一键并发巡检（输出红黑榜总览）
web-analytics report --all --days 7 --compare

# 拉取包含近 24h 未完全结算的新鲜数据
web-analytics report --site 7dstest.app --days 7 --fresh

# 只运行指定诊断规则
web-analytics report --site 7dstest.app --analyzers ctr_opportunity,locale_breakdown

# 抽查单条 URL 的实时收录状态与 Canonical
web-analytics gsc inspect --site 7dstest.app --url https://7dstest.app/ru/test-7-dobrodetelei

# 查询 Bing 官方关键词搜索量
web-analytics bing keyword "7 deadly sins test" --country us --language en-US
```

---

## 四、可扩展 SEO 诊断引擎（如何持续迭代新规则）

所有诊断规则都围绕统一的 `AnalysisContext`（输入）与 `AnalysisResult`（输出）契约编写，支持 **3 种零痛点扩展方式**：

1. **免代码调参**：直接在 `~/.config/web-analytics/config.yaml` 的 `analyzers.params` 下修改任意规则的阈值（如 `min_impressions`、`max_position`、`benchmark_ratio`），或通过 `enabled` / `disabled` 开关规则。
2. **外部热加载自定义规则（无需改仓库代码）**：
   ```bash
   # 自动在 ~/.config/web-analytics/analyzers/ 下生成规则模板
   web-analytics analyzers scaffold keyword_cannibalization
   ```
   编辑生成的 Python 文件后，下次运行 `web-analytics report` 或 `analyzers list` 会**自动发现并生效**。
3. **沉淀为内置规则**：把验证好用的自定义规则直接移入 `src/web_analytics/analyzers/` 并在 `analyzers/__init__.py` 导入即可随仓库发布给全团队。

### 内置 6 大诊断规则

| 顺序 | 规则 ID | 说明 |
|---:|---|---|
| 10 | `ctr_opportunity` | **CTR 洼地榜**：按排位分桶期望 CTR 基准线，基于 `query×page` 交叉数据精准定位改 TDK 收益最高的页面与词 |
| 20 | `striking_distance` | **第 2 页冲刺词榜**：筛选排名 8–20 位、曝光充沛的高潜力词与主力落地页 |
| 30 | `period_movers` | **周期环比异动榜**：对比上一等长周期的总盘变化及暴涨/掉量 Top 页面 |
| 40 | `locale_breakdown` | **多语种目录汇总**：自动按 `/vi/`、`/ru/`、`/es/` 等语言前缀汇总出海站各语种盘面 |
| 50 | `cross_engine` | **跨引擎机会与结构**：Google vs Bing 词库套利机会 + GSC 匿名长尾占比 + 移动端/桌面端结构差异 |
| 60 | `site_health` | **技术健康与进站质量**：GSC Sitemap 报错 + Bing 抓取错误 + GA4 自然搜索高跳出着陆页联动 |

---

## 五、开发与测试

```bash
uv sync --extra dev
uv run pytest -v
```

## License & Attribution

MIT License. Forked and redesigned from [SeoToolkit/web-analytics-agent-skill](https://github.com/SeoToolkit/web-analytics-agent-skill).
