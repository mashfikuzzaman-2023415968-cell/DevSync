"""Policy documents and acceptances (§25.4, D368, D369). A document is plain text in sections:
no Markdown and no HTML, so the page renders it without a parser."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    Discriminator,
    Field,
    Tag,
    TypeAdapter,
    field_validator,
)

from app.core.fair_work_types import LegalReview, PolicyKind, PolicyStatus
from app.schemas.common import StrictRequest
from app.schemas.profiles import _line

MAX_SECTIONS = 200
Text = Annotated[str, BeforeValidator(_line), Field(min_length=1, max_length=4000)]
Cell = Annotated[str, BeforeValidator(_line), Field(max_length=4000)]
Version = Annotated[int, Field(ge=1, le=1_000_000)]


class TextBlock(StrictRequest):
    type: Literal["p", "note"]
    text: Text


class ListBlock(StrictRequest):
    type: Literal["ul", "ol"]
    items: list[Text] = Field(min_length=1, max_length=50)


class TableBlock(StrictRequest):
    type: Literal["table"]
    head: list[Text] = Field(min_length=1, max_length=6)
    rows: list[list[Cell]] = Field(min_length=1, max_length=50)

    @field_validator("rows")
    @classmethod
    def _same_width(cls, rows: list[list[str]]) -> list[list[str]]:
        if len({len(row) for row in rows}) > 1:
            raise ValueError("Every row needs the same number of cells.")
        return rows


def _block_kind(value: object) -> str | None:
    """Which kind of block to check against, so an error names only that kind's fields. (A plain
    `discriminator="type"` can't be used with `StrictRequest`'s checks on every field.)"""
    kind = value.get("type") if isinstance(value, dict) else getattr(value, "type", None)
    if not isinstance(kind, str):
        return None
    return {"p": "text", "note": "text", "ul": "list", "ol": "list"}.get(kind, kind)


Block = Annotated[
    Annotated[TextBlock, Tag("text")]
    | Annotated[ListBlock, Tag("list")]
    | Annotated[TableBlock, Tag("table")],
    Discriminator(_block_kind),
]


class Section(StrictRequest):
    """`id` is what a decision cites: a number ("5.3") or a word ("final")."""

    id: str = Field(pattern=r"^([0-9]{1,3}(\.[0-9]{1,3}){0,2}|[a-z]{1,20})$", max_length=20)
    heading: Annotated[str, BeforeValidator(_line), Field(min_length=1, max_length=200)]
    blocks: list[Block] = Field(max_length=50)


Sections = Annotated[list[Section], Field(min_length=1, max_length=MAX_SECTIONS)]
SECTIONS: TypeAdapter[list[Section]] = TypeAdapter(Sections)


def _unique_ids(sections: list[Section]) -> list[Section]:
    ids = [s.id for s in sections]
    if len(ids) != len(set(ids)):
        raise ValueError("Each section needs its own number.")
    return sections


class PolicyVersionOut(BaseModel):
    """One published version, without its text."""

    kind: PolicyKind
    version: int
    title: str
    summary_of_changes: str
    material: bool
    published_at: datetime
    effective_at: datetime
    current: bool
    legal_review: LegalReview


class PolicyDocumentOut(PolicyVersionOut):
    sections: list[Section]
    sha256: str
    legal_reviewed_at: datetime | None
    versions: list[int] = Field(description="Every published version, newest first")


class RoleItem(BaseModel):
    key: str
    text: str


class AcceptanceText(BaseModel):
    """The words of the two boxes for one role: what the server hashes into the acceptance."""

    role: Literal["CLIENT", "DEVELOPER", "ADMIN"]
    policy: str
    acknowledgement: str
    items: list[RoleItem]


class PolicyList(BaseModel):
    """The current version of each document and the acceptance words."""

    items: list[PolicyVersionOut]
    acceptance: list[AcceptanceText]


class PolicyVersions(StrictRequest):
    """The versions that were on the page."""

    RIGHTS_POLICY: Version
    TERMS_OF_USE: Version
    PRIVACY_NOTICE: Version


class PolicyAcceptIn(StrictRequest):
    versions: PolicyVersions
    accept_policy: Literal[True]
    accept_role: Literal[True]


class PolicyDue(BaseModel):
    kind: PolicyKind
    version: int
    title: str
    summary_of_changes: str
    effective_at: datetime


class AcceptanceOut(BaseModel):
    kind: PolicyKind
    version: int
    title: str
    role: Literal["CLIENT", "DEVELOPER", "ADMIN"]
    accepted_at: datetime


class PolicyStatusOut(BaseModel):
    """`required`: to accept now. `upcoming`: published, takes effect later, not accepted yet."""

    satisfied: bool
    required: list[PolicyDue]
    upcoming: list[PolicyDue]
    acceptances: list[AcceptanceOut]


# ------------------------------------------------------------------------------- admin


class AdminPolicyRow(BaseModel):
    id: uuid.UUID
    kind: PolicyKind
    version: int
    title: str
    summary_of_changes: str
    status: PolicyStatus
    material: bool
    published_at: datetime | None
    effective_at: datetime | None
    current: bool
    legal_review: LegalReview
    legal_review_note: str | None
    legal_reviewed_at: datetime | None
    accepted_count: int = Field(ge=0, description="Active users who accepted this version")
    updated_at: datetime


class AdminPolicyList(BaseModel):
    items: list[AdminPolicyRow]
    min_notice_days: int = Field(description="Least notice before a material change takes effect")


class AdminPolicyOut(AdminPolicyRow):
    sections: list[Section]
    sha256: str


class PolicyDraftIn(StrictRequest):
    kind: PolicyKind


class PolicyEditIn(StrictRequest):
    title: Annotated[str, BeforeValidator(_line), Field(min_length=3, max_length=200)]
    sections: Annotated[Sections, AfterValidator(_unique_ids)]
    summary_of_changes: Annotated[str, BeforeValidator(_line), Field(max_length=1000)] = ""
    updated_at: AwareDatetime = Field(
        description="`updated_at` of the draft that was edited; an older one is refused (409)"
    )


class PolicyPublishIn(StrictRequest):
    material: bool
    effective_at: AwareDatetime


class LegalReviewIn(StrictRequest):
    note: Annotated[
        str,
        BeforeValidator(_line),
        Field(min_length=20, max_length=1000, description="Who reviewed it, and when"),
    ]
