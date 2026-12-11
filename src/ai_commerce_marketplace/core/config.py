from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-change-me-not-for-production-use"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    jwt_secret: str = DEV_JWT_SECRET
    jwt_expire_minutes: int = 60
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    env: str = "development"

    # Documents uploaded for retrieval (see docs/rag-ingestion.md).
    rag_max_file_mb: int = Field(default=5, ge=1, le=50)
    rag_max_documents_per_store: int = Field(default=50, ge=1)
    rag_chunk_size: int = Field(default=900, ge=100, le=4000)  # characters
    rag_chunk_overlap: int = Field(default=150, ge=0)

    # Vector index (see docs/rag-indexing.md). Off until QDRANT_URL and GEMINI_API_KEY are set.
    qdrant_url: str | None = None
    qdrant_api_key: str | None = None
    qdrant_collection: str = "knowledge"  # prefix; the model and size are added to it
    embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = Field(default=768, ge=128, le=3072)
    # Passages whose meaning is less similar to the question than this are ignored. 0 = keep
    # all; calibrate with scripts/retrieval_eval.py.
    rag_min_similarity: float = Field(default=0.0, ge=0.0, le=1.0)
    # A second look from the LLM at the best passages (services/rerank.py). Off: it costs a call.
    rag_rerank: bool = False
    rag_rerank_candidates: int = Field(default=8, ge=2, le=20)  # passages the model reorders

    # LLM layer. LLM_PROVIDERS is ordered: first = primary, the rest = fallbacks.
    llm_providers: str = "gemini,openai,groq,openrouter"  # a provider without a key is skipped
    llm_timeout_s: float = 30.0
    llm_gemini_thinking: str = "auto"  # auto | none | minimal | low | medium | high
    # Who splits a message into tasks: "rules" (keywords only, no model call), "hybrid" (rules,
    # and the model only for a message the rules cannot place or may have missed a part of) or
    # "llm" (the model for every message of a role with several agents).
    planner_mode: Literal["rules", "hybrid", "llm"] = "hybrid"
    assistant_debug_trace: bool = False  # return the routing/tool trace in /assistant/chat
    assistant_rate_limit_per_minute: int = 20  # per user (or IP for visitors); 0 = off
    llm_models: dict[str, str] = {}  # per-provider model override, e.g. {"gemini": "..."}
    gemini_api_key: str | None = None
    groq_api_key: str | None = None
    xai_api_key: str | None = None  # Grok
    openrouter_api_key: str | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None

    # Langfuse Cloud tracing (see core/tracing.py). Off unless both keys are set.
    langfuse_enabled: bool = True  # tests set LANGFUSE_ENABLED=false
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str = "https://cloud.langfuse.com"
    langfuse_capture_content: bool = False  # true also sends prompts, tool arguments and replies

    @field_validator("database_url")
    @classmethod
    def _use_psycopg(cls, url: str) -> str:
        """Hosts such as Render give ``postgresql://``; SQLAlchemy needs the driver named."""
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url.removeprefix(prefix)
        return url

    @model_validator(mode="after")
    def _check_chunk_overlap(self) -> "Settings":
        if self.rag_chunk_overlap >= self.rag_chunk_size // 2:
            raise ValueError("RAG_CHUNK_OVERLAP must be less than half of RAG_CHUNK_SIZE")
        return self

    @model_validator(mode="after")
    def _reject_dev_secret_in_production(self) -> "Settings":
        if self.env == "production" and self.jwt_secret == DEV_JWT_SECRET:
            raise ValueError("JWT_SECRET must be changed when ENV=production")
        return self


settings = Settings()
