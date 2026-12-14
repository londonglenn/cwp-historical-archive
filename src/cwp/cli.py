import argparse
from datetime import date

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from cwp.calendar import Calendar, configure, latest, record
from cwp.config import Settings
from cwp.db import connect, sessions
from cwp.models import Season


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["init", "serve"])
    action = parser.parse_args().action
    settings = Settings()
    command.upgrade(Config("alembic.ini"), "head")
    engine = connect(settings.database_url)
    initialize(engine, settings.demo_day)
    engine.dispose()
    if action == "serve":
        import uvicorn

        from cwp.main import create_app

        uvicorn.run(create_app(), host="127.0.0.1", port=settings.port)


if __name__ == "__main__":
    main()
