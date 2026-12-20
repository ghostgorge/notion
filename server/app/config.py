from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """所有配置均通过环境变量注入（见仓库根目录 .env.example）。"""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "位面"
    app_version: str = "1.6.0"
    secret_key: str = "change-me"
    token_expire_hours: int = 24 * 7
    cookie_secure: bool = False

    database_url: str = "postgresql+asyncpg://weimian:weimian@localhost:5432/weimian"
    # 每个 API worker 的连接池大小。4 个 worker × (10 + 10) = 最多 80 个连接。
    db_pool_size: int = 10
    db_max_overflow: int = 10

    # 页面未单独设置权限时，全员的默认权限：view / comment / edit
    default_page_level: str = "edit"
    # 协同服务的内部地址（接口服务通过它让协同服务立即保存、替换正在编辑的文档）
    collab_internal_url: str = "http://collab:8001"

    # 首次启动时自动创建的管理员（仅在数据库中没有任何用户时生效）
    admin_email: str | None = None
    admin_password: str | None = None
    admin_name: str = "管理员"

    # 文件存储：local（本地目录）或 s3（MinIO 等兼容 S3 的对象存储）
    storage_driver: str = "local"
    storage_local_dir: str = "./data/files"
    s3_endpoint: str = "minio:9000"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_bucket: str = "weimian"
    s3_secure: bool = False
    max_upload_mb: int = 200

    # 协同服务：文档持久化的间隔（秒）
    collab_flush_interval: float = 2.0

    # 大模型接口（OpenAI 兼容协议，例如内网部署的 vLLM / Ollama / Xinference）
    ai_enabled: bool = False
    ai_base_url: str = "http://llm:8000/v1"
    ai_api_key: str = ""
    ai_model: str = "qwen2.5-7b-instruct"
    ai_timeout: float = 120.0
    ai_max_input_chars: int = 12000

    # 对外访问地址（用于单点登录回调、Webhook 中的页面链接），例如 https://wiki.corp.local
    public_url: str = ""

    # ---------------- 第三阶段 ----------------
    # 后台任务（worker 容器）
    worker_concurrency: int = 2
    # 附件解析：文字提取 / OCR / 语音转文字
    ocr_enabled: bool = True
    ocr_languages: str = "chi_sim+eng"
    ocr_max_pages: int = 30  # 扫描版 PDF 最多识别的页数
    extract_max_chars: int = 500_000
    # 语音转文字：OpenAI 兼容的 /audio/transcriptions 接口（如内网部署的 Whisper / FunASR / Xinference）
    asr_enabled: bool = False
    asr_base_url: str = ""  # 为空时使用 AI_BASE_URL
    asr_api_key: str = ""
    asr_model: str = "whisper-1"
    asr_language: str = "zh"
    asr_timeout: float = 1800.0

    # LDAP / Active Directory 登录
    ldap_enabled: bool = False
    ldap_url: str = "ldap://ldap:389"
    ldap_start_tls: bool = False
    ldap_bind_dn: str = ""
    ldap_bind_password: str = ""
    ldap_base_dn: str = ""
    # {login} 会被替换为用户输入的账号（已转义）
    ldap_user_filter: str = "(|(mail={login})(uid={login})(sAMAccountName={login}))"
    ldap_email_attr: str = "mail"
    ldap_name_attr: str = "displayName"
    # 按 LDAP 组（memberOf 的 CN）同步位面中的团队
    ldap_sync_groups: bool = False
    ldap_group_attr: str = "memberOf"

    # OIDC 单点登录（Keycloak、Authing、企业微信/钉钉网关等标准 OIDC 服务）
    oidc_enabled: bool = False
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_scopes: str = "openid profile email"
    oidc_button_text: str = "企业统一登录"
    # 只允许这些邮箱域名登录，逗号分隔；为空表示不限制
    oidc_allowed_domains: str = ""
    # 为 true 时，SSO 首次登录的用户自动创建账号；否则需要管理员先创建同邮箱的账号
    sso_auto_create: bool = True

    # ---------------- 第四阶段 ----------------
    # 向量化（语义检索 / 知识问答）：OpenAI 兼容的 /embeddings 接口（bge-m3、bge-large-zh、m3e 等）
    embedding_enabled: bool = False
    embedding_base_url: str = ""  # 为空时使用 AI_BASE_URL
    embedding_api_key: str = ""  # 为空时使用 AI_API_KEY
    embedding_model: str = "bge-m3"
    # 向量维度必须与模型一致（bge-m3 为 1024）。修改后需执行：docker compose exec api python -m app.cli reindex --reset
    embedding_dim: int = 1024
    embedding_batch: int = 16
    embedding_timeout: float = 60.0
    chunk_size: int = 600
    chunk_overlap: int = 80
    # 知识问答：检索的片段数量与上下文长度上限
    rag_top_k: int = 8
    rag_max_context_chars: int = 9000

    # ---------------- 第六阶段：安全与运维 ----------------
    # 密码策略：最小长度；至少包含几类字符（小写、大写、数字、符号）；有效期（天，0 表示不过期）
    password_min_length: int = 8
    password_min_classes: int = 2
    password_max_age_days: int = 0
    # 登录防暴力破解：同一账号在窗口期内失败 N 次后锁定；同一来源 IP 失败过多也会锁定
    login_max_failures: int = 5
    login_ip_max_failures: int = 30
    login_window_minutes: int = 15
    login_lock_minutes: int = 15
    # 授权许可：许可文件路径（也可在「管理后台 → 授权」上传）；验签公钥（PEM，为空使用内置公钥）
    license_file: str = ""
    license_public_key: str = ""
    # 为 true 时，未导入有效授权只允许 UNLICENSED_SEATS 个启用账号
    license_enforce: bool = False
    unlicensed_seats: int = 10
    # 日志格式：text / json（接入 ELK、Loki 等日志平台时用 json）
    log_format: str = "text"
    # Prometheus 指标：/metrics 只在容器网络内可访问；设置后需要 Bearer 令牌
    metrics_token: str = ""
    # 后台任务进程的指标端口（0 关闭）
    worker_metrics_port: int = 9101

    # 审计日志保留天数
    audit_retention_days: int = 365
    # 允许 Webhook 推送到的地址前缀，逗号分隔；为空表示不限制
    webhook_allowed_prefixes: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
