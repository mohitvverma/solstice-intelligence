from dataclasses import dataclass
from enum import Enum


class ReferenceKind(str, Enum):
    EVENTS = "events"
    PRODUCTS = "products"
    REGISTRATIONS = "registrations"
    GUIDELINES = "guidelines"
    TAXONOMY = "taxonomy"
    SOURCE_DOCUMENTS = "source_documents"


@dataclass(frozen=True)
class UpsertCounts:
    created: int
    updated: int
