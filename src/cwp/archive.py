"""Derive views from eligible evidence so withdrawn content disappears immediately."""

from collections import defaultdict

from sqlalchemy import select

from cwp.evidence import active
from cwp.models import Category, Citation, Claim, Country, Event, Participant, Revision


def history(s, sid, until=None):
    groups = defaultdict(list)
    participants = defaultdict(list)
    for cid, name in s.execute(
        select(Participant.claim_id, Country.key)
        .join(Country, Country.id == Participant.country_id)
        .where(Participant.season_id == sid)
    ):
        participants[cid].append(name)
    query = (
        active(sid)
        .join(Citation, Citation.revision_id == Revision.id)
        .join(Claim, Claim.id == Citation.claim_id)
        .join(Event, Event.id == Claim.event_id)
        .join(Category, Category.id == Claim.category_id)
        .add_columns(Claim, Event.key, Category.name, Citation)
    )
    for rev, src, location, claim, key, category, cite in s.execute(query):
        if until and (len(claim.effective) < len(until) or claim.effective[: len(until)] > until):
            continue
        if claim.statement != cite.excerpt or cite.excerpt not in rev.payload["body"]:
            raise ValueError("Invalid evidence")
        groups[key].append(
            {
                "date": claim.effective,
                "title": claim.title,
                "status": claim.status,
                "category": category,
                "countries": sorted(participants[claim.id]),
                "text": claim.statement,
                "significance": claim.significance,
                "source": f"{src.platform}/{src.external}",
                "version": rev.version,
                "priority": location.priority,
                "revision": rev.id,
                "assessment": cite.assessment,
            }
        )
    for key, rows in sorted(groups.items()):
        rows.sort(key=lambda x: (x["date"], -x["priority"], x["source"]))
        best = rows[-1]
        same = [r for r in rows if r["date"] == best["date"]]
        conflict = len({(r["status"], r["text"]) for r in same}) > 1
        # A ruling on a more precise day can correct an earlier monthly account.
        corrected = best["priority"] == 1 and any(
            r["text"] != best["text"] and r["date"][:7] == best["date"][:7] for r in rows
        )
        verification = (
            "disputed"
            if conflict
            else "moderator ruling"
            if best["priority"] == 1
            else "unverified"
            if best["status"] == "unconfirmed"
            else "recorded"
        )
        if conflict:
            best = {**best, "status": "disputed", "text": "Conflicting evidence requires review."}
        yield dict(**best, key=key, verification=verification, corrected=corrected, evidence=rows)


def search(
    s,
    sid,
    *,
    countries=(),
    month=None,
    status=None,
    category=None,
    verification=None,
    until=None,
    key=None,
):
    for event in history(s, sid, until):
        if not set(countries or ()).issubset(event["countries"]):
            continue
        if month and not event["date"].startswith(month):
            continue
        if all(
            not value or event[field] == value
            for field, value in (
                ("key", key),
                ("category", category),
                ("verification", verification),
                ("status", status),
            )
        ):
            yield event
