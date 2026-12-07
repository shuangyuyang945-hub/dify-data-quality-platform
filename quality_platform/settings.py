from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str
    redis_url: str
    api_key: SecretStr = Field(min_length=32)
    s3_endpoint: str
    s3_public_endpoint: str
    s3_access_key: SecretStr
    s3_secret_key: SecretStr
    s3_bucket: str = "quality"
    shared_roots: dict[str, str] = {}
    work_dir: Path = Path(".local/work")
    max_upload_bytes: int = Field(default=2 * 1024**3, gt=0)
    max_unpacked_bytes: int = Field(default=8 * 1024**3, gt=0)
    max_zip_entries: int = Field(default=20000, gt=0)
    max_zip_ratio: int = Field(default=1000, gt=0)
    result_ttl: int = Field(default=300, ge=30, le=3600)
    node_binary: str = "node"
    engine_timeout: int = Field(default=1800, ge=30)
    report_timeout: int = Field(default=600, ge=30)


@lru_cache
def settings():
    return Settings()
