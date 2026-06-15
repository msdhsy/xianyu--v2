"""
异步上下文管理器（PostgreSQL 版本）

相比原版 SQLite 的改进：
  1. 全异步（asyncpg），不阻塞事件循环
  2. 强类型 ORM，不用手写 SQL
  3. 连接池管理，支持并发
  4. 外键约束保证数据一致性

学习点：
  - SQLAlchemy select() / insert() 的 ORM 查询风格
  - 异步上下文管理器中的会话传递
  - upsert 模式（INSERT ... ON CONFLICT）
"""
import json
from datetime import datetime
from typing import Optional

from loguru import logger
from sqlalchemy import select, delete, func, text
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import async_session
from core.models import Item, Message, MessageRole, BargainCount


class AsyncContextManager:
    """异步对话上下文管理器"""

    def __init__(self, max_history: int = 100):
        self.max_history = max_history

    # ========== 商品管理 ==========

    async def save_item_info(self, item_id: str, item_data: dict):
        """保存/更新商品信息（upsert 模式）"""
        async with async_session() as db:
            try:
                price = float(item_data.get("soldPrice", 0)) / 100  # 分转元
                description = item_data.get("desc", "")
                title = item_data.get("title", "")

                # 尝试获取已有记录
                result = await db.execute(select(Item).where(Item.item_id == item_id))
                existing = result.scalar_one_or_none()

                if existing:
                    existing.title = title
                    existing.description = description
                    existing.price = price
                    existing.raw_data = item_data
                    existing.updated_at = datetime.utcnow()
                else:
                    item = Item(
                        item_id=item_id,
                        title=title,
                        description=description,
                        price=price,
                        raw_data=item_data,
                    )
                    db.add(item)

                await db.commit()
                logger.debug(f"商品信息已保存: {item_id}")
            except Exception as e:
                await db.rollback()
                logger.error(f"保存商品信息失败: {e}")

    async def get_item_info(self, item_id: str) -> Optional[dict]:
        """获取商品信息"""
        async with async_session() as db:
            result = await db.execute(select(Item).where(Item.item_id == item_id))
            item = result.scalar_one_or_none()
            return item.raw_data if item else None

    # ========== 消息管理 ==========

    async def add_message(self, chat_id: str, user_id: str, item_id: str, role: str, content: str):
        """
        添加消息到历史

        学习点：
          - MessageRole 枚举保证角色值合法
          - 消息超过 max_history 时自动裁剪旧消息
        """
        async with async_session() as db:
            try:
                msg = Message(
                    chat_id=chat_id,
                    user_id=user_id,
                    item_id=item_id,
                    role=MessageRole(role),
                    content=content,
                )
                db.add(msg)
                await db.commit()

                # 裁剪旧消息：保留最新的 max_history 条
                await self._trim_history(db, chat_id)
            except Exception as e:
                await db.rollback()
                logger.error(f"添加消息失败: {e}")

    async def _trim_history(self, db: AsyncSession, chat_id: str):
        """裁剪超出限制的历史消息"""
        # 查询第 max_history 条消息的时间戳
        result = await db.execute(
            select(Message.created_at)
            .where(Message.chat_id == chat_id)
            .order_by(Message.created_at.desc())
            .limit(1)
            .offset(self.max_history - 1)
        )
        cutoff = result.scalar_one_or_none()
        if cutoff:
            await db.execute(
                delete(Message)
                .where(Message.chat_id == chat_id, Message.created_at < cutoff)
            )
            await db.commit()

    async def get_context(self, chat_id: str) -> list[dict]:
        """
        获取对话历史（LLM 输入格式）

        返回格式：[{"role": "user", "content": "..."}, ...]
        """
        async with async_session() as db:
            result = await db.execute(
                select(Message.role, Message.content)
                .where(Message.chat_id == chat_id)
                .order_by(Message.created_at.asc())
                .limit(self.max_history)
            )
            messages = [{"role": row[0].value, "content": row[1]} for row in result.fetchall()]

        # 注入议价次数到 system 消息
        bargain_count = await self.get_bargain_count(chat_id)
        if bargain_count > 0:
            messages.append({"role": "system", "content": f"议价次数: {bargain_count}"})

        return messages

    # ========== 议价计数 ==========

    async def increment_bargain_count(self, chat_id: str):
        """增加议价次数（upsert）"""
        async with async_session() as db:
            try:
                result = await db.execute(
                    select(BargainCount).where(BargainCount.chat_id == chat_id)
                )
                existing = result.scalar_one_or_none()

                if existing:
                    existing.count += 1
                    existing.updated_at = datetime.utcnow()
                else:
                    bc = BargainCount(chat_id=chat_id, count=1)
                    db.add(bc)

                await db.commit()
            except Exception as e:
                await db.rollback()
                logger.error(f"更新议价次数失败: {e}")

    async def get_bargain_count(self, chat_id: str) -> int:
        """获取议价次数"""
        async with async_session() as db:
            result = await db.execute(
                select(BargainCount.count).where(BargainCount.chat_id == chat_id)
            )
            row = result.scalar_one_or_none()
            return row if row else 0
