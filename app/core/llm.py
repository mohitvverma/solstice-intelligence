import hashlib
import io
import json
from pathlib import Path
from typing import Any, Callable

import boto3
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


class RecordedBedrockClient:
    def __init__(self, directory: Path, client: Any | None):
        self._directory = directory
        self._client = client

    def _stable(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: self._stable(item)
                for key, item in value.items()
                if key
                not in (
                    "thread_id",
                    "execution_time_ms",
                    "ended_at",
                    "retries",
                    "decided_at",
                    "reviewer",
                )
            }
        if isinstance(value, list):
            return [self._stable(item) for item in value]
        if isinstance(value, str) and value.startswith("{"):
            try:
                return self._stable(json.loads(value))
            except json.JSONDecodeError:
                return value
        return value

    def _recorded(
        self, operation: str, request: Any, call: Callable[[], dict[str, Any]]
    ) -> dict[str, Any]:
        key = hashlib.sha256(
            json.dumps(
                [operation, self._stable(request)], sort_keys=True, default=str
            ).encode("utf-8")
        ).hexdigest()
        path = self._directory / f"{operation}-{key[:32]}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        if self._client is None:
            raise LookupError(
                f"No recorded {operation} answer for this request in {self._directory}. "
                "LLM_REPLAY_MODE=replay answers only the requests that were recorded: use the "
                "recorded event and the recorded reviewer reply, or set LLM_REPLAY_MODE=off "
                "with AWS credentials"
            )
        response = call()
        self._directory.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(response), encoding="utf-8")
        logger.info(f"Recorded {operation} answer | file={path.name}")
        return json.loads(path.read_text(encoding="utf-8"))

    def converse(self, **request: Any) -> dict[str, Any]:
        return self._recorded(
            "converse",
            request,
            lambda: {
                key: value
                for key, value in self._client.converse(**request).items()
                if key != "ResponseMetadata"
            },
        )

    def invoke_model(
        self, body: str, modelId: str, accept: str, contentType: str
    ) -> dict[str, Any]:
        recorded = self._recorded(
            "invoke_model",
            {"modelId": modelId, "body": body},
            lambda: {
                "body": self._client.invoke_model(
                    body=body, modelId=modelId, accept=accept, contentType=contentType
                )["body"]
                .read()
                .decode("utf-8")
            },
        )
        return {"body": io.BytesIO(recorded["body"].encode("utf-8"))}


def get_recorded_client() -> RecordedBedrockClient:
    return RecordedBedrockClient(
        config_settings.LLM_REPLAY_DIR,
        None
        if config_settings.LLM_REPLAY_MODE == "replay"
        else boto3.client(
            "bedrock-runtime",
            region_name=config_settings.AWS_REGION_NAME,
            aws_access_key_id=config_settings.AWS_ACCESS_KEY_ID.get_secret_value(),
            aws_secret_access_key=config_settings.AWS_SECRET_ACCESS_KEY.get_secret_value(),
            config=get_boto_config(),
        ),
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
        "region_name": config_settings.AWS_REGION_NAME,
        "config": get_boto_config(),
    }
    if config_settings.LLM_REPLAY_MODE == "off":
        kwargs["aws_access_key_id"] = (
            config_settings.AWS_ACCESS_KEY_ID.get_secret_value()
        )
        kwargs["aws_secret_access_key"] = (
            config_settings.AWS_SECRET_ACCESS_KEY.get_secret_value()
        )
    else:
        kwargs["client"] = kwargs["bedrock_client"] = get_recorded_client()
    if "max_tokens" in options:
        kwargs["max_tokens"] = options["max_tokens"]
    if "thinking" in options:
        kwargs["additional_model_request_fields"] = {"thinking": options["thinking"]}
    logger.info(
        f"get_chat_model: key={model_key} model_id={model_id} max_tokens={kwargs.get('max_tokens')}"
    )
    return ChatBedrockConverse(**kwargs)


def get_embeddings_model(model_key: str = "EMBEDDING_MODEL_NAME") -> BedrockEmbeddings:
    if config_settings.LLM_REPLAY_MODE != "off":
        return BedrockEmbeddings(
            model_id=getattr(config_settings, model_key),
            client=get_recorded_client(),
            region_name=config_settings.AWS_REGION_NAME,
        )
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
