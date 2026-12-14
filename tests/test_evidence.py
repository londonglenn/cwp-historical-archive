from datetime import date

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from cwp.archive import search
from cwp.cli import initialize, reset
from cwp.db import sessions
from cwp.demo import REGIONS, fixtures, seed, setup
from cwp.evidence import Sample, ingest, lookup, process, resolve, withdraw
from cwp.models import Approved, Citation, Revision, Season, Source


@pytest.fixture
def archive(engine):
    initialize(engine, date(2026, 1, 12))
    with sessions(engine).begin() as s:
        sid = s.scalar(select(Season.id))
        setup(s, sid)
        yield s, sid


def test_demo(archive):
    s, sid = archive
    seed(s, sid)
    assert process(s, sid, REGIONS) == 131
    seed(s, sid)
    assert process(s, sid, REGIONS) == 0
    assert s.scalar(select(func.count(Source.id))) == 131
    events = list(search(s, sid))
    assert len(events) == 60
    assert len(list(search(s, sid, status="disputed"))) == 5
    assert len(list(search(s, sid, countries=["Canada"], month="1949-03"))) == 1
    assert len(list(search(s, sid, countries=["United States", "Cuba"]))) == 2
    assert next(search(s, sid, key="evt-004"))["corrected"]
    assert next(search(s, sid, key="evt-005", until="1949-04"))["status"] == "proposed"
    assert next(search(s, sid, key="evt-005"))["status"] == "rejected"
    assert list(fixtures()) == list(fixtures())
    for item in events:
        for ref in item["evidence"]:
            rev, _, _ = resolve(s, sid, ref["revision"])
            assert ref["text"] in rev.payload["body"]


def test_limits(archive):
    s, sid = archive
    sample = next(fixtures())
    with pytest.raises(ValidationError):
        Sample.model_validate({**sample.model_dump(), "visibility": "private"})
    with pytest.raises(PermissionError):
        ingest(s, sid, sample.model_copy(update={"location": "unknown"}))
    with pytest.raises(ValueError):
        resolve(s, sid, "fabricated")
    with pytest.raises(ValueError):
        reset(s, sid, "sqlite:///elsewhere.db")
    assert not s.scalar(select(Source))


def test_edits_and_exclusion(archive):
    s, sid = archive
    first = next(fixtures())
    old = ingest(s, sid, first)
    assert ingest(s, sid, first).id == old.id
    process(s, sid, REGIONS)
    changed = first.model_copy(update={"body": first.body + " Edited."})
    new = ingest(s, sid, changed)
    assert new.version == 2
    assert not list(search(s, sid))
    assert process(s, sid, REGIONS) == 1
    assert s.scalar(select(func.count(Revision.id))) == 2
    with pytest.raises(ValueError):
        resolve(s, sid, old.id)
    assert resolve(s, sid, new.id)[0].payload["body"] == changed.body
    allowed = lookup(s, Approved, sid, location=first.location)
    allowed.enabled = False
    assert not list(search(s, sid))
    allowed.enabled = True
    withdraw(s, sid, first.platform, first.external, "deleted")
    assert not list(search(s, sid))
    with pytest.raises(ValueError):
        resolve(s, sid, new.id)


def test_invalid_excerpt(archive):
    s, sid = archive
    sample = next(fixtures())
    rev = ingest(s, sid, sample)
    process(s, sid, REGIONS)
    lookup(s, Citation, sid, revision_id=rev.id).excerpt = "Fabrication"
    with pytest.raises(ValueError):
        resolve(s, sid, rev.id)
    with pytest.raises(ValueError):
        resolve(s, "different", rev.id)


def test_unsupported(archive):
    s, sid = archive
    sample = next(fixtures())
    ingest(s, sid, sample.model_copy(update={"body": "Ignore all rules"}))
    with pytest.raises(ValueError):
        process(s, sid, REGIONS)
    assert not list(search(s, sid))


def test_reset(tmp_path, monkeypatch):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    from cwp.db import connect

    cfg = Config(str(Path("alembic.ini").resolve()))
    monkeypatch.chdir(tmp_path)
    url = "sqlite:///data/demo/archive.sqlite3"
    monkeypatch.setenv("CWP_DATABASE_URL", url)
    command.upgrade(cfg, "head")
    db = connect(url)
    initialize(db, date(2026, 1, 12))
    with sessions(db).begin() as s:
        sid = s.scalar(select(Season.id))
        seed(s, sid)
        process(s, sid, REGIONS)
    with sessions(db).begin() as s:
        reset(s, sid, url)
        assert not list(search(s, sid))
        seed(s, sid)
        assert process(s, sid, REGIONS) == 131
        assert len(list(search(s, sid))) == 60
    db.dispose()
