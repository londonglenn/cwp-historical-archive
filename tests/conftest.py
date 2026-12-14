import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from cwp.db import connect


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
