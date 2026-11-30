# web-analytics-skill - 多站 SEO 数据引擎与 AI Agent 技能
Python 3.11+ + google-auth + google-auth-oauthlib + requests[socks] + PyYAML + pytest

<directory>
src/web_analytics/ - 核心取数客户端、双模式认证、双轨导出与 CLI 编排 (1子目录: analyzers/)
src/web_analytics/analyzers/ - 插件化可扩展 SEO 诊断引擎（契约注册表 + 6大内置规则 + 外部热加载）
tests/ - 全链路 Mock 单元测试套件（配置/认证/三端客户端/可扩展分析器/CLI与导出）
</directory>

<config>
pyproject.toml - 包构建元数据、依赖声明与 `web-analytics` CLI 入口
SKILL.md - AI Agent 技能说明书（含 API 与 /web-access 浏览器边界分工）
README.md - 安装配置、双模式认证指南与诊断引擎扩展文档
config.example.yaml - 多站点映射与分析器参数模板（实际运行位于 ~/.config/web-analytics/config.yaml）
.env.example - 环境变量模板（实际密钥位于 ~/.config/web-analytics/.env）
</config>
