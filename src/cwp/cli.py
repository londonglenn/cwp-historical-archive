import argparse
from datetime import date
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import delete, select

from cwp.archive import search
from cwp.calendar import Calendar, configure, latest, record
from cwp.config import Settings
from cwp.db import connect, sessions
from cwp.demo import REGIONS, seed
from cwp.evidence import Sample, active, ingest, lookup, process, resolve
from cwp.models import Approved, Base, Country, Season


def initialize(engine, day):
    with sessions(engine).begin() as s:
        name = "ColdWarPowers · 1949"
        season = s.scalar(select(Season).filter_by(name=name))
        if not season:
            season = Season(name=name, divergence=date(1949, 1, 1))
            s.add(season)
            s.flush()
        rule = latest(s, season.id) or configure(
            s,
            season,
            Calendar(reference=date(2026, 1, 5), month="1949-01"),
            "demo",
            "Initial season",
        )
        record(s, rule, day)


def reset(s, sid, url):
    path = Path("data/demo/archive.sqlite3")
    if (
        url != "sqlite:///data/demo/archive.sqlite3"
        or path.resolve() != Path.cwd() / path
        or not lookup(s, Approved, sid, platform="reddit", location="actions")
    ):
        raise ValueError("Reset is limited to the initialized local demo")
    for table in reversed(Base.metadata.sorted_tables):
        if "season_id" in table.c and table.name not in {
            "calendar_rules",
            "calendar_entries",
            "reporting_periods",
            "audit_logs",
        }:
            s.execute(delete(table).where(table.c.season_id == sid))


def run(s, sid, args, url):
    action = args.action
    if action == "reset":
        reset(s, sid, url)
    if action in {"demo", "reset", "seed"}:
        seed(s, sid)
    if action == "import":
        if not args.file:
            raise ValueError("Supply --file with a JSON array of synthetic samples")
        from pydantic import TypeAdapter

        for sample in TypeAdapter(list[Sample]).validate_json(Path(args.file).read_bytes()):
            ingest(s, sid, sample)
    if action in {"demo", "reset", "process"}:
        process(s, sid, REGIONS)
    print("FICTIONAL DEMO | local annotated fixtures | Discord offline")
    if action == "source":
        if not args.revision:
            raise ValueError("Supply --revision from event evidence")
        rev, src, approved = resolve(s, sid, args.revision)
        print(
            f"{src.platform}/{approved.location}/{src.external} v{rev.version} | {src.author} | {src.published}"
        )
        print(rev.payload["body"])
        return
    rows = list(
        search(
            s,
            sid,
            countries=args.country,
            month=args.month,
            status=args.status,
            category=args.category,
            until=args.until,
            key=args.key,
            verification=args.verification,
        )
    )
    if action in {"search", "event"}:
        if action == "event" and not args.key:
            raise ValueError("Supply --key evt-004")
        for row in rows:
            state = "disputed" if row["verification"] == "disputed" else row["status"]
            print(
                row["key"],
                row["date"],
                row["title"],
                "|",
                state,
                "|",
                row["verification"],
                "|",
                ", ".join(row["countries"]),
            )
            if action == "event":
                for item in row["evidence"]:
                    print(
                        " ",
                        item["date"],
                        item["status"],
                        item["text"],
                        item["source"],
                        "v",
                        item["version"],
                        item["revision"],
                        item["assessment"],
                    )
        print(len(rows), "matches")
    else:
        print(
            len(list(s.scalars(select(Country).filter_by(season_id=sid)))),
            "countries |",
            len(s.execute(active(sid)).all()),
            "sources |",
            len(rows),
            "events |",
            sum(r["verification"] == "disputed" for r in rows),
            "disputes",
        )
        print("Try: cwp search --country Canada   or   cwp event --key evt-004")


def main():
    parser = argparse.ArgumentParser(description="Offline CWP archive")
    parser.add_argument(
        "action",
        nargs="?",
        default="demo",
        choices=["init", "demo", "seed", "import", "process", "search", "event", "source", "reset"],
    )
    parser.add_argument("--country", action="append")
    for option in (
        "key",
        "file",
        "revision",
        "month",
        "status",
        "category",
        "until",
        "verification",
    ):
        parser.add_argument("--" + option)
    args = parser.parse_args()
    settings = Settings()
    command.upgrade(Config("alembic.ini"), "head")
    engine = connect(settings.database_url)
    try:
        initialize(engine, settings.demo_day)
        with sessions(engine).begin() as s:
            sid = s.scalar(select(Season.id).filter_by(name="ColdWarPowers · 1949"))
            run(s, sid, args, settings.database_url)
    except (ValueError, PermissionError) as exc:
        parser.error(str(exc))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
