"""Versioned moderator decisions and reversible, suggested relationships."""

import re
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy import func, select

from cwp.extraction import Candidate
from cwp.models import Approved, Audit, EventReview, Revision, Season, Source


@dataclass
class Record:
    row: EventReview
    revision: Revision

    @property
    def key(self):
        return f"{self.row.id[:12]}:{self.row.version}"


def current(s, guild, visible):
    newest = (
        select(func.max(Revision.version))
        .where(Revision.source_id == Source.id)
        .correlate(Source)
        .scalar_subquery()
    )
    return (
        s.query(Revision, EventReview)
        .join(Source, Source.id == Revision.source_id)
        .join(Season, Season.id == Source.season_id)
        .join(Approved, Approved.id == Source.approved_id)
        .outerjoin(EventReview, EventReview.revision_id == Revision.id)
        .filter(
            Season.name == "ColdWarPowers · 1949",
            Source.platform == "discord",
            Source.availability == "unreviewed",
            Approved.platform == "discord",
            Approved.enabled.is_(True),
            Approved.location.in_([f"{guild}/{cid}" for cid in visible]),
            Revision.version == newest,
        )
    )


def audit(s, record, actor, action):
    s.add(
        Audit(
            season_id=record.row.season_id,
            actor=f"discord:{actor}",
            action=f"event-{action}",
            details={
                "key": record.key,
                "revision": record.revision.id,
                "candidate": record.row.candidate,
            },
        )
    )


def save(db, guild, visible, actor, rid, event):
    with db.begin() as s:
        pair = current(s, guild, visible).filter(Revision.id == rid).one_or_none()
        if not pair:
            raise ValueError("Source changed or no longer accessible. Process it again.")
        rev, row = pair
        if not row:
            row = EventReview(
                season_id=rev.season_id,
                revision_id=rid,
                version=1,
                state="pending",
                candidate=event.model_dump(),
            )
            s.add(row)
            s.flush()
            audit(s, Record(row, rev), actor, "proposed")
        return Record(row, rev)


def records(db, guild, visible):
    with db() as s:
        return [
            Record(row, rev)
            for rev, row in current(s, guild, visible)
            .filter(EventReview.id.is_not(None))
            .order_by(EventReview.created_at.desc())
        ]


def normalize_key(key):
    return re.sub(r"[\u200b\ufeff]", "", key).strip().strip("`").strip().casefold()


def find(items, key):
    key = normalize_key(key)
    matches = [r for r in items if r.key == key]
    if len(matches) != 1:
        raise ValueError("Event unavailable or changed. Check /cwp-events for the current ID.")
    return matches[0]


def correct(record, field, value):
    data = Candidate.model_validate(record.row.candidate).model_dump()
    if not value or not value.strip():
        raise ValueError("Supply a replacement value.")
    if field in ("countries", "amounts"):
        data[field] = [x.strip() for x in value.split("|") if x.strip()]
    elif field in ("title", "date", "duration", "effective_date", "status"):
        data[field] = value.strip()
    elif match := re.fullmatch(r"(kind|quote) (\d+)", field or ""):
        i = int(match[2]) - 1
        if not 0 <= i < len(data["evidence"]):
            raise ValueError("Use the evidence number shown on the event.")
        data["evidence"][i][match[1]] = value.strip()
    else:
        raise ValueError(
            "Choose title, countries, amounts, date, duration, effective_date, status, kind 1 or quote 1."
        )
    try:
        candidate = Candidate.model_validate(data)
    except ValidationError:
        raise ValueError("Invalid value. Check the classification or field length.") from None
    if any(item.quote not in record.revision.payload["body"] for item in candidate.evidence):
        raise ValueError("Quotes must match the archived text exactly.")
    return candidate.model_dump()


def decide(db, guild, visible, actor, key, action, field=None, value=None):
    with db.begin() as s:
        pairs = current(s, guild, visible).filter(EventReview.id.is_not(None))
        record = find([Record(row, rev) for rev, row in pairs], key)
        row = record.row
        if row.state != "pending":
            raise ValueError("This event already has a decision.")
        if action == "correct":
            row.candidate = correct(record, field, value)
        elif action in ("approve", "reject"):
            if field or value:
                raise ValueError("Apply corrections separately before deciding.")
            row.state = {"approve": "approved", "reject": "rejected"}[action]
        else:
            raise ValueError("Unknown decision.")
        row.version += 1
        audit(s, record, actor, action)
        return record


def related(record, items):
    def features(r):
        data = r.row.candidate
        text = r.revision.payload["body"].lower()
        tokens = set(re.findall(r"[a-z]{5,}", text)) - {
            "the",
            "about",
            "after",
            "before",
            "shall",
            "their",
            "which",
            "would",
            "million",
            "government",
            "march",
            "april",
            "years",
            "following",
            "other",
            "these",
            "between",
        }
        if tokens.intersection({"nickel", "mining", "mineral", "minerals"}):
            tokens.add("mining")
        return {c.casefold() for c in data["countries"]}, tokens

    countries, terms = features(record)
    results = []
    for other in items:
        if other.key == record.key or other.row.state == "rejected":
            continue
        participants, words = features(other)
        overlap = countries & participants
        shared = terms & words
        if overlap and (len(shared) >= 2 or "mining" in shared or len(overlap) >= 2 and shared):
            results.append((len(shared) + len(overlap), other, sorted(shared)[:3]))
    return sorted(results, key=lambda x: -x[0])[:4]
