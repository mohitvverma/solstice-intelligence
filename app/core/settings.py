from pathlib import Path
from typing import Any, ClassVar, Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    REFERENCE_DB_PATH: Path = (
        Path(__file__).resolve().parents[2] / "var" / "reference.sqlite"
    )
    CHECKPOINT_DB_PATH: Path = (
        Path(__file__).resolve().parents[2] / "var" / "checkpoints.sqlite"
    )

    AWS_ACCESS_KEY_ID: SecretStr | None = None
    AWS_SECRET_ACCESS_KEY: SecretStr | None = None
    AWS_REGION_NAME: str = "us-east-1"
    BOTO_CONNECT_TIMEOUT: int = Field(default=10, gt=0)
    BOTO_READ_TIMEOUT: int = Field(default=120, gt=0)
    BOTO_MAX_RETRY_ATTEMPTS: int = Field(default=3, ge=1)

    CHAT_MODEL_NAME: str = "us.anthropic.claude-sonnet-5-5"
    REVIEW_MODEL_NAME: str = "us.anthropic.claude-sonnet-5-5"
    EMBEDDING_MODEL_NAME: str = "amazon.titan-embed-text-v2:0"
    PROMPT_CACHE_ENABLED: bool = True
    PROMPT_CACHE_TTL: Literal["5m", "1h"] = "5m"

    AWS_BEDROCK_MODEL_PROVIDERS: ClassVar[dict[str, str]] = {
        "CHAT_MODEL_NAME": "anthropic",
        "REVIEW_MODEL_NAME": "anthropic",
    }
    AWS_BEDROCK_MODEL_KWARGS: ClassVar[dict[str, dict[str, Any]]] = {
        "CHAT_MODEL_NAME": {"max_tokens": 4096},
        "REVIEW_MODEL_NAME": {"max_tokens": 2048},
    }
    AWS_BEDROCK_MODEL_REQUEST_OPTIONS: ClassVar[dict[str, dict[str, Any]]] = {
        "us.anthropic.claude-sonnet-5-5": {"thinking": {"type": "between_tools"}},
    }
    MODEL_PRICING: ClassVar[dict[str, dict[str, float]]] = {
        "us.anthropic.claude-sonnet-5-5": {
            "input": 2.00 / 1_000_000,
            "output": 10.00 / 1_000_000,
            "cache_read": 0.10 / 1_000_000,
            "cache_write": 2.50 / 1_000_000,
        },
    }

    HYBRID_ALPHA: float = Field(default=0.5, ge=0.0, le=1.0)
    RETRIEVAL_CANDIDATES: int = Field(default=6, ge=1)
    RETRIEVAL_MAX_PASSAGES: int = Field(default=3, ge=1)
    RETRIEVAL_MIN_PASSAGES: int = Field(default=2, ge=0)
    SEMANTIC_VALIDATION_ENABLED: bool = True
    INTERNAL_AUTHORITY: str = "Internal"
    INGESTION_DATA_DIR: Path = Path(__file__).resolve().parents[2] / "data"
    INGESTION_ALLOWED_HOSTS: list[str] = Field(default_factory=list)
    INGESTION_MAX_FILES: int = Field(default=200, ge=1)
    EXTRACTION_CONFIDENCE_THRESHOLD: float = Field(default=0.85, ge=0.0, le=1.0)
    PRODUCT_MATCH_MIN_CONFIDENCE: float = Field(default=0.75, ge=0.0, le=1.0)
    APPROVAL_GATE_ENABLED: bool = True
    APPROVAL_REQUIRED_LEVELS: list[Literal["low", "medium", "high"]] = Field(
        default_factory=lambda: ["medium", "high"]
    )
    KNOWN_EVENT_STATUSES: list[str] = Field(
        default_factory=lambda: ["final", "draft"], min_length=1
    )
    NON_FINAL_STATUSES: list[str] = Field(default_factory=lambda: ["draft"])
    MAX_REVIEW_CLARIFICATIONS: int = Field(default=3, ge=0)
    NODE_TIMEOUT_RETRY_ATTEMPTS: int = Field(default=2, ge=1)
    MAX_QA_REGENERATIONS: int = Field(default=2, ge=0)
    LLM_CORRECTION_ATTEMPTS: int = Field(default=2, ge=0)
    GRAPH_RECURSION_LIMIT: int = Field(default=60, ge=10)
    TOOL_MAX_REPEATED_CALLS: int = Field(default=2, ge=1)
    MODEL_RETRY_MAX_RETRIES: int = Field(default=2, ge=0)
    TOOL_RETRY_MAX_RETRIES: int = Field(default=2, ge=0)
    RETRY_INITIAL_DELAY_SECONDS: float = Field(default=0.5, ge=0.0)
    NODE_TIMEOUT_SECONDS: float = Field(default=600.0, gt=0.0)

    LLM_REPLAY_MODE: Literal["off", "record", "replay"] = "off"
    LLM_REPLAY_DIR: Path = (
        Path(__file__).resolve().parents[2] / "samples" / "llm_replay"
    )

    FAULT_INJECTION_NODE: str | None = None
    FAULT_INJECTION_FAILURES: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check_settings(self) -> "Settings":
        if self.LLM_REPLAY_MODE != "replay" and not (
            self.AWS_ACCESS_KEY_ID
            and self.AWS_SECRET_ACCESS_KEY
            and self.AWS_ACCESS_KEY_ID.get_secret_value()
            and self.AWS_SECRET_ACCESS_KEY.get_secret_value()
        ):
            raise ValueError(
                "AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY must both be non-empty, "
                "unless LLM_REPLAY_MODE is replay"
            )
        unpriced = sorted(
            {self.CHAT_MODEL_NAME, self.REVIEW_MODEL_NAME} - set(self.MODEL_PRICING)
        )
        if unpriced:
            raise ValueError(
                f"No pricing configured for {', '.join(unpriced)}; add it to MODEL_PRICING "
                "so token costs are not reported as zero"
            )
        if self.FAULT_INJECTION_FAILURES > 0 and not self.FAULT_INJECTION_NODE:
            raise ValueError(
                "FAULT_INJECTION_NODE must be set when FAULT_INJECTION_FAILURES is greater than zero"
            )
        return self


config_settings = Settings()
