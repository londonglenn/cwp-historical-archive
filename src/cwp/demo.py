"""All material in this module and fiction.txt is fictional demonstration data."""

from datetime import date
from pathlib import Path

from cwp.evidence import Sample, ensure, ingest, lookup
from cwp.models import (
    Approved,
    Assignment,
    Country,
    CountryName,
    Government,
    Identity,
    Player,
    Source,
)

REGIONS = {
    country: region
    for region, names in {
        "North America": "Canada,United States",
        "Latin America and the Caribbean": "Cuba,Brazil,Mexico,Argentina",
        "Western Europe": "France,United Kingdom,Italy",
        "Eastern Europe and the Soviet Union": "Soviet Union,Poland",
        "Middle East and North Africa": "Egypt",
        "Sub-Saharan Africa": "Ethiopia",
        "South and Central Asia": "India",
        "East Asia and the Pacific": "Australia,Japan",
    }.items()
    for country in names.split(",")
}


def setup(s, sid):
    for platform, location, priority in [
        ("reddit", "actions", 3),
        ("discord", "conference", 4),
        ("discord", "rulings", 1),
        ("discord", "final", 2),
        ("discord", "news", 5),
        ("reddit", "proposals", 6),
    ]:
        if not lookup(s, Approved, sid, platform=platform, location=location):
            ensure(
                s,
                Approved,
                sid,
                platform=platform,
                location=location,
                priority=priority,
                enabled=True,
            )
    for name in REGIONS:
        country = lookup(s, Country, sid, key=name) or ensure(s, Country, sid, key=name)
        start = date(1949, 1, 1)
        ensure(s, CountryName, sid, country_id=country.id, name=name, starts=start)
        ensure(
            s,
            Government,
            sid,
            country_id=country.id,
            description=f"Demo administration of {name}",
            starts=start,
        )
        player = ensure(s, Player, sid, display_name=f"Delegate of {name}")
        ensure(s, Assignment, sid, player_id=player.id, country_id=country.id, starts=start)
        for platform in ("discord", "reddit"):
            ensure(
                s,
                Identity,
                sid,
                player_id=player.id,
                external_id=player.display_name,
                platform=platform,
            )


def fixtures():
    for i, line in enumerate(
        Path(__file__).with_name("fiction.txt").read_text(encoding="utf8").splitlines(), 1
    ):
        m, participants, category, status, title, text = line.split("|")
        countries = participants.split(",")
        fact = {
            "key": f"evt-{i:03}",
            "title": title,
            "countries": countries,
            "effective": f"1949-{m}",
            "category": category,
            "status": status,
            "statement": text,
            "significance": 5 if category == "conference" else min(4, len(countries) + 1),
        }
        day = 4 + int(m)

        def post(location, hour, details, body, author, day_number, i=i):
            return Sample(
                demo=True,
                visibility="public",
                platform="reddit" if location in {"actions", "proposals"} else "discord",
                location=location,
                external=f"{location}-{i:03}",
                published=f"2026-01-{day_number:02}T{hour}:00:00Z",
                author=author,
                body=body,
                fact=details,
            )

        yield post(
            "proposals" if status in {"proposed", "unconfirmed"} else "actions",
            12,
            fact,
            f"[{category.upper()}] {title}\n\n{text}",
            f"Delegate of {countries[0]}",
            day,
        )
        other = fact.copy()
        location = "final" if status in {"signed", "ratified"} else "conference"
        if i in {1, 12, 24, 37, 52}:
            location = "news"
            other.update(
                status="cancelled",
                statement=f"A correspondent claims the decision on {title} was cancelled.",
            )
        yield post(
            location,
            15,
            other,
            f"@Chair re {title} — " + other["statement"],
            f"Delegate of {countries[-1]}",
            day,
        )
        if status == "proposed" or i in {4, 15, 26, 36, 43, 54}:
            ruling = fact.copy()
            if status == "proposed":
                ruling.update(
                    effective="1949-06",
                    status="rejected",
                    statement=f"The proposal for {title} was rejected.",
                )
            elif i == 4:
                ruling.update(
                    statement="The corrected tally gives the Green List 32 seats.",
                    effective="1949-01-29",
                )
            yield post(
                "rulings",
                20,
                ruling,
                "Public determination: " + ruling["statement"],
                "Demo moderator",
                10,
            )


def seed(s, sid):
    setup(s, sid)
    for sample in fixtures():
        if not lookup(s, Source, sid, platform=sample.platform, external=sample.external):
            ingest(s, sid, sample)
