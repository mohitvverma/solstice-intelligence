from datetime import date

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ReferenceRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)


class Product(ReferenceRecord):
    product_id: str = Field(min_length=1)
    brand_name: str = Field(min_length=1)
    active_ingredient: str = Field(min_length=1)
    strength: str = Field(min_length=1)
    dosage_form: str = Field(min_length=1)
    therapeutic_area: str
    mah: str


class Registration(ReferenceRecord):
    registration_id: str = Field(min_length=1)
    product_id: str = Field(min_length=1)
    market: str = Field(min_length=1)
    authority: str = Field(min_length=1)
    registration_status: str = Field(min_length=1)
    mah: str


class Guideline(ReferenceRecord):
    guideline_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    authority: str = Field(min_length=1)
    domain: str
    status: str = Field(min_length=1)
    effective_date: date
    version: str
    supersedes: list[str]
    text: str = Field(min_length=1)


class CtdSection(ReferenceRecord):
    section: str = Field(min_length=1)
    title: str
    module: str
    topics: list[str]


class CtdTaxonomy(ReferenceRecord):
    taxonomy_version: str
    sections: list[CtdSection] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_sections(self) -> "CtdTaxonomy":
        codes = [section.section for section in self.sections]
        repeated = sorted({code for code in codes if codes.count(code) > 1})
        if repeated:
            raise ValueError(
                f"CTD section codes appear more than once: {', '.join(repeated)}"
            )
        return self


class SourceDocument(ReferenceRecord):
    source_reference: str = Field(min_length=1)
    text: str = Field(min_length=1)


class RegulatoryEvent(ReferenceRecord):
    model_config = ConfigDict(frozen=True, extra="ignore", str_strip_whitespace=True)

    event_id: str = Field(min_length=1)
    source: str
    title: str
    publication_date: date
    effective_date: date | None
    document_type: str
    status: str
    url: str
    summary: str
    full_text: str
    products_mentioned: list[str]
    active_ingredients: list[str]
    strength: str | None
    dosage_form: str | None
    therapeutic_area: str
    regulatory_domains: list[str]
    extraction_confidence: float
    source_reference: str
