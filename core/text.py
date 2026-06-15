import enum
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import String, Text, Integer, Float, DateTime, Enum, Index, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base


class MessageRole(str, enum.Enum):
    USER: "user"
    ASSISTANT: "assistant"
    SYSTEM: "system"


class Item(Base):
    item_id : Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[ str] = mapped_column(String(500), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    price: Mapped[float] = mapped_column(Float, default=0.0)
    raw_data: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.timezone.utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.timezone.utc, onupdate=datetime.timezone.utc)

    messages: Mapped[list["Message"]] = relationship(back_populates="item", cascade="all, delete-orphan")

class Message(Base):
    id : Mapped[ int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chat_id: Mapped[str] = mapped_column(String(128), index=True)
    user_id: Mapped[str] = mapped_column(String(64))
    item_id: Mapped[str] = mapped_column(String(64), ForeignKey("items.item_id"))
    role: Mapped[MessageRole] = mapped_column(Enum(MessageRole, native_enum=False))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.timezone.utc)

    item : Mapped["Item"] = relationship(back_populates="messages")


