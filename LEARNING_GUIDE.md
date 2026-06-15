
### core/config.py — 配置管理

**学习目标**：掌握生产级配置管理方案

**知识点**：
- 环境变量 vs 配置文件的选择
- 配置集中管理（不散落在各处）
- 敏感信息（API Key）的处理方式

**对比你的库存系统**：你的 config.py 用 `os.getenv`，这里也是，但封装成了类，更规范。

**练习**：
1. 改用 `pydantic-settings` 库实现配置验证
2. 添加配置校验（比如 API_KEY 不能为空）
3. 支持 `.env.local` 覆盖（开发环境专用）

---

### core/database.py — 异步数据库引擎

**学习目标**：理解异步数据库连接池

**知识点**：
- `create_async_engine` 参数含义（pool_size, max_overflow, pool_pre_ping）
- `async_sessionmaker` vs `sessionmaker` 的区别
- `DeclarativeBase` 是 SQLAlchemy 2.0 的新基类

**对比你的库存系统**：你的系统用同步 SQLAlchemy，这里是异步版本。核心区别：
```python
# 同步（你的库存系统）
engine = create_engine(DATABASE_URL)
Session = sessionmaker(bind=engine)

# 异步（本项目）
engine = create_async_engine(DATABASE_URL)
async_session = async_sessionmaker(engine, class_=AsyncSession)
```

**练习**：
1. 手写一个 `get_db()` 上下文管理器（不直接用 yield）
2. 实现连接池监控（打印当前活跃连接数）
3. 添加 SQL 日志记录（echo=True 看看底层 SQL）

---

### core/models.py — ORM 模型

**学习目标**：掌握 SQLAlchemy 2.0 Mapped[] 类型注解风格

**知识点**：
- `Mapped[type]` 是 SQLAlchemy 2.0 的类型注解方式
- `mapped_column()` 比 `Column()` 更类型安全
- `Enum(native_enum=False)` 用 VARCHAR 存枚举（跨数据库兼容）
- `relationship()` 定义表关联（一对多、多对多）
- `JSONB` 是 PostgreSQL 特有的 JSON 类型（支持索引）

**对比原版**：
```python
# 原版：无 ORM，手写 SQL
cursor.execute("INSERT INTO messages ...")

# 重构版：ORM 自动处理
msg = Message(chat_id=chat_id, role=MessageRole.USER, content=text)
db.add(msg)
```

**练习**：
1. 给 Message 模型加 `intent` 字段（记录意图类型）
2. 加一个 `Conversation` 模型（会话级别统计）
3. 用 Alembic 生成迁移脚本（替代 create_all）

---

### core/context_manager.py — 上下文管理

**学习目标**：掌握异步 ORM 查询模式

**知识点**：
- `select()` 是 SQLAlchemy 2.0 的查询方式（替代 `session.query()`）
- `scalar_one_or_none()` vs `scalar()` vs `first()` 的区别
- 异步上下文管理器中的事务处理（commit / rollback）
- 消息裁剪策略（保留最新 N 条）

**关键代码**：
```python
# upsert 模式（INSERT ON CONFLICT UPDATE）
if existing:
    existing.count += 1
else:
    db.add(BargainCount(chat_id=chat_id, count=1))
await db.commit()
```

**练习**：
1. 实现批量消息查询（分页）
2. 添加消息搜索功能（全文检索）
3. 实现会话级别的统计（总消息数、平均响应时间）

---

## 模块 2：Agent 层（agents/）

### agents/prompts.py — Prompt 模板

**学习目标**：掌握 LangChain PromptTemplate

**知识点**：
- `ChatPromptTemplate.from_messages()` 构建结构化 Prompt
- `SystemMessagePromptTemplate` + `HumanMessagePromptTemplate`
- 变量用 `{variable}` 占位，运行时注入
- Prompt 是可复用资产，要版本管理

**对比原版**：
```python
# 原版：f-string 手动拼接（容易出错）
messages = [{"role": "system", "content": f"商品信息：{item_desc}\n{prompt}"}]

# 重构版：模板化（结构化、可测试）
chain = PRICE_PROMPT | llm | parser
result = await chain.ainvoke({"item_desc": item_desc, "context": context})
```

**练习**：
1. 加一个 `few-shot` Prompt（带示例的分类 Prompt）
2. 用 `FewShotPromptTemplate` 动态注入示例
3. 实现 Prompt 版本管理（存到数据库，可以回滚）

---

### agents/xianyu_agent.py — LangChain Agent（核心）

**学习目标**：掌握 LangChain Runnable 模式 + 混合路由

**知识点**：
- `RunnableSequence`（`|` 管道符）是 LangChain 的核心抽象
- `ChatOpenAI` 是 LangChain 的 OpenAI 兼容客户端
- `StrOutputParser()` 将 LLM 输出转为字符串
- `ainvoke()` 是异步调用（替代同步的 `invoke()`）
- 动态温度策略（运行时修改 LLM 参数）

**架构图**：
```
IntentRouter（混合路由）
  ├── 关键词匹配（快、准、不花钱）
  ├── 正则匹配（中等）
  └── LLM 分类（慢、贵、但兜底）

XianyuAgent（生成回复）
  ├── PriceAgent（动态温度）
  ├── TechAgent（RAG 增强）
  └── DefaultAgent（通用客服）
```

**练习**：
1. 实现 `StreamingResponse`（流式输出）
2. 加一个 `SummaryAgent`（对话太长时自动摘要）
3. 实现 Agent 调用链追踪（记录每一步耗时）
4. 加 `retry` 逻辑（LLM 调用失败时自动重试）

---

## 模块 3：RAG 层（rag/）

### rag/vector_store.py — 向量存储（pgvector）

**学习目标**：掌握 pgvector + PostgreSQL 原生向量检索

**知识点**：
- pgvector 是 PostgreSQL 的向量扩展，不需要额外数据库
- `Vector(1536)` 类型存储 Embedding 向量
- `<=>` 操作符计算余弦距离（越小越相似）
- `OpenAIEmbeddings` 生成文本向量（阿里百炼兼容 OpenAI 格式）
- DataGrip 可以直接连 PostgreSQL 查看向量数据

**向量检索原理**：
```
用户问题 → Embedding API → 向量 [0.1, 0.3, -0.2, ...] (1536维)
                              ↓
SQL: ORDER BY embedding <=> '[0.1, 0.3, -0.2, ...]'
                              ↓
返回最相似的 N 条文档原文（作为 LLM 参考资料）
```

**DataGrip 查看**：
```sql
-- 查看所有知识文档
SELECT id, item_id, doc_type, content, embedding::text FROM knowledge_docs;

-- 手动测试相似度
SELECT content, 1-(embedding <=> query_vec) AS score
FROM knowledge_docs ORDER BY embedding <=> query_vec LIMIT 5;
```

**练习**：
1. 用 DataGrip 查看 knowledge_docs 表的向量数据
2. 手写 SQL 测试向量相似度搜索
3. 实现混合检索（向量 + 关键词 LIKE）
4. 加 `re-ranking` 步骤（检索后用 LLM 重排序）
5. 实现增量更新（只更新变化的文档）

---

### rag/knowledge_loader.py — 知识加载

**学习目标**：掌握 RAG 数据管线

**知识点**：
- 文档切分策略：按段落、按字数、按语义
- `metadata` 设计：item_id 用于过滤，doc_type 用于分类
- 批量插入比逐条插入效率高
- 生产环境需要增量更新

**练习**：
1. 用 LangChain 的 `RecursiveCharacterTextSplitter` 替代手动切分
2. 支持 PDF / Word 文档加载
3. 实现知识图谱（商品 → 品牌 → 类目）
4. 加一个 Web 界面让卖家上传知识文档

---

## 模块 4：主程序（main.py）

### main.py — 应用编排

**学习目标**：掌握 AI 应用启动流程 + WebSocket 服务

**知识点**：
- 启动顺序：配置 → 数据库 → 向量库 → Agent → WebSocket
- 异步任务管理（`create_task`）
- 自动重连策略
- 人工接管模式（开关控制）

**练习**：
1. 加一个健康检查接口（FastAPI + `/health`）
2. 实现优雅关闭（`signal` 处理 SIGTERM）
3. 加 Prometheus 监控指标（消息数、响应时间）
4. 实现多 Worker 模式（多个 WebSocket 连接）

---

## 对比学习清单

| 技能点 | 你的库存系统 | 本项目 | 你的下一步 |
|--------|------------|--------|-----------|
| 数据库 | SQLAlchemy 同步 | SQLAlchemy 异步 | 把库存系统改成异步 |
| Prompt | 硬编码 | ChatPromptTemplate | 给库存系统加 Prompt 模板 |
| RAG | ❌ 无 | ChromaDB | 给库存系统加商品知识库 |
| Agent | ❌ 无 | LangChain Chain | 给库存系统加 AI 分析功能 |
| 部署 | Docker 基础 | Docker + Compose | 两个项目一起部署 |

---

## 推荐学习顺序

```
第 1 天：读懂架构
  - 读 README.md（了解整体）
  - 读 core/config.py + database.py（基础设施）
  - 画架构图

第 2 天：读懂 Agent
  - 读 agents/prompts.py + xianyu_agent.py
  - 运行代码，看日志输出
  - 改改 Prompt，看效果变化

第 3 天：读懂 RAG
  - 读 rag/vector_store.py + knowledge_loader.py
  - 添加自己的知识文档
  - 对比有 RAG 和没有 RAG 的回复质量

第 4 天：读懂主程序
  - 读 main.py
  - 理解 WebSocket 消息流
  - 改改参数（心跳间隔、消息过期时间）

第 5 天：动手改造
  - 换模型（DeepSeek / Claude）
  - 加一个新的 Agent（比如物流查询）
  - 实现流式输出

第 6-7 天：部署上线
  - docker-compose up
  - 配合服务器部署
```

---

## 下一步

1. ✅ 读代码、改代码、跑起来
2. 📝 把学到的知识点整理到笔记
3. 🔄 把 LangChain + RAG 应用到你的库存系统
4. 🚀 两个项目一起部署到服务器
