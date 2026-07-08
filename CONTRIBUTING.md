# 贡献指南

感谢你对 Football Video Analysis 项目的关注！本文档描述如何向本项目提交贡献。

## 行为准则

参与本项目即表示你同意遵守 [Code of Conduct](.github/CODE_OF_CONDUCT.md)。请在所有交流中保持尊重与包容。

## 快速上手

### 开发环境准备

参考 [README.md](README.md) 的「快速开始」章节完成本地环境搭建。开发需要以下工具：

- Python 3.10+（推荐 3.11）
- Node.js 18+
- Redis 7.0+
- FFmpeg 6.0+

### 本地启动开发环境

```bash
# 一键启动所有依赖服务
./manage.sh start

# 或手动启动（见 README.md「手动启动」章节）
```

### 运行测试

提交前请确保所有测试通过：

```bash
cd backend
.venv/bin/python -m pytest tests/ -v
```

测试使用 Fake TOS/Ark 客户端，无需真实密钥。

## 贡献流程

### 1. Fork & Clone

```bash
git clone https://github.com/<your-username>/Football-Video-Analysis.git
cd Football-Video-Analysis
git remote add upstream https://github.com/<original-owner>/Football-Video-Analysis.git
```

### 2. 创建分支

始终从最新的 `main` 分支拉取新分支：

```bash
git checkout main
git pull upstream main
git checkout -b feat/your-feature     # 新功能
git checkout -b fix/your-bugfix       # Bug 修复
git checkout -b docs/your-docs        # 文档改进
```

分支命名约定：

| 前缀 | 用途 | 示例 |
|------|------|------|
| `feat/` | 新功能 | `feat/add-export-csv` |
| `fix/` | Bug 修复 | `fix/tos-orphan-objects` |
| `docs/` | 文档改进 | `docs/update-api-reference` |
| `refactor/` | 代码重构 | `refactor/extract-time-utils` |
| `test/` | 测试补充 | `test/add-pipeline-tests` |
| `chore/` | 构建/工具 | `chore/upgrade-deps` |

### 3. 编码与提交

**代码规范：**

- **Python**：遵循 [PEP 8](https://peps.python.org/pep-0008/)，使用 [Black](https://github.com/psf/black) 风格（行宽 100）
- **TypeScript/React**：通过 TypeScript 严格模式检查（`npm run lint`）
- 所有公共类和函数必须有 docstring，描述功能、参数、返回值、异常
- 新增服务层函数签名应保持与同类函数参数一致（如 `db: Session` 始终作为首参）
- 单一职责原则：一个函数只做一件事
- DRY 原则：复用 `app/core/` 下的工具函数（如 `utcnow()`），避免重复实现

**提交信息规范（Conventional Commits）：**

```
<type>(<scope>): <subject>

<body>

<footer>
```

| type | 说明 |
|------|------|
| `feat` | 新功能 |
| `fix` | Bug 修复 |
| `docs` | 文档变更 |
| `style` | 代码格式（不影响功能） |
| `refactor` | 重构（非新功能、非修复） |
| `test` | 测试相关 |
| `chore` | 构建/工具/依赖 |

示例：

```
feat(api): add CSV export endpoint for analysis results

Add GET /api/v1/tasks/{id}/export?format=csv to export events as CSV.
Reuses build_summary() to ensure format parity with JSON export.

Closes #42
```

### 4. 提交 Pull Request

```bash
git push origin feat/your-feature
```

然后在 GitHub 上创建 PR，目标分支为 `upstream/main`。PR 模板会引导你填写：

- 变更摘要
- 变更类型（feat/fix/docs 等）
- 测试方式
- 关联 Issue

### 5. 代码审查

维护者会审查你的 PR，请关注以下要点：

- [ ] 测试通过且覆盖了新功能
- [ ] 没有引入新的安全风险（密钥泄露、SQL 注入、路径遍历等）
- [ ] 没有引入新的死代码或重复实现
- [ ] 新增公共 API 有对应文档
- [ ] 日志不泄露敏感字段（AK/SK/API Key）

## 开发约定

### 架构分层

```
API 层 (app/api/)        → 只做请求解析、调用 service、返回响应
Service 层 (app/services/) → 业务逻辑，不直接处理 HTTP
Task 层 (app/tasks/)     → Celery 异步任务编排
Model 层 (app/models/)   → SQLAlchemy ORM，不含业务逻辑
```

### 错误处理

- 业务错误抛出 `AppError` 子类（见 `app/core/errors.py`），携带稳定 `error_code`
- 服务层不捕获 `AppError`（由全局 handler 统一处理）
- 外部依赖（TOS/Ark）的异常在 service 层转换为 `AppError` 子类
- 不要用 `except Exception: pass` 吞掉异常，至少要 `logger.warning` 记录

### 日志规范

- 使用 `from app.core.logging import get_logger` 获取 logger
- 日志为 JSON 格式，自动脱敏敏感字段
- 关键操作携带 `extra={"task_id": ..., "video_id": ..., "stage": ...}` 上下文

### 数据库操作

- 在 `with SessionLocal() as db:` 块内访问 ORM 属性
- `db.commit()` 后对象变为 detached，需要提前提取所需字段值
- 状态机转换必须通过 `assert_task_transition` 校验

### 测试规范

- 测试文件放在 `backend/tests/` 下，命名 `test_*.py`
- 使用 Fake 客户端（`FakeTosClient`、`FakeArkClient`），不依赖真实密钥
- 测试名清晰描述被测行为：`test_upload_rejects_unsupported_format`
- 每个测试独立，不依赖其他测试的执行顺序或共享状态

## 报告问题

- **Bug 报告**：使用 [Bug Report 模板](.github/ISSUE_TEMPLATE/bug_report.md)
- **功能请求**：使用 [Feature Request 模板](.github/ISSUE_TEMPLATE/feature_request.md)
- **安全漏洞**：请勿公开 Issue，按 [安全策略](SECURITY.md) 私密报告

## 许可证

提交的代码将在 [MIT License](LICENSE) 下发布。提交 PR 即表示你同意该许可。
