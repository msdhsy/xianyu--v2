"""
数据库模型（pgvector 版本）

相比原版 SQLite 的改进：
  1. 强类型约束（PostgreSQL 的 ENUM、JSONB）
  2. 外键关联（message → item）
  3. 时间戳默认值
  4. 索引优化
  5. pgvector 向量列（embedding）

学习点：
  - SQLAlchemy 2.0 的 Mapped[] 类型注解风格
  - Enum 类型的正确使用
  - JSONB 字段存储半结构化数据
  - pgvector 的 Vector 类型用于存储向量

pgvector 安装（PostgreSQL 端）：
  brew install pgvector          # macOS
  sudo apt install postgresql-16-pgvector  # Ubuntu/Debian
  CREATE EXTENSION vector;       # 在数据库中执行一次
"""
import enum
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import String, Text, Integer, Float, DateTime, Enum, Index, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base


# Embedding 维度：OpenAI text-embedding-ada-002 输出 1536 维
EMBEDDING_DIM = 1536


class MessageRole(str, enum.Enum):
    """消息角色枚举"""
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class Item(Base):
    """商品信息表"""
    __tablename__ = "items"

    item_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(500), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    price: Mapped[float] = mapped_column(Float, default=0.0)
    raw_data: Mapped[dict] = mapped_column(JSONB, default=dict)  # 完整商品数据
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # 关联关系：一个商品有多条消息
    messages: Mapped[list["Message"]] = relationship(back_populates="item", cascade="all, delete-orphan")


class Message(Base):
    """消息历史表"""
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chat_id: Mapped[str] = mapped_column(String(128), index=True)  # 会话 ID
    user_id: Mapped[str] = mapped_column(String(64))
    item_id: Mapped[str] = mapped_column(String(64), ForeignKey("items.item_id"))
    role: Mapped[MessageRole] = mapped_column(Enum(MessageRole, native_enum=False))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # 关联关系
    item: Mapped["Item"] = relationship(back_populates="messages")

    __table_args__ = (
        Index("idx_chat_time", "chat_id", "created_at"),
    )


class BargainCount(Base):
    """议价次数表"""
    __tablename__ = "bargain_counts"

    chat_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class KnowledgeDoc(Base):
    """
    RAG 知识文档表（pgvector 版本）

    学习点：
      - embedding 列类型是 pgvector.sqlalchemy.Vector
      - 向量直接存在 PostgreSQL 里，不需要额外的 ChromaDB
      - DataGrip 可以直接连 PostgreSQL 查看这张表的所有数据
      - cosine_distance 是文本检索最常用的相似度度量

    DataGrip 查看：
      连上 PostgreSQL → xianyu 数据库 → knowledge_docs 表
      可以看到：id, item_id, content, embedding (向量数组), doc_type
    """
    __tablename__ = "knowledge_docs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[str] = mapped_column(String(64), index=True)
    doc_type: Mapped[str] = mapped_column(String(32))  # faq / spec / policy / general
    content: Mapped[str] = mapped_column(Text)
    embedding = mapped_column(Vector(EMBEDDING_DIM))  # 向量列：pgvector 类型
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        # 向量索引：HNSW 算法，余弦相似度
        # 建表后手动执行（性能更好，表数据量大时再建）：
        # CREATE INDEX ON knowledge_docs
        #   USING hnsw (embedding vector_cosine_ops);
        Index("idx_knowledge_item", "item_id"),
    )
