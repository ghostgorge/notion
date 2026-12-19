from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """所有配置均通过环境变量注入（见仓库根目录 .env.example）。"""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "位面"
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
