import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserOut(ORM):
    id: uuid.UUID
    email: str
    name: str
    role: str
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None = None


class LoginIn(BaseModel):
    email: str
    password: str


class LoginOut(BaseModel):
    token: str
    user: UserOut


class MeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    old_password: str | None = None
    new_password: str | None = Field(default=None, min_length=8, max_length=128)


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(default="member", pattern="^(admin|member)$")


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    role: str | None = Field(default=None, pattern="^(admin|member)$")
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


class PageOut(ORM):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    title: str
    icon: str | None
    position: float
    created_by: uuid.UUID | None
    updated_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None


class PageCreate(BaseModel):
    parent_id: uuid.UUID | None = None
    title: str = Field(default="", max_length=500)
    icon: str | None = Field(default=None, max_length=32)


class PageUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    icon: str | None = Field(default=None, max_length=32)


class PageMove(BaseModel):
    parent_id: uuid.UUID | None = None
    # 放到这个兄弟页面之前；为空时放到末尾
    before_id: uuid.UUID | None = None


class PageDetail(PageOut):
    breadcrumbs: list[PageOut] = []
    is_favorite: bool = False


class SearchHit(BaseModel):
    id: uuid.UUID
    title: str
    icon: str | None
    snippet: str
    updated_at: datetime


class FileOut(ORM):
    id: uuid.UUID
    name: str
    mime: str
    size: int
    page_id: uuid.UUID | None
    created_at: datetime
    url: str = ""


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(system|user|assistant)$")
    content: str


class ChatIn(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)
    page_id: uuid.UUID | None = None  # 带上页面时，正文会作为上下文注入
    stream: bool = False


class AIStatus(BaseModel):
    enabled: bool
    model: str | None = None
