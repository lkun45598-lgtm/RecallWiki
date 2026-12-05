from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Project(Model):
    id: str = Field(pattern=r"^[a-zA-Z0-9_.-]+$")
    name: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)


class SourceBlock(Model):
    locator: str = Field(min_length=1)
    text: str
    uri: str | None = None
    title: str | None = None
    captured_at: str | None = None
    last_synced_at: str | None = None
    is_current: bool | None = None


class SourceDoc(Model):
    project_id: str
    kind: str = Field(min_length=1)
    uri: str = Field(min_length=1)
    title: str
    blocks: list[SourceBlock] = Field(min_length=1)
    captured_at: str = Field(default_factory=now)

    @field_validator("captured_at")
    @classmethod
    def zoned_timestamp(cls, value):
        if datetime.fromisoformat(value).tzinfo is None:
            raise ValueError("captured_at 必须包含时区")
        return value

    @field_validator("blocks")
    @classmethod
    def unique_locators(cls, value):
        locators = [block.locator for block in value]
        if len(set(locators)) != len(locators) or "document" in locators:
            raise ValueError("正文定位必须唯一且不能使用 document")
        return value


class SourceRef(Model):
    source_id: str
    revision: str
    locator: str = "document"


class Snapshot(Model):
    id: str
    project_id: str
    author: str
    text: str
    refs: list[SourceRef]
    captured_at: str
    status: Literal["reported"] = "reported"


class CandidateVersionRef(Model):
    candidate_id: str
    revision: str


class CandidateDraft(Model):
    project_id: str
    kind: Literal["knowledge", "todo"] = "knowledge"
    text: str = Field(min_length=1)
    refs: list[SourceRef] = Field(min_length=1)
    owner: str | None = None
    due_text: str | None = None
    validation: Literal["unverified", "source_supported"] = "unverified"
    supersedes: list[CandidateVersionRef] = Field(default_factory=list)


class Candidate(Model):
    id: str
    revision: str
    draft: CandidateDraft
    state: Literal["pending", "approved", "rejected"]
    created_at: str
    superseded: bool = False


class SearchHit(Model):
    ref: SourceRef
    project_id: str
    title: str
    excerpt: str
    uri: str = ""
    captured_at: str = ""
    last_synced_at: str = ""


class ContextPacket(Model):
    project_id: str
    context_revision: str
    generated_at: str
    knowledge: list[Candidate]
    snapshots: list[Snapshot]
    materials: list[SearchHit]
    unresolved: list[str]
    omitted: list[dict] = Field(default_factory=list)
