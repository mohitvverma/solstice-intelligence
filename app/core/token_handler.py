from typing import Any, Mapping

from loguru import logger
from pydantic import BaseModel, ConfigDict

from app.core.settings import config_settings


class UsageTotals(BaseModel):
    model_config = ConfigDict(frozen=True)

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    llm_calls: int = 0

    @classmethod
    def from_response(
        cls, usage_metadata: Mapping[str, Any] | None, model_id: str
    ) -> "UsageTotals":
        metadata = usage_metadata or {}
        details = metadata.get("input_token_details") or {}
        tokens = {
            "input": int(metadata.get("input_tokens") or 0),
            "output": int(metadata.get("output_tokens") or 0),
            "cache_read": int(details.get("cache_read") or 0),
            "cache_write": int(details.get("cache_creation") or 0),
        }
        rates = config_settings.MODEL_PRICING.get(model_id)
        if rates is None:
            logger.warning(
                f"No pricing configured for model {model_id}; cost recorded as 0"
            )
        return cls(
            input_tokens=tokens["input"],
            output_tokens=tokens["output"],
            cache_read_tokens=tokens["cache_read"],
            cache_write_tokens=tokens["cache_write"],
            cost_usd=sum(count * rates[name] for name, count in tokens.items())
            if rates
            else 0.0,
            llm_calls=1,
        )

    def plus(self, other: "UsageTotals") -> "UsageTotals":
        return UsageTotals(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
            cost_usd=self.cost_usd + other.cost_usd,
            llm_calls=self.llm_calls + other.llm_calls,
        )
