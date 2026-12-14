# CWP Historical Archive

A Discord-first historical archive for ColdWarPowers. Milestone 2 is an offline
command-line demo of the bot's memory. It runs without a website, Discord token,
live collection or paid AI. All examples are fictional.

## Windows walkthrough

Install Python 3.12+ with pip and the Windows launcher, or install uv.
In PowerShell at the repository root run

```powershell
.\Start-Demo.ps1
.\Start-Demo.ps1 search --country Canada --month 1949-03
.\Start-Demo.ps1 search --country "United States" --country Cuba
.\Start-Demo.ps1 search --status disputed
.\Start-Demo.ps1 event --key evt-004
```

The first run downloads dependencies. The script uses uv or bootstraps it in
`.venv-tools`, installs locked dependencies and runs one command. The default
command loads 16 countries, 60 events and 131 sources. Repeating it preserves
edits. The process exits after printing results.

In the assembly ballot example, compare the initial 31 seats with the moderator's
correction to 32. Copy a revision UUID from the event and run
`.\Start-Demo.ps1 source --revision UUID` to read its evidence.

Compare `.\Start-Demo.ps1 event --key evt-005 --until 1949-04` with
`.\Start-Demo.ps1 event --key evt-005`. The proposal was rejected in June.
Use YYYY-MM for month filters. Search matches the latest eligible state through
the cutoff, and event detail includes earlier evidence.

Run `.\Start-Demo.ps1 reset` to replace the default demonstration season's
countries, players and evidence with fresh fixtures. This discards custom sample
imports and changes revision IDs. Calendar and audit records remain.

## Development

From the root with uv on PATH, use the following commands. On Windows after
bootstrap, substitute `.\.venv-tools\bin\uv.exe` for uv if needed.

```sh
uv sync --locked
uv run cwp demo
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run alembic check
```

The database defaults to data/demo/archive.sqlite3. Use only dedicated local demo
databases. Commands run migrations and initialize the calendar. Tests use temporary
SQLite files. Copy .env.example to .env for overrides.

For separate stages run `uv run cwp seed`, optionally
`uv run cwp import --file samples.json`, then `uv run cwp process`.
Imports accept JSON arrays of annotated, synthetic public records. To generate an
example from the fixtures run

```sh
uv run python -c "from cwp.demo import fixtures; print('['+next(fixtures()).model_dump_json()+']')"
```

See [architecture](ARCHITECTURE.md), [schema](DATA_MODEL.md) and [roadmap](ROADMAP.md).
