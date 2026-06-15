# Xianyu AutoAgent V2（重构版）

> 闲鱼 AI 客服机器人 — 学习 AI 应用开发的实战项目
> 统一使用 PostgreSQL（pgvector 向量存储，DataGrip 直接查看）

## 🆚 原版 vs 重构版

| 模块 | 原版 | 重构版 | 学习价值 |
|------|------|--------|----------|
| 数据库 | SQLite（同步） | PostgreSQL + asyncpg | 异步数据库、连接池、ORM |
| Agent | 手写基类 + 继承 | LangChain ChatModel + Chain | LangChain 生态、Runnable 模式 |
| Prompt | f-string 拼接 | ChatPromptTemplate | 结构化 Prompt、变量注入 |
| RAG | ❌ 无 | **pgvector** + 知识库 | 向量检索、知识增强、SQL 查向量 |
| 意图路由 | 手写规则 + LLM | 混合策略（关键词+正则+LLM） | 生产级路由设计 |
| 上下文管理 | 手写 SQL | SQLAlchemy ORM | 异步 ORM、关系映射 |
| 数据查看 | SQLite 文件 | **DataGrip 连 PostgreSQL** | 生产级数据库管理 |

## 📁 项目结构

```
xianyu-v2/
├── core/                    # 核心基础设施
│   ├── config.py            # 配置管理（环境变量）
│   ├── database.py          # 异步数据库引擎（PostgreSQL）
│   ├── models.py            # SQLAlchemy ORM 模型（含 pgvector 向量列）
│   └── context_manager.py   # 对话上下文管理
│
├── agents/                  # AI Agent 层
│   ├── prompts.py           # LangChain Prompt 模板
│   └── xianyu_agent.py      # LangChain Agent（核心）
│
├── rag/                     # RAG 检索增强（pgvector）
│   ├── vector_store.py      # pgvector 向量存储（PostgreSQL 原生）
│   └── knowledge_loader.py  # 知识库加载器
│
├── data/
│   └── knowledge/           # 知识库文档（txt/json）
│       ├── item_example/    # 商品专属知识
│       └── general/         # 通用规则
│
├── utils/                   # 工具函数
│   └── xianyu_utils.py      # 签名、解密等
│
├── XianyuApis.py            # 闲鱼 HTTP API 封装
├── main.py                  # 主程序入口
├── requirements.txt         # 依赖列表
├── .env.example             # 配置模板
├── Dockerfile               # Docker 镜像
├── docker-compose.yml       # Docker 编排
└── LEARNING_GUIDE.md        # 学习指南（7天计划）
```

## 🚀 快速开始

### 1. PostgreSQL + pgvector 安装

```bash
# macOS
brew install pgvector
brew services start postgresql@16

# Ubuntu/Debian
sudo apt install postgresql-16-pgvector
```

```sql
-- 在 PostgreSQL 中创建数据库和扩展
CREATE DATABASE xianyu;
\c xianyu
CREATE EXTENSION IF NOT EXISTS vector;
```

### 2. 环境准备

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# 编辑 .env，填入 API_KEY、COOKIES_STR、DATABASE_URL
```

### 3. 知识库（可选）

```bash
# data/knowledge/ 下按商品 ID 创建目录
# 每个目录下放 faq.txt / specs.json / policy.txt
# 启动时自动加载到 PostgreSQL（knowledge_docs 表）
```

### 4. 运行

```bash
python main.py
```

## 📊 DataGrip 查看数据

DataGrip 连接 PostgreSQL 后，所有数据一目了然：

```sql
-- 查看所有知识文档（含向量）
SELECT id, item_id, doc_type, content, embedding::text
FROM knowledge_docs LIMIT 10;

-- 按商品统计知识文档数
SELECT item_id, doc_type, COUNT(*) 
FROM knowledge_docs GROUP BY item_id, doc_type;

-- 查看对话历史
SELECT m.chat_id, m.role, m.content, m.created_at, i.title
FROM messages m
JOIN items i ON m.item_id = i.item_id
ORDER BY m.created_at DESC LIMIT 20;

-- 查看议价次数
SELECT bc.chat_id, bc.count, i.title
FROM bargain_counts bc
JOIN items i ON i.item_id = (
    SELECT item_id FROM messages WHERE chat_id = bc.chat_id LIMIT 1
);

-- 手动测试向量相似度搜索
SELECT content, 1 - (embedding <=> '[0.1, 0.2, ...]') AS similarity
FROM knowledge_docs
WHERE item_id = 'your_item_id'
ORDER BY embedding <=> '[0.1, 0.2, ...]'
LIMIT 5;
```

## 🧠 核心知识点

### pgvector 向量搜索原理

```
用户问题："这个音箱防水吗？"
        ↓
OpenAI Embedding → [0.123, -0.456, 0.789, ...]  (1536维)
        ↓
SQL: SELECT content FROM knowledge_docs
     WHERE item_id = 'speaker_001'
     ORDER BY embedding <=> '[0.123, -0.456, 0.789, ...]'  -- 余弦距离
     LIMIT 3
        ↓
返回最相似的 3 条文档：
  - "支持IPX5防水等级，可以在浴室、户外使用"
  - "不建议浸泡在水中，但淋雨没问题"
  - "充电口有防水盖，使用前请确认盖好"
        ↓
注入到 TechAgent Prompt → LLM 生成准确回复
```

### 为什么选 pgvector 而不是 ChromaDB？

| | pgvector | ChromaDB |
|---|---------|---------|
| 组件数量 | 1个（PostgreSQL） | 2个（PG + ChromaDB） |
| 数据查看 | DataGrip 直接连 | 需要专用工具 |
| 事务一致性 | 同一数据库，强一致 | 跨库，最终一致 |
| 运维成本 | 低（只维护 PG） | 中（两个系统） |
| 性能（百万级） | 好（HNSW索引） | 好 |
| 学习价值 | 高（SQL + 向量） | 中（专用API） |

## ⚠️ 免责声明

本项目仅供学习 AI 应用开发使用，请遵守闲鱼平台规则。
