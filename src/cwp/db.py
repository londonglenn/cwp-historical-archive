from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from cwp.config import Settings


def connect(url=None):
    uri = make_url(url or Settings().database_url)
    if uri.get_backend_name() == "sqlite" and uri.database:
        Path(uri.database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(uri)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def enforce_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

    return engine


def sessions(engine):
    return sessionmaker(engine, expire_on_commit=False)
