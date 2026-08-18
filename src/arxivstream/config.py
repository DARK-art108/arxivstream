"""Validated application configuration."""

from enum import StrEnum
from functools import lru_cache

from pydantic import AnyHttpUrl, BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    """Supported runtime environments."""

    DEVELOPMENT = "development"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class DatabaseSettings(BaseModel):
    """PostgreSQL connection and pool settings."""

    url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/arxivstream"
    pool_size: int = Field(default=10, ge=1, le=100)
    pool_timeout_seconds: float = Field(default=30, gt=0)


class RedisSettings(BaseModel):
    """Redis connection settings."""

    url: str = "redis://localhost:6379/0"


class ServiceSettings(BaseModel):
    """A network service endpoint."""

    url: AnyHttpUrl


class OpenSearchSettings(ServiceSettings):
    """OpenSearch connection settings."""

    url: AnyHttpUrl = AnyHttpUrl("http://localhost:9200")
    username: str | None = None
    password: SecretStr | None = None
    index_name: str = "research-chunks-v3-1024"
    pipeline_name: str = "research-rrf"
    minimum_version: str = "2.19.0"


class ModelSettings(BaseModel):
    """Embedding and generation model contracts."""

    jina_v5_model: str = "jinaai/jina-embeddings-v5-omni-nano"
    jina_v5_dimension: int = Field(default=768, frozen=True)
    jina_v3_model: str = "jina-embeddings-v3"
    jina_v3_dimension: int = Field(default=1024, frozen=True)
    jina_api_key: SecretStr | None = None
    openai_model: str = "gpt-4.1-mini"
    bedrock_model_id: str = "anthropic.claude-3-5-sonnet-20241022-v2:0"
    bedrock_guardrail_id: str | None = None
    bedrock_guardrail_version: str = "DRAFT"


class StorageSettings(BaseModel):
    """S3-compatible object storage settings."""

    bucket: str = "arxivstream"
    region: str = "us-east-1"
    endpoint_url: AnyHttpUrl | None = None


class AwsSettings(BaseModel):
    """AWS runtime settings."""

    region: str = "us-east-1"


class TelemetrySettings(BaseModel):
    """Optional telemetry export credentials and endpoints."""

    otlp_endpoint: AnyHttpUrl | None = None
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    logfire_token: SecretStr | None = None


class OrchestrationSettings(BaseModel):
    """Prefect API and deployment configuration."""

    api_url: AnyHttpUrl = AnyHttpUrl("http://localhost:4200/api")
    work_pool: str = "arxivstream"


class Settings(BaseSettings):
    """Root settings loaded from environment variables and an optional .env."""

    model_config = SettingsConfigDict(
        env_prefix="ARXIVSTREAM_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        validate_default=True,
    )

    environment: Environment = Environment.DEVELOPMENT
    log_level: str = "INFO"
    database: DatabaseSettings = DatabaseSettings()
    redis: RedisSettings = RedisSettings()
    qdrant: ServiceSettings = ServiceSettings(url=AnyHttpUrl("http://localhost:6333"))
    opensearch: OpenSearchSettings = OpenSearchSettings()
    storage: StorageSettings = StorageSettings()
    aws: AwsSettings = AwsSettings()
    telemetry: TelemetrySettings = TelemetrySettings()
    orchestration: OrchestrationSettings = OrchestrationSettings()
    models: ModelSettings = ModelSettings()
    openai_api_key: SecretStr | None = None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load and cache validated process configuration."""
    return Settings()
