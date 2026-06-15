from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase

from core.config import settings


# 创建异步引擎（连接池参数从配置读取，方便生产环境调整）
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DB_ECHO,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_pre_ping=True,  # 连接健康检查
)

# 会话工厂
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    """ORM 基类，所有模型继承自此类"""
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    获取数据库会话（异步生成器）

    用法：
        async for db in get_db():
            db.add(obj)
            await db.commit()
    """
    async with async_session() as session:
        try:
            yield session
        finally:
            await session.close()


# ========== 数据库初始化 ==========
# 开发环境：直接 create_all（方便调试）
# 生产环境：用 alembic upgrade head（下面会覆盖此函数）


async def init_db():
    """开发环境：直接建表（基于 ORM 模型）"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def migrate_db():
    """
    生产环境：运行 Alembic 迁移

    用法：
        from core.database import migrate_db
        await migrate_db()

    这会在应用启动时自动运行所有未执行的迁移脚本。
    等价于命令行: alembic upgrade head
    """
    from alembic.config import Config
    from alembic import command

    alembic_cfg = Config("alembic.ini")
    # 设置数据库 URL（避免 env.py 循环依赖 config 模块）
    alembic_cfg.set_main_option("sqlalchemy.url", settings.DATABASE_URL)

    # 运行迁移（同步调用，内部用 asyncio）
    command.upgrade(alembic_cfg, "head")
