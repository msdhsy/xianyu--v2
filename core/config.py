import os
from typing import Optional
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from dotenv import load_dotenv

load_dotenv()


class Settings(BaseSettings):

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- 大模型 ---
    API_KEY: str = Field(default="", description="LLM API Key")
    MODEL_BASE_URL: str = Field(
        default="https://dashscope.aliyuncs.com/compatible-mode/v1",
        description="LLM API 基础 URL"
    )
    MODEL_NAME: str = Field(default="qwen-max", description="LLM 模型名")

    # --- 数据库 ---
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://postgres:password@localhost:5432/xianyu",
        description="PostgreSQL 连接字符串"
    )
    DB_POOL_SIZE: int = Field(default=5, ge=1, description="数据库连接池大小")
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0, description="连接池最大溢出数")
    DB_ECHO: bool = Field(default=False, description="是否打印 SQL 日志")

    # --- 闲鱼 ---
    COOKIES_STR: str = Field(default="", description="闲鱼 Cookies 字符串")
    TOGGLE_KEYWORDS: str = Field(default="。", description="人工接管触发关键词")
    SIMULATE_HUMAN_TYPING: bool = Field(default=False, description="是否模拟人工打字延迟")

    # --- RAG ---
    RAG_ENABLED: bool = Field(default=True, description="是否启用 RAG 知识库")
    RAG_KB_DIR: str = Field(default="./data/knowledge", description="知识库文档目录")

    # --- 运行参数 ---
    HEARTBEAT_INTERVAL: int = Field(default=15, ge=1, description="心跳间隔（秒）")
    HEARTBEAT_TIMEOUT: int = Field(default=5, ge=1, description="心跳超时（秒）")
    TOKEN_REFRESH_INTERVAL: int = Field(default=3600, ge=60, description="Token 刷新间隔（秒）")
    MESSAGE_EXPIRE_TIME: int = Field(default=300000, ge=10000, description="消息过期时间（毫秒）")
    LOG_LEVEL: str = Field(default="DEBUG", description="日志级别")

    @field_validator("API_KEY")
    @classmethod
    def api_key_must_be_set(cls, v: str) -> str:
        """API_KEY 不能是占位符（可为空，方便仅数据库操作）"""
        if v == "your_api_key_here":
            raise ValueError("API_KEY 不能使用占位符 'your_api_key_here'，请在 .env 文件中配置真实值")
        return v

    @field_validator("COOKIES_STR")
    @classmethod
    def cookies_must_be_set(cls, v: str) -> str:
        """COOKIES_STR 不能是占位符（可为空）"""
        if v == "your_cookies_here":
            raise ValueError("COOKIES_STR 不能使用占位符 'your_cookies_here'，请在 .env 文件中配置真实值")
        return v

    @field_validator("LOG_LEVEL")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        valid_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = v.upper()
        if upper not in valid_levels:
            raise ValueError(f"LOG_LEVEL 无效: {v}，可选值: {valid_levels}")
        return upper


settings = Settings()
