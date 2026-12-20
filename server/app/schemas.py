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
    auth_source: str = "local"
    mfa_enabled: bool = Field(default=False, validation_alias="totp_enabled")


class MeOut(UserOut):
    # 需要立即处理的安全要求：组织要求启用双因素但尚未启用；密码已过期
    mfa_setup_required: bool = False
    password_expired: bool = False
    # 修改密码后旧令牌失效，这里返回新令牌
    token: str | None = None


class LoginIn(BaseModel):
    email: str
    password: str
    otp: str | None = Field(default=None, max_length=32)  # 动态验证码或恢复码


class LoginOut(BaseModel):
    token: str | None = None
    user: UserOut | None = None
    mfa_required: bool = False


class MeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    old_password: str | None = None
    new_password: str | None = Field(default=None, min_length=1, max_length=128)


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=128)
    role: str = Field(default="member", pattern="^(admin|member)$")


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    role: str | None = Field(default=None, pattern="^(admin|member)$")
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=1, max_length=128)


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
    kind: str = "doc"
    is_template: bool = False
    share_mode: str = "inherit"
    my_level: str = "edit"
    is_private: bool = False


class PageCreate(BaseModel):
    parent_id: uuid.UUID | None = None
    title: str = Field(default="", max_length=500)
    icon: str | None = Field(default=None, max_length=32)
    kind: str = Field(default="doc", pattern="^(doc|database)$")
    private: bool = False  # 仅自己可见（放在「私人」中）
    # 从模板创建："builtin:<模板标识>" 或模板页面的 id
    template: str | None = Field(default=None, max_length=100)
    # 直接给出正文（开放接口用）：Markdown 或编辑器 JSON 节点
    markdown: str | None = None
    content: list[dict] | None = None


class PageUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    icon: str | None = Field(default=None, max_length=32)
    is_template: bool | None = None


class PageMove(BaseModel):
    parent_id: uuid.UUID | None = None
    # 放到这个兄弟页面之前；为空时放到末尾
    before_id: uuid.UUID | None = None


class PageDetail(PageOut):
    breadcrumbs: list[PageOut] = []
    is_favorite: bool = False
    properties: dict = {}
    db_schema: dict | None = None


class PermissionEntry(BaseModel):
    subject_type: str = Field(pattern="^(everyone|user|group)$")
    subject_id: uuid.UUID | None = None
    level: str = Field(pattern="^(view|comment|edit|full)$")
    name: str = ""  # 返回时附带的显示名称


class SharingOut(BaseModel):
    mode: str
    entries: list[PermissionEntry]
    inherited_from: PageOut | None = None  # inherit 模式下权限来自哪个页面（None 表示全员默认）
    default_level: str
    my_level: str


class SharingIn(BaseModel):
    mode: str = Field(pattern="^(inherit|custom)$")
    entries: list[PermissionEntry] = []


class GroupOut(ORM):
    id: uuid.UUID
    name: str
    description: str
    member_ids: list[uuid.UUID] = []


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    member_ids: list[uuid.UUID] = []


class CommentOut(ORM):
    id: uuid.UUID
    page_id: uuid.UUID
    parent_id: uuid.UUID | None
    user_id: uuid.UUID | None
    body: str
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=10000)
    parent_id: uuid.UUID | None = None
    mentions: list[uuid.UUID] = []


class CommentUpdate(BaseModel):
    body: str | None = Field(default=None, min_length=1, max_length=10000)
    resolved: bool | None = None


class NotificationOut(ORM):
    id: uuid.UUID
    type: str
    page_id: uuid.UUID | None
    actor_id: uuid.UUID | None
    body: str
    read_at: datetime | None
    created_at: datetime
    page_title: str = ""


class VersionOut(ORM):
    id: uuid.UUID
    page_id: uuid.UUID
    title: str
    kind: str
    created_by: uuid.UUID | None
    created_at: datetime
    size: int = 0


class ViewOut(ORM):
    id: uuid.UUID
    database_id: uuid.UUID
    name: str
    type: str
    config: dict
    position: float


class ViewIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    type: str | None = Field(default=None, pattern="^(table|board|calendar|gallery|list)$")
    config: dict | None = None
    position: float | None = None


class RowOut(BaseModel):
    id: uuid.UUID
    title: str
    icon: str | None
    properties: dict
    position: float
    created_at: datetime
    updated_at: datetime
    created_by: uuid.UUID | None
    updated_by: uuid.UUID | None


class RowIn(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    icon: str | None = Field(default=None, max_length=32)
    properties: dict = {}
    # 放到这条记录之前（拖动排序）；新建时为空表示放在末尾
    before_id: uuid.UUID | None = None
    to_end: bool = False  # 移到最后


class SchemaIn(BaseModel):
    properties: list[dict]


class DatabaseOut(BaseModel):
    page: PageOut
    schema_: dict = Field(alias="schema")
    views: list[ViewOut]
    rows: list[RowOut]
    related: dict = {}  # 关联字段 id → {"database_id", "title", "schema", "rows": [...]}
    version: str
    my_level: str

    model_config = ConfigDict(populate_by_name=True)


class SearchHit(BaseModel):
    id: uuid.UUID
    title: str
    icon: str | None
    snippet: str
    updated_at: datetime
    # 命中的是页面中的附件时
    file_id: uuid.UUID | None = None
    file_name: str | None = None
    # keyword：关键词命中；semantic：语义相近；both：两者都命中
    match: str = "keyword"


class ContentOut(BaseModel):
    id: uuid.UUID
    title: str
    format: str
    content: str = ""
    nodes: list[dict] | None = None


class ContentIn(BaseModel):
    format: str = Field(default="markdown", pattern="^(markdown|html|text)$")
    content: str | None = Field(default=None, max_length=2_000_000)
    nodes: list[dict] | None = None
    mode: str = Field(default="append", pattern="^(append|replace)$")


class FileOut(ORM):
    id: uuid.UUID
    name: str
    mime: str
    size: int
    page_id: uuid.UUID | None
    created_at: datetime
    url: str = ""
    status: str = "pending"
    text_source: str | None = None
    error: str | None = None
    meta: dict = {}
    thumbnail_url: str | None = None
    text_length: int = 0
    uploaded_by: uuid.UUID | None = None


class FileText(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    text_source: str | None
    text: str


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
