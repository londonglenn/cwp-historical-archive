"""Local, annotated demo imports. Source bodies never control the allowlist."""

from datetime import UTC
from hashlib import sha256
from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select

from cwp.calendar import HistoricalDate
from cwp.models import (
    Approved,
    Audit,
    Category,
    Citation,
    Claim,
    Country,
    Event,
    EventCitation,
    Participant,
    Revision,
    Season,
    Source,
)


class Fact(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_min_length=1)
    key: str = Field(pattern=r"^[a-z0-9-]+$")
    title: str
    countries: list[str] = Field(min_length=1)
    effective: str = Field(pattern=r"^\d{4}(-\d\d(-\d\d)?)?$")
    category: str
    status: Literal[
        "proposed",
        "announced",
        "negotiating",
        "agreed",
        "signed",
        "ratified",
        "implemented",
        "rejected",
        "cancelled",
        "superseded",
        "disputed",
        "unconfirmed",
    ]
    significance: int = Field(ge=1, le=5)
    statement: str

    @property
    def historical(self):
        return HistoricalDate(
            **dict(zip(("year", "month", "day"), map(int, self.effective.split("-")), strict=False))
        )

    @model_validator(mode="after")
    def valid(self):
        _ = self.historical
        if len(set(self.countries)) != len(self.countries):
            raise ValueError("Repeated participant")
        return self


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid", str_min_length=1, str_strip_whitespace=True)
    demo: Literal[True]
    visibility: Literal["public"]
    platform: Literal["reddit", "discord"]
    location: str
    external: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    author: str
    published: AwareDatetime
    body: str
    fact: Fact


class Extractor(Protocol):
    name: str
    version: str

    def extract(self, sample: Sample) -> Fact: ...


class AnnotatedDemo:
    name = "local-annotated-demo"
    version = "v1"

    def extract(self, sample):
        return sample.fact


def lookup(s, model, sid, **fields):
    return s.scalar(select(model).filter_by(season_id=sid, **fields))


def ensure(s, model, sid, **fields):
    obj = lookup(s, model, sid, **fields)
    if obj is None:
        obj = model(season_id=sid, **fields)
        s.add(obj)
        s.flush()
    return obj


def ingest(s, sid, sample: Sample):
    allowed = lookup(
        s, Approved, sid, platform=sample.platform, location=sample.location, enabled=True
    )
    if not allowed:
        raise PermissionError("Source outside approved public locations")
    published = sample.published.astimezone(UTC).isoformat()
    src = lookup(s, Source, sid, platform=sample.platform, external=sample.external)
    if not src:
        src = ensure(
            s,
            Source,
            sid,
            approved_id=allowed.id,
            platform=sample.platform,
            external=sample.external,
            author=sample.author,
            published=published,
            availability="available",
        )
    if (src.approved_id, src.author, src.published, src.availability) != (
        allowed.id,
        sample.author,
        published,
        "available",
    ):
        raise ValueError("Cannot replace source identity or restore withdrawn material")
    digest = sha256(sample.model_dump_json().encode()).hexdigest()
    prev = s.scalar(select(Revision).filter_by(source_id=src.id).order_by(Revision.version.desc()))
    if prev and prev.digest == digest:
        return prev
    return ensure(
        s,
        Revision,
        sid,
        source_id=src.id,
        version=prev.version + 1 if prev else 1,
        payload=sample.model_dump(mode="json"),
        digest=digest,
    )


def active(sid):
    newest = (
        select(func.max(Revision.version))
        .where(Revision.source_id == Source.id)
        .correlate(Source)
        .scalar_subquery()
    )
    return (
        select(Revision, Source, Approved)
        .select_from(Revision)
        .join(Source, Revision.source_id == Source.id)
        .join(Approved, Source.approved_id == Approved.id)
        .where(
            Source.season_id == sid,
            Source.availability == "available",
            Approved.enabled.is_(True),
            Revision.version == newest,
        )
    )


DEFAULT_PROVIDER = AnnotatedDemo()


def process(s, sid, regions, provider: Extractor = DEFAULT_PROVIDER):
    pending = active(sid).where(
        ~select(Citation.id).where(Citation.revision_id == Revision.id).exists()
    )
    count = 0
    for revision, _, _ in s.execute(pending).all():
        sample = Sample.model_validate(revision.payload)
        fact = Fact.model_validate(provider.extract(sample).model_dump())
        if fact.statement not in sample.body:
            raise ValueError("Claim has no verbatim evidence")
        start = s.get(Season, sid).divergence.isoformat()
        if fact.effective < start[: len(fact.effective)]:
            raise ValueError("Before season divergence")
        event = ensure(s, Event, sid, key=fact.key)
        cat = ensure(s, Category, sid, name=fact.category)
        claim = Claim(
            season_id=sid,
            event_id=event.id,
            category_id=cat.id,
            precision=fact.historical.precision,
            provider=provider.name,
            prompt=provider.version,
            **fact.model_dump(exclude={"countries", "key", "category"}),
        )
        s.add(claim)
        s.flush()
        for i, name in enumerate(fact.countries):
            country = lookup(s, Country, sid, key=name)
            if country is None:
                raise ValueError(f"Unknown country: {name}")
            s.add(
                Participant(
                    season_id=sid,
                    claim_id=claim.id,
                    country_id=country.id,
                    region=regions[name],
                    role="additional" if i else "primary",
                )
            )
        s.add(
            Citation(
                season_id=sid,
                claim_id=claim.id,
                revision_id=revision.id,
                excerpt=fact.statement,
                assessment="unreviewed",
            )
        )
        s.add(EventCitation(season_id=sid, event_id=event.id, revision_id=revision.id))
        count += 1
    s.flush()
    return count


def withdraw(s, sid, platform, external, reason):
    src = lookup(s, Source, sid, platform=platform, external=external)
    if not src or reason not in {"excluded", "deleted", "restricted", "unavailable"}:
        raise ValueError("Invalid withdrawal")
    src.availability = reason
    s.add(
        Audit(
            season_id=sid,
            action="source.withdraw",
            actor="demo",
            details={"source": src.id, "reason": reason},
        )
    )
    s.flush()


def resolve(s, sid, revision_id):
    row = s.execute(active(sid).where(Revision.id == revision_id)).one_or_none()
    citation = lookup(s, Citation, sid, revision_id=revision_id)
    if not row or not citation:
        raise ValueError("Unknown, unavailable or superseded evidence")
    claim = s.get(Claim, citation.claim_id)
    if (
        citation.excerpt != claim.statement
        or citation.excerpt not in row[0].payload["body"]
        or not lookup(s, EventCitation, sid, revision_id=revision_id, event_id=claim.event_id)
    ):
        raise ValueError("Unsupported claim")
    return row
