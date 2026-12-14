import argparse
from datetime import date
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import delete, select

from cwp.ai import draft, extract
from cwp.archive import search
from cwp.calendar import Calendar, configure, latest, record
from cwp.config import Settings
from cwp.db import connect, sessions
from cwp.demo import REGIONS, seed
from cwp.evidence import Sample, active, ingest, lookup, process, resolve
from cwp.export import export
from cwp.models import Approved, Base, Country, Report, Season
from cwp.providers import configured
from cwp.reports import closed, content, editions, moderate, schedule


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


def report_command(s, sid, args, day):
    periods = closed(s, sid, day)
    if not periods:
        raise ValueError("No completed reporting periods")
    label = args.period or f"{periods[-1].year}-H{periods[-1].half}"
    p = next((p for p in periods if f"{p.year}-H{p.half}" == label), None)
    if not p:
        raise ValueError("Select a completed period such as 1949-H1")
    reports = list(
        s.scalars(select(Report).filter_by(season_id=sid, period_id=p.id).order_by(Report.scope))
    )
    if args.action == "export" and args.scope == "all":
        if args.number is not None:
            raise ValueError("Bulk export uses the latest revisions")
        for report in reports:
            print(export(s, report, editions(s, report)[0]))
        return
    if args.action == "reports":
        for report in reports:
            for ed in editions(s, report):
                print(label, report.scope, "r" + str(ed.number), ed.state)
        return
    report = next((r for r in reports if r.scope == args.scope), None)
    if not report:
        raise ValueError("Unknown scope. Run demo then reports")
    versions = editions(s, report)
    if args.action == "ai-draft":
        ed = draft(s, report, args.number, configured(Settings()), args.section)
    elif args.action in ("export", "review"):
        ed = next((e for e in versions if args.number is None or e.number == args.number), None)
        if not ed:
            raise ValueError("Unknown revision")
        if args.action == "export":
            print(export(s, report, ed))
        else:
            from cwp.reports import eligible, validate

            validate(s, ed, eligible(s, sid, p, report.scope))
            for heading, lines in content(s, ed).items():
                print(heading)
                for line in lines:
                    print(line["key"], line["text"], line["ref"])
    else:
        ed = moderate(
            s,
            report,
            args.action,
            args.actor,
            args.number,
            note=args.note,
            heading=args.section,
            key=args.key,
            text=args.text,
        )
    print(label, report.scope, "r" + str(ed.number), ed.state)


REPORT_ACTIONS = (
    "ai-draft",
    "reports",
    "review",
    "export",
    "submit",
    "approve",
    "reject",
    "publish",
    "regenerate",
    "edit",
)


def run(s, sid, args, url):
    action = args.action
    if action == "ai-extract":
        if not args.revision:
            raise ValueError("Supply --revision from event evidence")
        print(extract(s, sid, configured(Settings()), args.revision).model_dump_json(indent=2))
        return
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
    if action in {"demo", "reset", "process", "schedule"}:
        process(s, sid, REGIONS)
        schedule(s, sid, Settings().demo_day)
    print("FICTIONAL DEMO | local annotated fixtures | Discord offline")
    if action in REPORT_ACTIONS:
        return report_command(s, sid, args, Settings().demo_day)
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
        choices=[
            "init",
            "demo",
            "seed",
            "import",
            "process",
            "search",
            "event",
            "source",
            "reset",
            "schedule",
            "ai-status",
            "ai-extract",
            *REPORT_ACTIONS,
        ],
    )
    parser.add_argument("--country", action="append")
    parser.add_argument("--scope", default="world")
    parser.add_argument("--period")
    parser.add_argument("--number", type=int)
    parser.add_argument("--actor", default="demo-moderator")
    parser.add_argument("--note", default="")
    parser.add_argument("--section")
    parser.add_argument("--text")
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
    if args.action == "ai-status":
        print("Selected:", settings.ai_provider)
        try:
            provider = configured(settings)
            print("Configured:", provider.model, "(no connection attempted)")
        except ValueError as exc:
            print(exc)
        return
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
