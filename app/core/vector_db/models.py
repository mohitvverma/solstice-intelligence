from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict


@dataclass(frozen=True)
class IndexDocument:
    doc_id: str
    title: str
    text: str

    @property
    def embedding_text(self) -> str:
        return f"{self.title}. {self.text}"


class SearchHit(BaseModel):
    model_config = ConfigDict(frozen=True)

    doc_id: str
    score: float
    vector_score: float | None = None
    lexical_score: float | None = None


class IndexReport(BaseModel):
    lexical_indexed: int
    vector_indexed: int
    vector_unchanged: int
    vector_model: str
