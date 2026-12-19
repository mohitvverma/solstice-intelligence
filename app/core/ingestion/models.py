from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.db.models import ReferenceKind


class IngestionRequestDto(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    request_id: str | None = Field(
        default=None, max_length=200, description="Caller's own ID, echoed back"
    )
    pre_signed_url: str = Field(
        min_length=1,
        max_length=2000,
        description="A file inside the ingestion data directory, or an http(s) URL on an allowed host",
    )
    file_name: str | None = Field(
        default=None,
        max_length=255,
        description="Display name; derived from the path when omitted",
    )
    file_type: Literal["json", "csv", "txt"] = Field(
        description="How the file is parsed"
    )
    namespace_name: ReferenceKind = Field(
        description="The reference dataset the file belongs to"
    )


class IngestionResponseDto(BaseModel):
    request_id: str | None = None
    file_path: str
    file_name: str | None = None
    file_type: str
    namespace_name: str
    chunk_count: int = Field(ge=0, description="Records stored from this file")
    status: Literal["COMPLETED", "FAILED"]
    error_detail: str | None = None
