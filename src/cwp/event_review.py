"""Versioned moderator decisions and reversible, suggested relationships."""

import re
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy import func, select

from cwp.attribution import correction, infer
from cwp.extraction import Candidate, refine
from cwp.models import Approved, Audit, Country, EventReview, Revision, Season, Source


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
            names = [c.key for c in s.query(Country).filter_by(season_id=rev.season_id)]
            speaker = infer(rev.payload, names + event.countries)
            row = EventReview(
                season_id=rev.season_id,
                revision_id=rid,
                version=1,
                state="pending",
                candidate={**event.model_dump(), "speaker": speaker},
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
    if field == "speaker":
        return {**record.row.candidate, "speaker": correction(value.strip())}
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
    return {**record.row.candidate, **candidate.model_dump()}


def decide(db, guild, visible, actor, key, action, field=None, value=None):
    with db.begin() as s:
        pairs = current(s, guild, visible).filter(EventReview.id.is_not(None))
        record = find([Record(row, rev) for rev, row in pairs], key)
        row = record.row
        if row.state != "pending":
            raise ValueError("This event already has a decision.")
        if action == "refine":
            if field or value or row.version != 1:
                raise ValueError(
                    "Refine only untouched pending events. Leave field and value blank."
                )
            updated = refine(
                Candidate.model_validate(row.candidate), record.revision.payload["body"]
            )
            merged = {**row.candidate, **updated.model_dump()}
            if merged == row.candidate:
                return record
            row.candidate = merged
        elif action == "correct":
            row.candidate = correct(record, field, value)
        elif action in ("approve", "reject"):
            if action == "approve" and row.candidate.get("speaker", "").startswith(
                "conflicting evidence"
            ):
                raise ValueError("Correct the speaker before approving conflicting evidence.")
            if field or value:
                raise ValueError("Apply corrections separately before deciding.")
            row.state = {"approve": "approved", "reject": "rejected"}[action]
        else:
            raise ValueError("Unknown decision.")
        row.version += 1
        audit(s, record, actor, action)
        return record


def features(record):
    source = record.revision.payload
    text = source["body"]
    countries = {c.casefold() for c in record.row.candidate["countries"]}
    instruments = set()
    for line in text.splitlines():
        line = line.strip(" *#_[]")
        for match in re.finditer(
            r"\b(?:Treaty|Pact|Agreement|Convention) of [A-Z][\w'-]*(?: [A-Z][\w'-]*){0,3}\b|\b(?:[A-Z][\w'-]* ){2,6}(?:Act|Protocol|Accords)\b",
            line,
        ):
            instruments.add(match[0].casefold())
        if re.fullmatch(r"(?i)(?:treaty|pact|agreement|convention) of [\w '-]+", line):
            instruments.add(line.casefold())
    terms = set(re.findall(r"[a-z]{5,}", text.casefold()))
    terms -= {
        "about",
        "after",
        "before",
        "shall",
        "their",
        "which",
        "would",
        "million",
        "billion",
        "government",
        "march",
        "april",
        "years",
        "following",
        "other",
        "these",
        "between",
        "canada",
        "canadian",
        "cuban",
        "united",
        "states",
        "department",
        "international",
        "ministry",
        "approximately",
        "development",
        "industrial",
        "construction",
        "agreement",
        "economic",
        "trade",
        "investment",
        "financing",
        "capital",
        "partnership",
        "industry",
        "facilities",
        "facility",
        "mineral",
        "processing",
        "station",
        "stations",
        "infrastructure",
        "approved",
        "offered",
        "welcomes",
        "anticipates",
        "export",
        "scheduled",
        "production",
        "additional",
        "expected",
        "employ",
        "signed",
        "first",
        "initiative",
    }
    for country in countries:
        terms.difference_update(country.split())
    return source.get("thread_id"), countries, instruments, terms


def related(record, items):
    thread, countries, names, terms = features(record)
    results = []
    for other in items:
        if other.key == record.key or other.row.state == "rejected":
            continue
        other_thread, participants, instruments, words = features(other)
        overlap = countries & participants
        shared = terms & words
        if thread and thread == other_thread:
            score, reason = 100, ["same forum discussion"]
        elif names & instruments:
            score, reason = 80, sorted(names & instruments)
        elif overlap and (len(shared) >= 2 or len(overlap) >= 2 and shared):
            score, reason = len(shared) + len(overlap), sorted(shared)[:3]
        else:
            continue
        results.append((score, other, reason))
    return sorted(results, key=lambda x: -x[0])[:4]
