import asyncio
from datetime import date, datetime

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError

from cwp.calendar import Calendar, HistoricalDate, bounds, configure, period, record
from cwp.cli import initialize
from cwp.config import Settings
from cwp.db import connect, sessions
from cwp.main import create_app
from cwp.models import Assignment, Audit, Country, Entry, Period, Player, Rule, Season


def jan(d):
    return date(2026, 1, d)


def calendar(**kw):
    return Calendar(reference=jan(5), month="1949-01", **kw)


@pytest.mark.parametrize(
    "day,expected",
    [
        (5, "1949-01"),
        (10, "1949-06"),
        (11, "1949-06"),
        (12, "1949-07"),
        (17, "1949-12"),
        (18, "1949-12"),
        (19, "1950-01"),
    ],
)
def test_progression(day, expected):
    assert calendar().at(jan(day)) == expected


def test_pause_and_correction():
    cal = calendar(pauses={jan(6), jan(11)}, corrections={jan(12): "1949-03"})
    assert cal.at(jan(11)) == "1949-05"
    assert cal.at(jan(13)) == "1949-04"
    assert calendar(weekdays={0}).at(jan(11)) == "1949-07"
    assert cal.local_day(datetime.fromisoformat("2026-01-12T04:00:00+00:00")) == jan(11)
    with pytest.raises(ValueError):
        cal.at(jan(4))
    with pytest.raises(ValueError):
        calendar(timezone="Nowhere/Invalid")


def test_precision():
    assert HistoricalDate(year=1949).half is None
    assert HistoricalDate(year=1949, month=6).precision == "month"
    assert HistoricalDate(year=1949, month=7, day=1).half == 2
    with pytest.raises(ValueError):
        HistoricalDate(year=1949, month=2, day=29)
    assert period("1949-06") == (1949, 1)
    assert bounds(1949, 1)[1] == date(1949, 6, 30)
    assert bounds(1949, 2) == (date(1949, 7, 1), date(1949, 12, 31))


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = "sqlite:///" + (tmp_path / "test.db").as_posix()
    monkeypatch.setenv("CWP_DATABASE_URL", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    db = connect(url)
    yield db
    db.dispose()
    command.downgrade(cfg, "base")
    assert "seasons" not in inspect(db).get_table_names()
    db.dispose()


def test_replay(engine):
    initialize(engine, jan(11))
    with sessions(engine)() as s:
        assert s.scalar(select(Period)) is None
    for _ in range(2):
        initialize(engine, jan(19))
    with sessions(engine).begin() as s:
        assert s.scalar(select(func.count(Entry.id))) == 15
        assert set(s.scalars(select(Period.closed_on))) == {jan(12), jan(19)}
        season = s.scalar(select(Season))
        rule = configure(
            s,
            season,
            calendar(corrections={jan(13): "1949-07"}),
            "reviewer",
            "One month adjustment",
        )
        record(s, rule, jan(19))
        assert s.scalar(select(func.count(Rule.id))) == 2
        assert s.scalar(select(func.count(Audit.id))) == 2
        assert s.scalar(select(func.count(Entry.id))) == 30
        assert s.scalar(select(func.count(Period.id))) == 2


def test_isolation(engine):
    initialize(engine, jan(12))
    with sessions(engine).begin() as s:
        a = s.scalar(select(Season))
        b = Season(name="Second", divergence=date(1960, 1, 1))
        s.add(b)
        s.flush()
        rule = configure(s, b, Calendar(reference=jan(5), month="1960-01"), "demo", "Second season")
        record(s, rule, jan(12))
        assert s.scalar(select(func.count(Period.id))) == 2
        player = Player(season_id=a.id, display_name="Demo")
        country = Country(season_id=b.id, key="sample")
        s.add_all([player, country])
        s.flush()
        with pytest.raises(IntegrityError), s.begin_nested():
            s.add(
                Assignment(
                    season_id=a.id, player_id=player.id, country_id=country.id, starts=a.divergence
                )
            )
            s.flush()


def test_web(engine):
    initialize(engine, jan(12))

    async def check():
        app = create_app(engine, Settings(demo_day=jan(12)))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            home = await client.get("/")
            assert "July 1949" in home.text and "H2 reporting" in home.text
            assert home.text.count("<tr>") == 5
            view = await client.get("/calendar")
            assert "Paused" in view.text and view.text.count("<tr>") == 9
            assert (await client.get("/?season=missing")).status_code == 404

    asyncio.run(check())
