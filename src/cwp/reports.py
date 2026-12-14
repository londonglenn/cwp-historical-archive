"""Deterministic, evidence-bound draft composition and local moderation."""

import json
from copy import deepcopy
from datetime import datetime
from hashlib import sha256

from sqlalchemy import select

from cwp.archive import history
from cwp.calendar import Calendar, latest, period
from cwp.demo import REGIONS
from cwp.evidence import ensure, lookup, resolve
from cwp.models import (
    Audit,
    Citation,
    Country,
    Decision,
    Dependency,
    Edition,
    Period,
    Publication,
    Report,
    Section,
)

ECON = {"economics", "trade", "industrial", "infrastructure"}
EMPTY = "No verified developments were recorded for this country during the reporting period."


def eligible(s, sid, p, scope):
    end = f"{p.year:04}-{6 * p.half:02}"
    start = f"{p.year:04}-{6 * p.half - 5:02}"
    rows = []
    for row in history(s, sid, end):
        if row["date"] < start or row["status"] in {"unconfirmed", "disputed"}:
            continue
        if scope not in ("world", "newspaper") and scope not in row["countries"]:
            continue
        rows.append(row)
    return sorted(rows, key=lambda r: (r["date"], r["key"]))


def fingerprint(rows):
    return sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def compose(rows, scope):
    sections = {}

    def add(name, items, style="body"):
        passages = []
        for r in items:
            when = datetime.strptime(r["date"][:7], "%Y-%m").strftime("%B")
            if len(r["date"]) == 10:
                when += " " + str(int(r["date"][8:]))
            nations = ", ".join(r["countries"])
            line = f"{nations} · {when}. {r['text']}"
            if style == "timeline":
                line = f"{when}   /   {r['title']} ({r['status']})"
            if style == "press":
                line = f"{nations.upper()}, {when} — {r['text']}"
            passages.append({"key": r["key"], "text": line, "ref": r["revision"]})
        sections[name] = passages

    leads = sorted(rows, key=lambda r: -r["significance"])
    if scope == "newspaper":
        for item in leads[:10]:
            add(item["title"], [item], "press")
        return sections or {"International desk": []}
    add("Executive summary", leads[:3])
    if scope == "world":
        for region in dict.fromkeys(REGIONS.values()):
            add(region, [r for r in rows if region in {REGIONS.get(c) for c in r["countries"]}])
        add("International organizations", [r for r in rows if r["category"] == "organizations"])
        add("Global economic developments", [r for r in rows if r["category"] in ECON])
        add(
            "Major international crises",
            [r for r in rows if r["category"] in {"crisis", "conflict"}],
        )
    else:
        add(
            "Domestic politics",
            [r for r in rows if r["category"] in {"elections", "government", "politics", "social"}],
        )
        add("Economic developments", [r for r in rows if r["category"] in ECON])
        add("Foreign relations", [r for r in rows if len(r["countries"]) > 1])
        add("Defence policy", [r for r in rows if r["category"] == "defence"])
        add(
            "International agreements",
            [
                r
                for r in rows
                if len(r["countries"]) > 1 and r["status"] in {"signed", "agreed", "ratified"}
            ],
        )
        add(
            "Major outstanding issues",
            [r for r in rows if r["status"] in {"proposed", "negotiating"}],
        )
        add("Other developments", [r for r in rows if r["category"] == "science"])
    add("Chronology" if scope == "world" else "Chronological developments", rows, "timeline")
    return sections


def editions(s, report):
    return list(
        s.scalars(select(Edition).filter_by(report_id=report.id).order_by(Edition.number.desc()))
    )


def content(s, edition):
    return {
        x.heading: x.passages
        for x in s.scalars(
            select(Section).filter_by(edition_id=edition.id).order_by(Section.position)
        )
    }


def log(s, edition, actor, action, note=""):
    s.add(
        Audit(
            season_id=edition.season_id,
            action="report." + action,
            actor=actor,
            details={"edition": edition.id, "note": note},
        )
    )
    s.flush()


def save(s, report, rows, sections, actor="scheduler"):
    sid = report.season_id
    previous = editions(s, report)
    old = previous[0] if previous else None
    digest = fingerprint(rows)
    if (
        old
        and old.state != "rejected"
        and old.fingerprint == digest
        and content(s, old) == sections
    ):
        return old
    if old and old.state in {"draft", "pending", "approved"}:
        old.state = "superseded"
    edition = Edition(
        season_id=sid,
        report_id=report.id,
        number=len(previous) + 1,
        state="draft",
        fingerprint=digest,
    )
    s.add(edition)
    s.flush()
    refs = set()
    for i, (title, lines) in enumerate(sections.items()):
        s.add(
            Section(season_id=sid, edition_id=edition.id, position=i, heading=title, passages=lines)
        )
        refs.update(line["ref"] for line in lines)
    for ref in refs:
        cite = lookup(s, Citation, sid, revision_id=ref)
        s.add(
            Dependency(
                season_id=sid, edition_id=edition.id, claim_id=cite.claim_id, revision_id=ref
            )
        )
    log(s, edition, actor, "draft")
    return edition


def closed(s, sid, day):
    cal = Calendar.model_validate(latest(s, sid).config)
    now = period(cal.at(day))
    return [
        p
        for p in s.scalars(
            select(Period).filter_by(season_id=sid).order_by(Period.year, Period.half)
        )
        if (p.year, p.half) < now and p.closed_on <= day
    ]


def schedule(s, sid, day):
    countries = list(
        s.scalars(select(Country.key).filter_by(season_id=sid, active=True).order_by(Country.key))
    )
    for p in closed(s, sid, day):
        rows = eligible(s, sid, p, "world")
        for scope in ["world", "newspaper", *countries]:
            report = ensure(s, Report, sid, period_id=p.id, scope=scope)
            if editions(s, report):
                continue
            subset = [r for r in rows if scope in {"world", "newspaper"} or scope in r["countries"]]
            save(s, report, subset, compose(subset, scope))


def validate(s, edition, rows):
    if fingerprint(rows) != edition.fingerprint:
        raise ValueError("Archive changed. Regenerate the draft before continuing.")
    allowed = {r["revision"]: r["key"] for r in rows}
    refs = set()
    for lines in content(s, edition).values():
        for line in lines:
            if not line["text"].strip() or allowed.get(line["ref"]) != line["key"]:
                raise ValueError("Invalid report citation")
            refs.add(line["ref"])
    dependencies = list(s.scalars(select(Dependency).filter_by(edition_id=edition.id)))
    if refs != {d.revision_id for d in dependencies} or (rows and not refs):
        raise ValueError("Missing report evidence")
    sources = {}
    for dep in dependencies:
        rev, src, _ = resolve(s, edition.season_id, dep.revision_id)
        if lookup(s, Citation, edition.season_id, revision_id=rev.id).claim_id != dep.claim_id:
            raise ValueError("Claim changed")
        sources[rev.id] = (src, rev)
    return sources


def moderate(s, report, action, actor, number, *, note="", heading=None, key=None, text=None):
    versions = editions(s, report)
    if not versions or versions[0].number != number or not actor.strip():
        raise ValueError("Specify the latest revision number and reviewer")
    ed = versions[0]
    sid = report.season_id
    rows = eligible(s, sid, s.get(Period, report.period_id), report.scope)
    if action == "regenerate" and not heading:
        return save(s, report, rows, compose(rows, report.scope), actor)
    if action != "reject":
        validate(s, ed, rows)
    if action in {"edit", "regenerate"}:
        sections = deepcopy(content(s, ed))
        if heading not in sections:
            raise ValueError("Unknown section")
        if action == "edit":
            match = next((line for line in sections[heading] if line["key"] == key), None)
            if not match or not text or not text.strip():
                raise ValueError("Choose an existing cited passage and supply text")
            match["text"] = text.strip()
        else:
            sections[heading] = compose(rows, report.scope)[heading]
        return save(s, report, rows, sections, actor)
    transitions = {
        "submit": ("draft", "pending"),
        "approve": ("pending", "approved"),
        "reject": ("pending", "rejected"),
        "publish": ("approved", "published"),
    }
    before, after = transitions[action]
    if ed.state != before:
        raise ValueError(f"{action} requires {before} status")
    if action in {"approve", "reject"}:
        s.add(Decision(season_id=sid, edition_id=ed.id, actor=actor, result=after, note=note))
    if action == "publish":
        if not lookup(s, Decision, sid, edition_id=ed.id, result="approved"):
            raise ValueError("Missing approval")
        for old in versions:
            if old.state == "published":
                old.state = "superseded"
        s.add(Publication(season_id=sid, edition_id=ed.id, destination="local"))
    ed.state = after
    log(s, ed, actor, action, note)
    return ed
