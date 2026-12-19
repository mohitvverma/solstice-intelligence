from typing import Any

from botocore.config import Config
from langchain_aws import BedrockEmbeddings, ChatBedrockConverse
from langchain_core.messages import SystemMessage
from loguru import logger

from app.core.settings import config_settings


def get_boto_config() -> Config:
    return Config(
        connect_timeout=config_settings.BOTO_CONNECT_TIMEOUT,
        read_timeout=config_settings.BOTO_READ_TIMEOUT,
        retries={
            "max_attempts": config_settings.BOTO_MAX_RETRY_ATTEMPTS,
            "mode": "standard",
        },
    )


def get_chat_model(model_key: str) -> ChatBedrockConverse:
    model_id = getattr(config_settings, model_key)
    options = {
        **config_settings.AWS_BEDROCK_MODEL_REQUEST_OPTIONS.get(model_id, {}),
        **config_settings.AWS_BEDROCK_MODEL_KWARGS.get(model_key, {}),
    }
    kwargs: dict[str, Any] = {
        "model_id": model_id,
        "provider": config_settings.AWS_BEDROCK_MODEL_PROVIDERS[model_key],
        "aws_access_key_id": config_settings.AWS_ACCESS_KEY_ID.get_secret_value(),
        "aws_secret_access_key": config_settings.AWS_SECRET_ACCESS_KEY.get_secret_value(),
        "region_name": config_settings.AWS_REGION_NAME,
        "config": get_boto_config(),
    }
    if "max_tokens" in options:
        kwargs["max_tokens"] = options["max_tokens"]
    if "thinking" in options:
        kwargs["additional_model_request_fields"] = {"thinking": options["thinking"]}
    logger.info(
        f"get_chat_model: key={model_key} model_id={model_id} max_tokens={kwargs.get('max_tokens')}"
    )
    return ChatBedrockConverse(**kwargs)


def get_embeddings_model(model_key: str = "EMBEDDING_MODEL_NAME") -> BedrockEmbeddings:
    return BedrockEmbeddings(
        model_id=getattr(config_settings, model_key),
        aws_access_key_id=config_settings.AWS_ACCESS_KEY_ID.get_secret_value(),
        aws_secret_access_key=config_settings.AWS_SECRET_ACCESS_KEY.get_secret_value(),
        region_name=config_settings.AWS_REGION_NAME,
        config=get_boto_config(),
    )


def get_system_message(prompt: str) -> SystemMessage:
    blocks: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    if config_settings.PROMPT_CACHE_ENABLED:
        cache_point: dict[str, Any] = {"type": "default"}
        if config_settings.PROMPT_CACHE_TTL == "1h":
            cache_point["ttl"] = "1h"
        blocks.append({"cachePoint": cache_point})
    return SystemMessage(content=blocks)
