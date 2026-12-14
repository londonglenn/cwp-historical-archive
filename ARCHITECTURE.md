# Architecture

A single Python package owns the application. The CLI applies Alembic migrations,
then seeds the demo in a transaction. FastAPI reads season data through request-local
SQLAlchemy sessions. Jinja templates render HTML without remote resources.
The server binds to loopback and currently has no authentication.

## Calendar rules

A reference day anchors a known month. Each subsequent active local day advances one
month. Monday is weekday 0, Sunday is 6. A manual mapping overrides even a paused day
and anchors subsequent progression. Use Calendar.local_day for aware timestamps.
Dates before the reference are outside the mapping. HistoricalDate represents
retroactive evidence separately and preserves missing month or day.

Call configure inside a session transaction with the season, validated Calendar,
actor and reason. Then call record with the returned rule and local end date.
Changed configurations append versions with audit metadata. Replaying a version
reuses existing entries. Forward jumps close each half crossed. A backward
correction retains earlier closure records as history. Future scheduling must
recheck the active mapping and flag affected editions before publication.

## Boundaries

SQLite enables foreign keys on every connection. The database adapter also accepts
PostgreSQL URLs using postgresql+psycopg. PostgreSQL requires integration testing
before deployment. Only local synthetic data belongs in this build. Future ingestion
must deny unapproved sources by default. Extraction, reporting and publication
will be separate services with revision-specific evidence and approval.
