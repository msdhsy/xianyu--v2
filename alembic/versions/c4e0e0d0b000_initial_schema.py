"""
初始表结构迁移

学习点：
  - upgrade(): 应用迁移（建表）
  - downgrade(): 回滚迁移（删表）——生产环境必须实现
  - 每个 revision 有一个唯一的 ID（revision）和父 revision（down_revision）
  - 迁移链：None → c4e0e0d0b000 → 下一个 revision

生产用法：
  alembic upgrade head          # 升级到最新
  alembic downgrade -1          # 回滚一步
  alembic history               # 查看迁移历史
  alembic current               # 查看当前版本
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

# revision identifiers
revision: str = 'c4e0e0d0b000'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """升级：创建所有表"""

    # 1. 创建 items 表（商品信息）
    op.create_table(
        'items',
        sa.Column('item_id', sa.String(64), primary_key=True),
        sa.Column('title', sa.String(500), default=''),
        sa.Column('description', sa.Text(), default=''),
        sa.Column('price', sa.Float(), default=0.0),
        sa.Column('raw_data', sa.dialects.postgresql.JSONB(), default=dict),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now()),
    )

    # 2. 创建 messages 表（消息历史）
    op.create_table(
        'messages',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('chat_id', sa.String(128), index=True),
        sa.Column('user_id', sa.String(64)),
        sa.Column('item_id', sa.String(64), sa.ForeignKey('items.item_id')),
        sa.Column('role', sa.String(10)),
        sa.Column('content', sa.Text()),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )

    # 复合索引：按 chat_id + 时间排序查询
    op.create_index('idx_chat_time', 'messages', ['chat_id', 'created_at'])

    # 3. 创建 bargain_counts 表（议价计数）
    op.create_table(
        'bargain_counts',
        sa.Column('chat_id', sa.String(128), primary_key=True),
        sa.Column('count', sa.Integer(), default=0),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now()),
    )

    # 4. 创建 knowledge_docs 表（RAG 向量知识库）
    # 注意：需要先手动执行 CREATE EXTENSION vector;
    op.create_table(
        'knowledge_docs',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('item_id', sa.String(64), index=True),
        sa.Column('doc_type', sa.String(32)),
        sa.Column('content', sa.Text()),
        sa.Column('embedding', Vector(1536)),  # pgvector 向量列
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index('idx_knowledge_item', 'knowledge_docs', ['item_id'])

    # 可选：为向量列建 HNSW 索引（数据量大时性能更好）
    # 如果 pgvector 已启用，可以用原生 SQL：
    # op.execute(
    #     "CREATE INDEX idx_embedding_hnsw ON knowledge_docs "
    #     "USING hnsw (embedding vector_cosine_ops)"
    # )


def downgrade() -> None:
    """回滚：删除所有表（顺序与 upgrade 相反，先删外键依赖的表）"""
    op.execute("DROP INDEX IF EXISTS idx_knowledge_item")
    op.drop_table('knowledge_docs')
    op.drop_table('bargain_counts')
    op.execute("DROP INDEX IF EXISTS idx_chat_time")
    op.drop_table('messages')
    op.drop_table('items')
