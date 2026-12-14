from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from cwp.calendar import Calendar, bounds, latest, period
from cwp.config import Settings
from cwp.db import connect, sessions
from cwp.models import Entry, Season

templates = Jinja2Templates(directory=Path(__file__).parent / "web/templates")


def create_app(engine=None, settings=None):
    settings = settings or Settings()
    db = sessions(engine or connect(settings.database_url))
    app = FastAPI(title="CWP Historical Archive", docs_url=None, redoc_url=None)

    @app.get("/")
    @app.get("/calendar")
    def overview(request: Request, season: str | None = None):
        with db() as s:
            seasons = list(s.scalars(select(Season).order_by(Season.name)))
            active = s.get(Season, season) if season else next(iter(seasons), None)
            if not active:
                raise HTTPException(404, "Season unavailable")
            rule = latest(s, active.id)
            if not rule:
                raise HTTPException(404, "Calendar unavailable")
            cal = Calendar.model_validate(rule.config)
            day = settings.demo_day
            if day < cal.reference:
                raise HTTPException(422, "Demo day precedes calendar reference")
            month = cal.at(day)
            year, half = period(month)
            entries = list(
                s.scalars(
                    select(Entry)
                    .where(Entry.rule_id == rule.id, Entry.real_day <= day)
                    .order_by(Entry.real_day.desc())
                    .limit(14)
                )
            )
            return templates.TemplateResponse(
                request=request,
                name="overview.html",
                context={
                    "seasons": seasons,
                    "active": active,
                    "cal": cal,
                    "day": day,
                    "month": month,
                    "year": year,
                    "half": half,
                    "span": bounds(year, half),
                    "entries": entries,
                    "rule": rule,
                    "full": request.url.path == "/calendar",
                },
            )

    return app
