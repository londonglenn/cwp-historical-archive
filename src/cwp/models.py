"""Season-scoped tables. Composite keys reject links into a different season."""

from datetime import UTC, datetime
from typing import ClassVar
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, declared_attr


class Base(DeclarativeBase):
    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))


def field(kind=String):
    return Column(kind, nullable=False)


class Season(Base):
    __tablename__ = "seasons"
    name = Column(String, unique=True, nullable=False)
    divergence = field(Date)


class Scoped(Base):
    __abstract__ = True
    season_id = Column(String(36), ForeignKey("seasons.id"), nullable=False, index=True)
    links: ClassVar[dict[str, str]] = {}
    unique = ()
    checks = ()

    @declared_attr.directive
    def __table_args__(cls):
        return (
            UniqueConstraint("season_id", "id"),
            *(
                ForeignKeyConstraint(["season_id", col], [table + ".season_id", table + ".id"])
                for col, table in cls.links.items()
            ),
            *(UniqueConstraint("season_id", *cols) for cols in cls.unique),
            *(CheckConstraint(expr) for expr in cls.checks),
        )


class Rule(Scoped):
    __tablename__ = "calendar_rules"
    version = field(Integer)
    config = field(JSON)
    unique = (("version",),)


class Entry(Scoped):
    __tablename__ = "calendar_entries"
    rule_id = field(String(36))
    links: ClassVar[dict[str, str]] = {"rule_id": "calendar_rules"}
    real_day = field(Date)
    game_month = field(String(7))
    paused = field(Boolean)
    unique = (("rule_id", "real_day"),)


class Period(Scoped):
    __tablename__ = "reporting_periods"
    year = field(Integer)
    half = field(Integer)
    closed_on = field(Date)
    unique = (("year", "half"),)
    checks = ("half IN (1,2)",)


class Country(Scoped):
    __tablename__ = "countries"
    key = field()
    active = Column(Boolean, default=True, nullable=False)
    unique = (("key",),)


class Player(Scoped):
    __tablename__ = "players"
    display_name = field()


class Identity(Scoped):
    __tablename__ = "platform_identities"
    player_id = field(String(36))
    links: ClassVar[dict[str, str]] = {"player_id": "players"}
    platform = field()
    external_id = field()
    unique = (("platform", "external_id"),)
    checks = ("platform IN ('reddit','discord')",)


class CountryInterval(Scoped):
    __abstract__ = True
    country_id = field(String(36))
    links: ClassVar[dict[str, str]] = {"country_id": "countries"}
    starts = field(Date)
    ends = Column(Date)
    checks = ("ends IS NULL OR ends >= starts",)


class Assignment(CountryInterval):
    __tablename__ = "country_assignments"
    player_id = field(String(36))
    links: ClassVar[dict[str, str]] = {**CountryInterval.links, "player_id": "players"}
    unique = (("country_id", "player_id", "starts"),)


class CountryName(CountryInterval):
    __tablename__ = "country_names"
    name = field()
    alias = Column(Boolean, default=False, nullable=False)
    unique = (("country_id", "name", "starts"),)


class Government(CountryInterval):
    __tablename__ = "country_governments"
    description = field()


class Audit(Scoped):
    __tablename__ = "audit_logs"
    actor = field()
    action = field()
    details = field(JSON)


class Approved(Scoped):
    __tablename__ = "approved_sources"
    platform = field(String)
    location = field(String)
    enabled = field(Boolean)
    priority = field(Integer)
    unique = (
        (
            "platform",
            "location",
        ),
    )
    checks = ("priority BETWEEN 1 AND 6",)


class Source(Scoped):
    __tablename__ = "source_records"
    approved_id = field(String(36))
    platform = field(String)
    external = field(String)
    author = field(String)
    published = field(String)
    availability = field(String)
    links: ClassVar[dict[str, str]] = {"approved_id": "approved_sources"}
    unique = (
        (
            "platform",
            "external",
        ),
    )


class Revision(Scoped):
    __tablename__ = "source_revisions"
    source_id = field(String(36))
    version = field(Integer)
    payload = field(JSON)
    digest = field(String)
    links: ClassVar[dict[str, str]] = {"source_id": "source_records"}
    unique = (
        (
            "source_id",
            "version",
        ),
    )


class Event(Scoped):
    __tablename__ = "historical_events"
    key = field(String)
    unique = (("key",),)


class Category(Scoped):
    __tablename__ = "event_categories"
    name = field(String)
    unique = (("name",),)


class Claim(Scoped):
    __tablename__ = "factual_claims"
    event_id = field(String(36))
    category_id = field(String(36))
    title = field(String)
    effective = field(String)
    precision = field(String)
    status = field(String)
    significance = field(Integer)
    statement = field(String)
    provider = field(String)
    prompt = field(String)
    links: ClassVar[dict[str, str]] = {
        "event_id": "historical_events",
        "category_id": "event_categories",
    }
    checks = ("significance BETWEEN 1 AND 5",)


class Participant(Scoped):
    __tablename__ = "event_participants"
    claim_id = field(String(36))
    country_id = field(String(36))
    role = field(String)
    region = field(String)
    links: ClassVar[dict[str, str]] = {"claim_id": "factual_claims", "country_id": "countries"}
    unique = (
        (
            "claim_id",
            "country_id",
        ),
    )


class Citation(Scoped):
    __tablename__ = "claim_citations"
    claim_id = field(String(36))
    revision_id = field(String(36))
    excerpt = field(String)
    assessment = field(String)
    links: ClassVar[dict[str, str]] = {
        "claim_id": "factual_claims",
        "revision_id": "source_revisions",
    }
    unique = (("revision_id",),)


class EventCitation(Scoped):
    __tablename__ = "event_citations"
    event_id = field(String(36))
    revision_id = field(String(36))
    links: ClassVar[dict[str, str]] = {
        "event_id": "historical_events",
        "revision_id": "source_revisions",
    }
    unique = (
        (
            "event_id",
            "revision_id",
        ),
    )


class Relation(Scoped):
    __tablename__ = "event_relationships"
    origin_id = field(String(36))
    target_id = field(String(36))
    kind = field(String)
    links: ClassVar[dict[str, str]] = {
        "origin_id": "historical_events",
        "target_id": "historical_events",
    }
    unique = (
        (
            "origin_id",
            "target_id",
            "kind",
        ),
    )


class Report(Scoped):
    __tablename__ = "reports"
    period_id = field(String(36))
    scope = field()
    links: ClassVar[dict[str, str]] = {"period_id": "reporting_periods"}
    unique = (("period_id", "scope"),)


class Edition(Scoped):
    __tablename__ = "report_revisions"
    report_id = field(String(36))
    number = field(Integer)
    state = field()
    fingerprint = field()
    links: ClassVar[dict[str, str]] = {"report_id": "reports"}
    unique = (("report_id", "number"),)
    checks = ("state IN ('draft','pending','approved','published','rejected','superseded')",)


class Section(Scoped):
    __tablename__ = "report_sections"
    edition_id = field(String(36))
    position = field(Integer)
    heading = field()
    passages = field(JSON)
    links: ClassVar[dict[str, str]] = {"edition_id": "report_revisions"}
    unique = (("edition_id", "position"),)


class Dependency(Scoped):
    __tablename__ = "report_claims"
    edition_id = field(String(36))
    claim_id = field(String(36))
    revision_id = field(String(36))
    links: ClassVar[dict[str, str]] = {
        "edition_id": "report_revisions",
        "claim_id": "factual_claims",
        "revision_id": "source_revisions",
    }
    unique = (("edition_id", "revision_id"),)


class Decision(Scoped):
    __tablename__ = "approval_records"
    edition_id = field(String(36))
    actor = field()
    result = field()
    note = field()
    links: ClassVar[dict[str, str]] = {"edition_id": "report_revisions"}
    unique = (("edition_id",),)


class Publication(Scoped):
    __tablename__ = "publication_records"
    edition_id = field(String(36))
    destination = field()
    links: ClassVar[dict[str, str]] = {"edition_id": "report_revisions"}
    unique = (("edition_id", "destination"),)


class AIRun(Scoped):
    __tablename__ = "ai_runs"
    provider = field()
    model = field()
    task = field()
    prompt_hash = field()
    cache_key = field()
    dependencies = field(JSON)
    result = field(JSON)
    usage = field(JSON)
    unique = (("cache_key",),)


class EventReview(Scoped):
    __tablename__ = "discord_event_reviews"
    revision_id = field(String(36))
    version = field(Integer)
    state = field()
    candidate = field(JSON)
    links: ClassVar[dict[str, str]] = {"revision_id": "source_revisions"}
    unique = (("revision_id",),)
    checks = ("state IN ('pending','approved','rejected')",)


class DiscordReview(Scoped):
    __tablename__ = "discord_reviews"
    guild = field()
    fingerprint = field()
    state = field()
    articles = field(JSON)
    destination = field()
    unique = (("guild", "fingerprint"),)
    checks = ("state IN ('draft','approved','sending','published')",)


class RedditPost(Scoped):
    __tablename__ = "reddit_inbox"
    guild = field()
    subreddit = field()
    fullname = field()
    posted = field(Integer)
    title = field()
    body = field()
    permalink = field()
    checked = field(Integer)
    unique = (("guild", "subreddit", "fullname"),)


class RedditSync(Scoped):
    __tablename__ = "reddit_sync"
    guild = field()
    subreddit = field()
    cursor = field(Integer)
    last_success = field(Integer)
    gap = field(Boolean)
    unique = (("guild", "subreddit"),)
