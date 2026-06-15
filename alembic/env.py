"""
Alembic 迁移环境配置（异步模式）

学习点：
  - Alembic 是 SQLAlchemy 官方的 schema 迁移工具
  - 支持自动生成迁移脚本（--autogenerate）
  - 支持升级（upgrade）和回滚（downgrade）
  - 异步数据库需要用 run_async 模式
"""
import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

# Alembic Config 对象
config = context.config

# 设置日志格式
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 设置数据库 URL：从项目配置读取（优先环境变量，fallback alembic.ini）
from core.config import settings
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)

# 导入所有 ORM 模型，让 autogenerate 能检测到表结构变化
from core.database import Base
import core.models  # noqa: F401 - 注册所有模型到 Base.metadata

# 目标元数据
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """
    离线模式：生成 SQL 脚本而不连接数据库

    用法: alembic upgrade head --sql > migration.sql
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection):
    """执行迁移（在异步连接上运行同步迁移）"""
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """在线模式：连接数据库并自动检测/生成迁移"""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """在线模式入口"""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
