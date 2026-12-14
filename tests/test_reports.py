from datetime import date

import pytest
from pypdf import PdfReader
from sqlalchemy import func, select

from cwp.cli import initialize
from cwp.db import sessions
from cwp.demo import REGIONS, seed
from cwp.evidence import lookup, process, withdraw
from cwp.export import export
from cwp.models import Edition, Period, Publication, Report, Season, Section
from cwp.reports import EMPTY, content, editions, moderate, schedule

DAY = date(2026, 1, 12)


@pytest.fixture
def archive(engine):
    initialize(engine, DAY)
    with sessions(engine).begin() as s:
        sid = s.scalar(select(Season.id))
        seed(s, sid)
        process(s, sid, REGIONS)
        schedule(s, sid, DAY)
        yield s, sid


def test_schedule(archive, tmp_path):
    s, sid = archive
    schedule(s, sid, DAY)
    assert s.scalar(select(func.count(Edition.id))) == 18
    world = lookup(s, Report, sid, scope="world")
    ed = editions(s, world)[0]
    assert len(content(s, ed)["Chronology"]) == 54
    assert moderate(s, world, "regenerate", "test", 1).id == ed.id
    for scope in ("world", "Canada", "newspaper"):
        report = lookup(s, Report, sid, scope=scope)
        path = export(s, report, editions(s, report)[0], tmp_path)
        pdf = PdfReader(path)
        assert pdf.pages[0].get("/Annots")
        assert "Source bibliography" in "".join(p.extract_text() for p in pdf.pages)
        md = path.with_suffix(".md").read_text(encoding="utf8")
        assert "Maple accord" not in md and "Scholarship claim" not in md
        assert "(#ref1)" in md


def test_review(archive):
    s, sid = archive
    report = lookup(s, Report, sid, scope="Canada")

    def act(action, n, **kwargs):
        return moderate(s, report, action, "tester", n, **kwargs)

    with pytest.raises(ValueError):
        act("publish", 1)
    act("submit", 1)
    original = act("approve", 1)
    section = "Economic developments"
    new = act(
        "edit", 1, heading=section, key="evt-021", text="Ottawa announced a manufacturing program."
    )
    assert new.state == "draft" and new.number == 2
    assert "$250" in content(s, original)[section][0]["text"]
    with pytest.raises(ValueError):
        act("publish", 2)
    act("submit", 2)
    act("reject", 2, note="Restore original")
    act("regenerate", 2, heading=section)
    act("submit", 3)
    act("approve", 3)
    act("publish", 3)
    with pytest.raises(ValueError):
        act("publish", 3)
    assert s.scalar(select(func.count(Publication.id))) == 1


def test_withdrawal(archive):
    s, sid = archive
    report = lookup(s, Report, sid, scope="Canada")
    moderate(s, report, "submit", "test", 1)
    moderate(s, report, "approve", "test", 1)
    withdraw(s, sid, "reddit", "actions-021", "restricted")
    with pytest.raises(ValueError, match="Archive changed"):
        moderate(s, report, "publish", "test", 1)


def test_citation(archive):
    s, sid = archive
    report = lookup(s, Report, sid, scope="Canada")
    section = lookup(s, Section, sid, edition_id=editions(s, report)[0].id, position=0)
    section.passages = [{"text": "Fabrication", "ref": "bogus", "key": "bad"}]
    with pytest.raises(ValueError, match="citation"):
        moderate(s, report, "submit", "test", 1)


def test_cutoff_and_empty(engine, tmp_path):
    day = date(2026, 1, 19)
    initialize(engine, day)
    with sessions(engine).begin() as s:
        sid = s.scalar(select(Season.id))
        seed(s, sid)
        process(s, sid, REGIONS)
        schedule(s, sid, date(2026, 1, 11))
        assert not s.scalar(select(Report))
        schedule(s, sid, day)
        assert s.scalar(select(func.count(Report.id))) == 36
        p = lookup(s, Period, sid, year=1949, half=2)
        report = lookup(s, Report, sid, period_id=p.id, scope="Canada")
        path = export(s, report, editions(s, report)[0], tmp_path)
        assert EMPTY in path.with_suffix(".md").read_text(encoding="utf8")
