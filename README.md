# 足球视频分析 Demo

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688.svg)](https://fastapi.tiangolo.com/)
[![React 18](https://img.shields.io/badge/React-18-61DAFB.svg)](https://react.dev/)

基于火山引擎方舟（Ark）豆包多模态大模型和 TOS 对象存储的足球比赛视频分析系统。

## 功能概览

- **自动发现**：输入 TOS 目录 URI，自动扫描并识别同一场比赛的分段视频文件
- **多模态分析**：调用豆包多模态模型识别 24 类标准足球事件
- **事件聚合**：跨视频分段去重、关联，生成全场比赛事件汇总
- **后台执行**：任务提交后立即返回 202，后台 Worker 独立执行，支持取消、重试
- **JSON 导出**：一键导出结构化事件数据
- **提示词管理**：支持自定义提示词模板，版本控制，模板快照

### 识别的事件类型

| 优先级 | 事件 |
|--------|------|
| P0 | SHOT、PENALTY、CORNER、FREE_KICK、SAVE、GOAL |
| P1 | PASS、CROSS、ASSIST、DRIBBLE、TACKLE、INTERCEPTION、CLEARANCE、BLOCK、FOUL、YELLOW_CARD、RED_CARD、OWN_GOAL、SUBSTITUTION、KICKOFF、HALF_TIME、FULL_TIME、GOAL_KICK、THROW_IN |

## 技术栈

| 层 | 技术 |
|----|------|
| 前端 | React 18 + TypeScript + Vite + React Router |
| 后端 | FastAPI + Pydantic v2 + SQLAlchemy 2.0 |
| 任务队列 | Celery + Redis |
| 数据库 | SQLite (WAL 模式) |
| 对象存储 | 火山引擎 TOS（官方 `tos` SDK） |
| AI 模型 | 火山引擎方舟 Ark — doubao-seed-2-1-pro-260628 |
| Ark SDK | `volcenginesdkarkruntime.AsyncArk`（`volcengine-python-sdk[ark]==5.0.37`） |
| 视频转码 | FFmpeg (AVI → MP4) |

## 系统架构

```mermaid
graph TB
    subgraph Client["客户端"]
        UI["React 前端<br/>(Vite Dev :5173)"]
    end

    subgraph API["API 层 (FastAPI :8000)"]
        ROUTER["路由聚合<br/>app/api/router.py"]
        TASKS_API["任务 API<br/>tasks.py"]
        PROMPT_API["模板 API<br/>prompt_templates.py"]
        TOS_API["TOS 预览 API<br/>tos.py"]
        HEALTH["健康检查<br/>health.py"]
        DEPS["依赖注入<br/>deps.py"]
    end

    subgraph Service["业务服务层 (app/services/)"]
        TASK_SVC["task_service"]
        SUMMARY["summary<br/>(聚合 + 导出)"]
        UPLOAD["upload_service<br/>(本地上传)"]
        MATCH["match_service"]
        subgraph External["外部能力封装"]
            ARK["ark/<br/>方舟 SDK 封装"]
            TOS["tos/<br/>对象存储封装"]
            EVENTS["events/<br/>事件目录 + 去重 + 关联"]
            VIDEO["video/<br/>FFmpeg 转码"]
        end
    end

    subgraph Worker["Celery Worker (异步)"]
        CELERY["celery_app"]
        PIPELINE["pipeline.py<br/>(任务编排)"]
        PROCESS["process_file.py<br/>(单文件流水线)"]
        RECOVERY["recovery.py<br/>(重启恢复)"]
    end

    subgraph Infra["基础设施"]
        REDIS[("Redis<br/>:6379")]
        DB[("SQLite<br/>WAL 模式")]
    end

    subgraph Cloud["火山引擎云服务"]
        ARK_CLOUD["方舟 Ark API<br/>(视频理解大模型)"]
        TOS_CLOUD["TOS 对象存储<br/>(源文件 + 派生 MP4)"]
    end

    UI -->|HTTP /api/v1| ROUTER
    ROUTER --> TASKS_API & PROMPT_API & TOS_API & HEALTH
    TASKS_API --> DEPS
    TASKS_API --> TASK_SVC
    TASKS_API --> SUMMARY
    PROMPT_API --> DB
    TOS_API --> TOS

    TASKS_API -->|投递任务| CELERY
    CELERY --> PIPELINE
    PIPELINE -->|并发处理| PROCESS
    PROCESS --> VIDEO & ARK & TOS & EVENTS
    PIPELINE --> RECOVERY
    RECOVERY --> DB

    ARK -->|AsyncArk| ARK_CLOUD
    TOS -->|tos SDK| TOS_CLOUD
    VIDEO -->|ffmpeg| TOS_CLOUD

    TASK_SVC --> DB
    SUMMARY --> DB
    UPLOAD --> TOS & DB
    MATCH --> DB & TOS

    CELERY -.消息队列.-> REDIS
    DEPS --> DB
```

**架构说明：**

- **前后端分离**：React 前端通过 `/api/v1` 前缀调用 FastAPI 后端，开发环境由 Vite 反向代理
- **同步入口 / 异步执行**：API 仅负责接收请求与查询状态，耗时的视频分析由 Celery Worker 异步执行
- **服务层下沉**：业务逻辑集中在 `app/services/`，API 层和 Task 层均调用同一套 service，避免逻辑重复
- **外部能力封装**：方舟 SDK、TOS SDK、FFmpeg 均在 `services/` 下封装，便于替换与测试（Fake 客户端）
- **状态机驱动**：Task 与 File 均有明确生命周期状态，转换通过 `assert_task_transition` 校验合法性

## 前置条件

| 工具 | 最低版本 | 说明 | macOS 安装方式 |
|------|---------|------|---------------|
| Python | 3.10+ | 后端运行（推荐 3.11） | `brew install python@3.11` |
| Node.js | 18+ | 前端构建运行 | `brew install node` |
| Redis | 7.0+ | Celery 消息代理 | `brew install redis` |
| FFmpeg | 6.0+ | AVI 视频转码 | `brew install ffmpeg` |

> 检查环境：`python3 --version && node --version && redis-server --version && ffmpeg -version`

## 环境配置与依赖安装

> 以下步骤只需在首次克隆项目或依赖变更后执行一次，完成后即可使用「快速开始」中的任意方式启动。

### 1. 克隆项目

```bash
git clone <your-repo-url> Football-Video-Analysis
cd Football-Video-Analysis
```

### 2. 配置环境变量

复制 `.env.example` 为 `.env`，填入火山引擎凭据，并**修改以下两项为本地配置**（默认值为容器环境，不适用于本地）：

```bash
cp .env.example .env
```

编辑 `.env`：

- 填入 `ARK_API_KEY`、`TOS_ACCESS_KEY`、`TOS_SECRET_KEY`、`TOS_BUCKET`
- 修改数据库连接：`DATABASE_URL=sqlite:///./app.db`
- 修改 Redis 地址：`REDIS_URL=redis://localhost:6379/0`

> 完整参数说明参见 [配置说明](#配置说明) 章节，每个参数与 `backend/app/core/config.py` 中的 `Settings` 字段 1:1 对应。

### 3. 安装后端依赖

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd ..
```

### 4. 安装前端依赖

```bash
cd frontend
npm ci
cd ..
```

### 5. 验证安装

完成上述步骤后，所有前置依赖已就绪。数据库会在首次启动服务时自动初始化，无需手动执行。

## 快速开始

### 方式一：一键启停脚本（本地开发推荐）

> 前提：已完成「[环境配置与依赖安装](#环境配置与依赖安装)」章节的全部步骤（克隆项目、配置 `.env`、安装后端/前端依赖）。脚本会在启动前检查这些前置条件，缺失时会报错并给出修复提示。

无需手动开多个终端，使用项目根目录下的 `manage.sh` 脚本统一管理本地服务：

```bash
# 赋予执行权限（首次使用）
chmod +x manage.sh

# 一键启动所有服务（Redis → 后端 → Worker → 前端）
./manage.sh start

# 查看服务状态和活跃任务数
./manage.sh status

# 查看所有服务日志
./manage.sh logs

# 查看指定服务日志（backend | worker | frontend | redis）
./manage.sh logs-backend
./manage.sh logs-worker

# 一键停止（自动取消运行中的任务，等待优雅退出后再关闭进程）
./manage.sh stop

# 重启
./manage.sh restart
```

**脚本特性：**

- **智能停止**：执行 `stop` 时会先通过 API 查询所有非终态任务，逐个调用 cancel 接口，等待最多 120 秒让任务优雅退出后再关闭进程
- **PID 管理**：通过 `.run/pids/` 目录跟踪各进程 PID，避免重复启动
- **日志收集**：所有服务日志统一输出到 `.run/logs/` 目录
- **Redis 托管**：若 Redis 未运行，脚本会以前台 daemon 方式启动并记录 PID；若 Redis 通过 `brew services` 等外部方式运行，脚本不会关闭它
- **健康检查**：启动后端后会轮询 `/health/live` 等待服务就绪后再启动后续服务
- **数据库初始化**：首次启动时自动初始化 SQLite 数据库

---

### 方式二：手动启动（适合调试）

> 前提：已完成「[环境配置与依赖安装](#环境配置与依赖安装)」章节的全部步骤。

需要按顺序启动 **4 个进程**：Redis → 后端 API → Celery Worker → 前端。

#### 步骤 1：启动 Redis

```bash
# 方式 A：使用 Homebrew 服务（后台常驻，推荐）
brew services start redis

# 方式 B：前台运行（可看到日志）
redis-server

# 验证 Redis 已启动
redis-cli ping
# 应返回 PONG
```

#### 步骤 2：启动后端 API

```bash
cd backend
source .venv/bin/activate

# 初始化数据库（开发模式，首次启动需要）
python -c "from app.db.session import init_db; init_db()"

# 启动 API 服务（.env 已配置本地 DATABASE_URL / REDIS_URL）
uvicorn app.main:app --reload --port 8000
```

启动成功后访问 http://localhost:8000/docs 验证 API 正常。

#### 步骤 3：启动 Celery Worker（新开一个终端）

```bash
cd backend
source .venv/bin/activate

celery -A app.tasks.celery_app worker --loglevel=info
```

#### 步骤 4：启动前端（再开一个终端）

```bash
cd frontend

# 启动开发服务器（端口 5173，自动代理 /api 到 localhost:8000）
npm run dev
```

启动成功后访问 http://localhost:5173 使用前端界面。

#### 本地开发进程一览

| # | 进程 | 端口 | 启动命令 | 终端 |
|---|------|------|---------|------|
| 1 | Redis | 6379 | `brew services start redis` 或 `redis-server` | 后台/终端 1 |
| 2 | 后端 API | 8000 | `uvicorn app.main:app --reload --port 8000` | 终端 2 |
| 3 | Celery Worker | — | `celery -A app.tasks.celery_app worker --loglevel=info` | 终端 3 |
| 4 | 前端 Vite | 5173 | `npm run dev` | 终端 4 |

---

### 方式三：Docker Compose（可选）

Docker Compose 用于容器化演示或部署，不是本地开发的必需路径。若只是日常开发，推荐优先使用「方式一：一键启停脚本」。

使用 Docker 方式时，需要先安装 Docker Desktop，并复制 `.env.example` 为 `.env` 后填入火山引擎与 TOS 凭据。`docker-compose.yml` 会自动编排 Redis、后端 API、Celery Worker 和前端 Nginx 服务，并为容器内服务覆盖数据库与 Redis 地址。

```bash
# 首次启动或 Dockerfile 变更后重新构建
docker compose up --build

# 后台启动
docker compose up -d --build

# 查看日志
docker compose logs -f

# 停止服务（保留数据库、Redis 等 volume 数据）
docker compose down

# 如需清空容器 volume 数据
docker compose down -v
```

启动成功后：

- 前端页面：http://localhost:3000
- 后端 OpenAPI：http://localhost:8000/docs

## 停止服务

> ⚠️ 任务运行中请勿直接关闭。先调用 `POST /api/v1/tasks/{id}/cancel` 等待状态变为 `CANCELLED`，再停止服务。否则下次启动时 Worker 会通过 `recovery.py` 恢复非终态任务，可能造成重复处理。

### 一键脚本停止

```bash
./manage.sh stop
```

脚本会自动：
1. 查询所有运行中的任务并逐个取消
2. 等待最多 120 秒让任务优雅退出
3. 按顺序停止前端 → Worker → 后端 → Redis

### 手动停止

按照**与启动相反的顺序**停止各进程：

1. **前端 Vite**（终端 4）：按 `Ctrl+C`
2. **Celery Worker**（终端 3）：按 `Ctrl+C`（Worker 会先完成正在处理的任务再退出）
3. **后端 API**（终端 2）：按 `Ctrl+C`
4. **Redis**：
   - 如果通过 `brew services start redis` 启动：`brew services stop redis`
   - 如果前台运行（终端 1）：按 `Ctrl+C`
   - 或者：`redis-cli shutdown`

#### 终端被意外关闭时

```bash
# 查找并终止残留进程
lsof -i :8000            # 后端 API 进程 PID
lsof -i :5173            # 前端 Vite 进程 PID
ps aux | grep celery     # Celery Worker 进程
kill <PID>               # 替换为实际 PID

# 检查 Redis 是否仍在运行
redis-cli ping
# 如果返回 PONG 且不再需要，执行 redis-cli shutdown
```

## 项目结构

```
Football Video Analysis/
├── backend/
│   ├── app/
│   │   ├── api/            # REST API 路由
│   │   │   ├── deps.py     # 依赖注入（DB session、幂等键、异常处理）
│   │   │   ├── health.py   # /health/live、/health/ready
│   │   │   ├── tos.py      # POST /tos/preview — 目录预览
│   │   │   ├── tasks.py    # 任务 CRUD、取消、重试、导出
│   │   │   ├── prompt_templates.py  # 提示词模板 CRUD
│   │   │   └── router.py   # 统一路由聚合
│   │   ├── core/           # 配置、日志、错误定义
│   │   ├── data/           # 事件规则 JSON、默认提示词
│   │   ├── db/             # 数据库引擎、会话管理
│   │   ├── models/         # SQLAlchemy ORM 模型（8 张表）
│   │   ├── schemas/        # Pydantic 请求/响应模型
│   │   ├── services/       # 业务逻辑层
│   │   │   ├── ark/        # 方舟 SDK 封装（文件注册、流式分析）
│   │   │   ├── tos/        # TOS SDK 封装（URI 解析、对象操作）
│   │   │   ├── events/     # 事件目录、规则校验、去重
│   │   │   └── video/      # 文件名解析、FFmpeg 转码
│   │   ├── tasks/          # Celery 任务管线
│   │   │   ├── celery_app.py  # Celery 配置与入口
│   │   │   ├── pipeline.py    # 任务编排（发现→排队→处理→汇总）
│   │   │   ├── process_file.py  # 单文件处理（转码→注册→分析→校验）
│   │   │   └── recovery.py    # Worker 重启恢复
│   │   └── main.py         # FastAPI 应用入口
│   ├── alembic/            # 数据库迁移
│   ├── tests/              # 后端自动化测试
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/            # API 客户端与类型定义
│   │   ├── pages/          # 页面组件
│   │   ├── App.tsx         # 应用路由
│   │   ├── main.tsx        # React 入口
│   │   ├── utils.ts        # 格式化工具函数
│   │   └── styles.css      # 全局样式
│   └── package.json
├── manage.sh               # 本地一键启停脚本
├── .env.example            # 环境变量模板
└── 足球视频理解Demo详细开发文档.md  # 详细开发文档
```

## API 概览

### TOS 目录预览
```
POST /api/v1/tos/preview
Body: { "tos_uri": "tos://bucket/prefix/" }
→ 扫描目录，返回文件清单与校验结果
```

### 比赛与上传
```
POST   /api/v1/matches/upload                # 上传视频（202 Accepted）
GET    /api/v1/matches/uploads/{upload_id}   # 查询上传进度
GET    /api/v1/matches                       # 比赛列表
GET    /api/v1/matches/{match_id}            # 比赛详情
DELETE /api/v1/matches/{match_id}            # 删除比赛
POST   /api/v1/matches/{match_id}/analyze    # 发起分析（202 Accepted）
```

上传默认限制为单文件 20GB、单次请求总计 50GB、最多 20 个文件。Docker 前端
Nginx 的请求体上限同步设置为 50GB；修改限制时需同时核对 `.env` 与
`frontend/nginx.conf`。活动分析任务结束前，删除比赛会返回 `409`。

### 任务管理
```
POST   /api/v1/tasks              # 创建任务（202 Accepted）
GET    /api/v1/tasks              # 任务列表（分页、过滤）
GET    /api/v1/tasks/{id}         # 任务详情
GET    /api/v1/tasks/{id}/results # 事件汇总结果
POST   /api/v1/tasks/{id}/cancel  # 取消任务
POST   /api/v1/tasks/{id}/retry   # 重试失败文件
GET    /api/v1/tasks/{id}/export  # 导出 JSON
GET    /api/v1/tasks/{id}/raw-output # 原始模型输出
DELETE /api/v1/tasks/{id}         # 删除任务
```

### 提示词模板
```
GET    /api/v1/prompt-templates            # 列表
POST   /api/v1/prompt-templates            # 创建
GET    /api/v1/prompt-templates/{id}       # 详情
PUT    /api/v1/prompt-templates/{id}       # 更新（乐观锁）
DELETE /api/v1/prompt-templates/{id}        # 删除
POST   /api/v1/prompt-templates/{id}/set-default  # 设为默认
```

### 健康检查
```
GET /health/live   # 存活检查（无依赖）
GET /health/ready  # 就绪检查（DB + Redis）
```

### 运行配置
```
GET /api/v1/config/models                  # 可选模型列表
GET /api/v1/config/preprocessing-defaults  # 视频预处理默认值
```

## API 设计规范与示例

### 设计约定

- **统一前缀**：所有业务 API 以 `/api/v1` 开头，健康检查以 `/health` 开头
- **异步任务**：创建类耗时操作返回 `202 Accepted` + 任务 ID，结果通过 `GET` 轮询获取
- **幂等键**：创建任务支持 `Idempotency-Key` 请求头，相同键重复请求返回已创建的任务
- **错误格式**：所有错误返回统一 JSON 结构，携带稳定 `code` 字段便于客户端处理

```json
{
  "code": "TASK_NOT_FOUND",
  "message": "task not found",
  "details": { "task_id": "abc-123" }
}
```

### 创建任务

```bash
curl -X POST http://localhost:8000/api/v1/tasks \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: my-unique-key-001" \
  -d '{
    "tos_uri": "tos://my-bucket/matches/20260703/",
    "prompt_template_id": null,
    "preprocessing": { "mode": "token_budget", "max_video_tokens": 200000 },
    "model_id": "doubao-seed-2-1-pro-260628"
  }'
```

响应 `202 Accepted`：

```json
{
  "id": "01HXYZ...task-uuid",
  "tos_uri": "tos://my-bucket/matches/20260703/",
  "match_id": "20260703",
  "status": "PENDING",
  "progress": 0,
  "total_files": 3,
  "completed_files": 0,
  "failed_files": 0,
  "model_id": "doubao-seed-2-1-pro-260628",
  "event_rule_version": "v1",
  "preprocess_mode": "token_budget",
  "created_at": "2026-07-08T10:00:00Z"
}
```

### 查询结果

```bash
curl http://localhost:8000/api/v1/tasks/{task_id}/results
```

响应片段（`summary` 含全 24 类事件，0 次事件也列出）：

```json
{
  "task_id": "01HXYZ...",
  "match_id": "20260703",
  "status": "SUCCEEDED",
  "event_rule_version": "v1",
  "completed_files": 3,
  "total_files": 3,
  "failed_files": 0,
  "summary": [
    {
      "priority": "P0",
      "event_code": "GOAL",
      "name_zh": "进球",
      "count": 2,
      "occurrences": [
        {
          "video_sequence": 1,
          "video_filename": "20260703_part_001.mp4",
          "event_id": "evt-uuid-1",
          "start_time_ms": 630000,
          "key_moment_ms": 632500,
          "end_time_ms": 635000,
          "start_time": "10:30",
          "key_moment": "10:32",
          "end_time": "10:35",
          "confidence": 0.95,
          "description": "9号球员禁区外远射破门",
          "attributes": { "scorer": "9", "team": "home" },
          "relations": [
            { "relation_type": "ASSISTS", "target_event_id": "evt-uuid-2" }
          ]
        }
      ]
    }
  ],
  "errors": []
}
```

### 错误码列表

完整错误码定义见 `backend/app/core/errors.py`，常见错误码：

| code | HTTP | 含义 | 可重试 |
|------|------|------|--------|
| `TASK_NOT_FOUND` | 404 | 任务不存在 | — |
| `INVALID_TOS_URI` | 400 | TOS URI 格式错误 | 否 |
| `ARK_RATE_LIMITED` | 429 | 方舟 API 限流 | 是 |
| `ARK_FILE_PROCESSING_FAILED` | 502 | 方舟文件处理失败 | 是 |
| `MODEL_OUTPUT_INVALID` | 502 | 模型输出无法解析或校验失败 | 否 |
| `TRANSCODE_FAILED` | 500 | FFmpeg 转码失败 | 是 |
| `INTERNAL_ERROR` | 500 | 未预期错误 | — |

## 核心设计

### 任务生命周期

```
PENDING → PROCESSING → AGGREGATING → SUCCEEDED
                ↓            ↓
         PARTIAL_FAILED  PARTIAL_FAILED
                ↓            ↓
              FAILED       FAILED
         CANCELLING → CANCELLED
```

- 新任务从 `PENDING` 直接到 `PROCESSING`（`DISCOVERING`/`QUEUED` 为历史遗留中间态，仅用于恢复旧数据行）
- 所有状态转换经 `assert_task_transition` 校验合法性，非法转换抛出 `IllegalStateTransition`
- 终态集合：`SUCCEEDED` / `PARTIAL_FAILED` / `FAILED` / `CANCELLED`

### 单文件生命周期

```
PENDING → TRANSCODING → REGISTERING → PREPROCESSING → ANALYZING → VALIDATING → SUCCEEDED
                                                                    ↓
                                                              RETRY_WAIT → (回到对应阶段)
            任意非终态 → FAILED / CANCELLED
```

各阶段权重（用于进度计算，见 `models/enums.py::FILE_STAGE_WEIGHTS`）：

| 阶段 | 权重 | 说明 |
|------|------|------|
| TRANSCODING / REGISTERING | 0.20 | 转码与注册（MP4 跳过转码） |
| PREPROCESSING | 0.25 | 模型预处理（抽帧 / token 预算） |
| ANALYZING | 0.40 | 模型推理（耗时占比最高） |
| VALIDATING | 0.10 | 输出校验与入库 |

### 单文件处理流水线

```
MP4:  注册 (TOS URI → Ark Files API) → 预处理 → 分析 (Ark Responses API, 流式) → 校验 → 入库
AVI:  下载 (TOS) → 转码 (AVI→MP4) → 上传派生 MP4 (TOS) → 注册 (TOS URI → Ark Files API) → 预处理 → 分析 → 校验 → 入库
```

- MP4 源直接以 `tos://` URI 注册到 Ark Files API，无需本地下载或二次上传
- AVI 源先转码为 MP4 并上传到 TOS 派生桶，再以派生 TOS URI 注册
- Ark 调用基于 `volcenginesdkarkruntime.AsyncArk`：`files.create(url=...)` + `files.wait_for_processing` + `responses.create(stream=True)`，流式累积 `ResponseTextDeltaEvent`，以 `ResponseCompletedEvent` 记录 usage
- 每个文件最多重试 3 次，退避 5s/20s/60s + 随机抖动
- 支持一次结构修复重试（模型输出 JSON 格式错误时）
- 协作式取消：文件阶段间隙检查 `cancel_requested`

### 事件去重

同一视频、同一 `event_code` 的事件按以下规则去重（`services/events/rules.py::deduplicate_events`）：

- **区间事件**（射门、传球等）：IoU ≥ 0.6 视为重复，保留置信度高的记录
- **瞬时事件**（角球、开球等）：`key_moment_ms` 时间窗 2000ms 内视为重复
- 合并时保留更详细的描述，记录合并元数据

**算法复杂度分析：**

- 先按 `event_code` 分组，组内按 `(start_time_ms, -confidence)` 排序：O(n log n)
- 组内遍历每个事件与已存活事件比较（贪心合并）：最坏 O(n²)，实际因事件密度低接近 O(n)
- 最终按事件目录顺序重排：O(n log n)
- 总体：O(n log n) 平均，O(n²) 最坏（单 `event_code` 内事件数极高时）

**IoU 计算（区间重叠度）：**

```python
inter = max(0, min(a_end, b_end) - max(a_start, b_start))
union = max(a_end, b_end) - min(a_start, b_start)
iou = inter / union   # ∈ [0, 1]
```

### 跨类型关联

| 关联类型 | 源事件 → 目标事件 |
|----------|-------------------|
| ASSISTS | PASS/ASSIST → GOAL |
| OWN_GOAL_FOR | OWN_GOAL → GOAL |
| FOUL_CARD | FOUL → YELLOW_CARD/RED_CARD |
| TACKLE_FOUL | TACKLE → FOUL |
| SECOND_YELLOW_RED | YELLOW_CARD → RED_CARD |
| SHOT_SAVE | SHOT → SAVE |

关联关系存储在 `event_relations` 表，导出时作为事件的 `relations` 字段返回。

### 核心数据结构

项目使用 8 张 SQLAlchemy ORM 表（定义见 `backend/app/models/`）：

| 表 / 模型 | 职责 | 关键字段 |
|-----------|------|---------|
| `analysis_tasks` (`AnalysisTask`) | 一次分析任务 | `id`, `match_id`, `tos_uri`, `status`, `progress`, `prompt_*_snapshot`, `cancel_requested` |
| `task_videos` (`TaskVideo`) | 任务内的视频分段 | `task_id`, `sequence`, `filename`, `source_uri`, `status`, `attempt_count`, `error_*` |
| `detected_events` (`DetectedEvent`) | 识别到的事件 | `task_id`, `video_id`, `event_code`, `start/key_moment/end_time_ms`, `confidence`, `attributes` |
| `event_relations` (`EventRelation`) | 事件间关联 | `source_event_id`, `target_event_id`, `relation_type` |
| `analysis_attempts` (`AnalysisAttempt`) | 单次推理尝试（可观测性） | `video_id`, `attempt_no`, `stage`, `status`, `usage_*`, `error_*` |
| `prompt_templates` (`PromptTemplate`) | 提示词模板 | `name`, `content`, `is_default`, `version` |
| `matches` (`Match`) / `match_videos` (`MatchVideo`) | 本地上传的比赛归档 | `match_id`, `bucket`, `object_key` |

**设计要点：**

- **提示词快照**：任务创建时拷贝模板内容到 `prompt_*_snapshot`，后续模板修改不影响历史任务的可复现性
- **软引用而非外键**：`event_relations.source_event_id` 指向 `detected_events.id`，但不设外键约束，便于跨任务查询与批量导出
- **时间字段统一用毫秒整数**：`*_time_ms` 为 `int`，避免浮点精度与时区问题；展示时由 `services/events/time.py::format_ms` 格式化为 `MM:SS` 字符串
- **TimestampMixin**：所有表共享 `created_at` / `updated_at`，由数据库 `CURRENT_TIMESTAMP` 默认生成

### 并发与取消模型

- **文件级并发**：`pipeline.py` 用 `asyncio.Semaphore(worker_concurrency)` 限制同时处理的文件数
- **模型推理并发**：`ark/client.py` 内部另有一个信号量限制 `ARK_MAX_CONCURRENCY`
- **协作式取消**：API 设置 `task.cancel_requested=True`，文件处理在阶段间隙轮询该标志，主动转入 `CANCELLED`，而非强杀任务
- **重启恢复**：Worker 启动时 `recovery.py` 扫描所有非终态任务，将卡住的文件重置为 `PENDING` 重新排队

## 配置说明

所有配置通过环境变量管理，完整参数说明参见 [`.env.example`](.env.example)（每个参数均有注释，与 `backend/app/core/config.py` 中的 `Settings` 字段 1:1 对应）。下表列出关键参数：

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `APP_ENV` | development | 运行环境（development/production/test） |
| `APP_PORT` | 8000 | API 服务监听端口 |
| `DATABASE_URL` | sqlite:////data/app.db | 数据库连接 URL（本地运行需改为 `sqlite:///./app.db`） |
| `REDIS_URL` | redis://redis:6379/0 | Redis 地址（Celery 消息代理，本地运行需改为 `redis://localhost:6379/0`） |
| `WORKER_CONCURRENCY` | 2 | Celery Worker 并发数 |
| `TASK_MAX_RETRIES` | 3 | 单文件最大重试次数 |
| `TASK_STALE_TIMEOUT_SECONDS` | 3600 | 任务卡死判定阈值（秒） |
| `UPLOAD_MAX_FILE_SIZE_BYTES` | 21474836480 | 单个上传文件上限（字节，20GB） |
| `UPLOAD_MAX_TOTAL_SIZE_BYTES` | 53687091200 | 单次上传总大小上限（字节，50GB） |
| `UPLOAD_MAX_FILE_COUNT` | 20 | 单次上传文件数上限 |
| `ARK_BASE_URL` | https://ark.cn-beijing.volces.com/api/v3 | 方舟 API 基地址 |
| `ARK_API_KEY` | — | 方舟 API 密钥（必填） |
| `ARK_MODEL_ID` | doubao-seed-2-1-pro-260628 | 视频理解模型 ID |
| `ARK_MODEL_OPTIONS` | — | 前端可选择的模型列表（JSON 数组；留空时使用 `ARK_MODEL_ID`） |
| `ARK_FILE_STORAGE_PREFIX` | ark-files/ | Ark Files 在 TOS 中的存储 prefix |
| `ARK_VIDEO_PREPROCESS_MODE` | token_budget | 预处理模式（token_budget/fps） |
| `ARK_VIDEO_FPS` | 2 | fps 模式采样帧率 [0.2, 5] |
| `ARK_MAX_VIDEO_TOKENS` | 200000 | token_budget 模式最大视频 token 数 |
| `ARK_MIN_FRAMES` | 16 | token_budget 模式最小抽帧数 |
| `ARK_MAX_CONCURRENCY` | 2 | 模型推理并发上限 |
| `ARK_FILE_TTL_DAYS` | 7 | Ark Files 托管存储有效期（天）[1, 30] |
| `VIDEO_MAX_SIZE_BYTES` | 2147483648 | 单文件大小上限（字节，2GB） |
| `VIDEO_FILENAME_PATTERN` | `^(?P<match_id>.+)_part_(?P<sequence>\d{3,})\.(?P<extension>mp4\|avi)$` | 文件名正则 |
| `TRANSCODE_MAX_CONCURRENCY` | 1 | AVI→MP4 转码并发上限 |
| `TRANSCODE_TMP_DIR` | /tmp/fva_transcode | 转码临时目录 |
| `EVENT_DEDUP_IOU_THRESHOLD` | 0.6 | 区间事件去重 IoU 阈值 |
| `EVENT_DEDUP_POINT_WINDOW_MS` | 2000 | 瞬时事件去重时间窗（毫秒） |
| `TOS_ACCESS_KEY` | — | TOS 访问密钥 AK（必填） |
| `TOS_SECRET_KEY` | — | TOS 秘密密钥 SK（必填） |
| `TOS_REGION` | cn-beijing | TOS 区域 |
| `TOS_ENDPOINT` | tos-cn-beijing.volces.com | TOS 访问域名 |
| `TOS_BUCKET` | — | 上传视频与派生对象使用的存储桶（上传功能必填） |
| `TOS_PREFIX` | football-analysis-derived | 上传与派生对象的根 prefix |
| `VITE_API_BASE_URL` | /api/v1 | 前端调用后端 API 的基础路径（本地由 Vite 代理，容器由 Nginx 代理） |

## 测试

```bash
cd backend

# 运行全部测试（无需真实密钥，使用 Fake TOS/Ark 客户端）
.venv/bin/python -m pytest tests/ -v

# 运行特定模块测试
.venv/bin/python -m pytest tests/test_rules.py -v
.venv/bin/python -m pytest tests/test_api.py -v
```

测试覆盖：
- TOS URI 解析与拒绝
- 文件名解析与序列校验
- 事件目录加载与属性校验
- 事件去重（IoU、时间窗）
- 跨类型关联校验
- 模型输出解析与修复
- API 集成测试（创建任务、列表、取消、结果、导出、模板 CRUD）

## 视频文件命名规范

文件名必须匹配正则 `^(?P<match_id>.+)_part_(?P<sequence>\d{3,})\.(?P<extension>mp4|avi)$`

示例：
```
match_20260703_part_001.mp4
match_20260703_part_002.mp4
match_20260703_part_003.avi
```

- `match_id` 必须在同目录内一致
- 序号从 `001` 开始连续递增（允许间隙但会警告）
- 支持 `.mp4` 和 `.avi`（AVI 会自动转码为 MP4）

## JSON 导出格式

参见 [详细开发文档 §13](足球视频理解Demo详细开发文档.md)。导出包含：
- 任务元信息（模型、规则版本、提示词快照、时间戳）
- 视频清单（序号、时长、状态）
- 全量事件汇总（24 类事件，含 0 次事件）
- 错误列表

## 安全说明

- AK/SK 和 API Key 仅在后端/Worker 使用，不出现在 API 响应和前端
- 日志自动脱敏敏感字段（AK、SK、API Key、预签名 URL 参数）
- TOS URI 校验防止路径遍历攻击
- 幂等键防止重复创建任务
- TOS 删除失败时记录告警日志而非静默吞掉，避免产生孤儿对象

## 路线图

- [ ] 支持更多视频格式（MOV、MKV）
- [ ] 实时进度推送（WebSocket / SSE）
- [ ] 多用户与权限管理
- [ ] 事件可视化时间轴（前端）
- [ ] 批量任务调度与优先级队列
- [ ] Prometheus 指标导出

## 贡献

欢迎提交 Issue 和 Pull Request！请先阅读 [贡献指南](CONTRIBUTING.md) 了解开发流程与代码规范。

- 报告 Bug：[Bug Report 模板](.github/ISSUE_TEMPLATE/bug_report.md)
- 功能建议：[Feature Request 模板](.github/ISSUE_TEMPLATE/feature_request.md)
- 安全问题：[安全策略](SECURITY.md)
- 行为准则：[Code of Conduct](.github/CODE_OF_CONDUCT.md)

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。提交的贡献将在同一协议下发布。

## 致谢

- [火山引擎方舟 Ark](https://www.volcengine.com/product/ark) — 多模态大模型视频理解能力
- [火山引擎 TOS](https://www.volcengine.com/product/tos) — 对象存储服务
- [FastAPI](https://fastapi.tiangolo.com/) / [Celery](https://docs.celeryq.dev/) / [React](https://react.dev/) — 开源框架
