# CWP Historical Archive

A local prototype for ColdWarPowers, an alternate-history community. Milestone 1
provides a season calendar and a read-only FastAPI site. Source ingestion, reports
and moderation are planned. No external platform or AI service is connected.

## Start on Windows

Install Python 3.12+ with the Windows launcher and pip, or install uv. From
PowerShell in the repository root run

```powershell
.\Start-Demo.ps1
```

The first run needs package downloads. The script uses uv or installs a copy in
`.venv-tools`, syncs the locked environment, migrates SQLite and starts Uvicorn.
Open [Overview](http://127.0.0.1:8000/) and [Calendar](http://127.0.0.1:8000/calendar).
Stop with Ctrl+C. If local script execution is restricted, use the uv commands below.

## Development

Run from the repository root with uv on PATH. On Windows you can substitute
`.\.venv-tools\bin\uv.exe` for uv after bootstrapping.

```sh
uv sync --locked
uv run cwp init
uv run cwp serve
```

Serve also initializes the database. The default file is
`data/demo/archive.sqlite3`. Use only a dedicated demo database because startup
applies pending migrations and inserts demonstration data. Copy `.env.example`
to `.env` for overrides. No secrets are needed.

## Walkthrough

The clock is fixed at January 12, 2026. January 5 maps to January 1949.
The Saturday entry reaches June, Sunday stays in June, and Monday starts
July and H2. Set CWP_DEMO_DAY to 2026-01-19 and restart to see January 1950.
Moving the clock back changes the view and preserves recorded history.

## Checks

```sh
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run alembic check
```

Run the schema check after initialization. Tests use independent temporary SQLite files.
See [architecture](ARCHITECTURE.md), [schema](DATA_MODEL.md) and [roadmap](ROADMAP.md).
