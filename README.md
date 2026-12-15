# CWP Historical Archive

A Discord-first historical archive for ColdWarPowers. The offline demo runs
without a website, Discord token or paid AI. The optional Discord pilot
publishes fictional reports and does not collect chat messages.

## Milestone 5 private Discord pilot

After running the demo below and inviting the bot to a private test server,
stop any previous pilot with Ctrl+C. From the project root run

```powershell
.\.venv\Scripts\python.exe -m cwp.pilot
```

On first launch enter the server ID and testing channel ID. Enter the token
at the hidden prompt. After command sync the pilot saves IDs only in
`data/demo/discord-channels.json`. Stop the bot and rename this file to
select a different server or testing channel.

By default all PDFs go to the testing channel. To split delivery, create
four text channels and grant the bot View Channel, Send Messages and Attach
Files in each. Embed Links enables a summary alongside the PDF.
As server owner, run this command in the testing channel using the channel picker.

```text
/cwp-setup review:#moderator-review world:#world-history country:#country-reports newspaper:#international-newspaper
```

Use `/cwp-review` in the testing or review channel. Choose `world`, `Canada`
or `newspaper` as the scope. The preview is private to the owner. Approve,
check the displayed destination, then press **Post PDF to shown channel**.
Changing the destination invalidates the old publish button. Published
revisions cannot be posted again by changing the channel.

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

## Reporting demo

Run the default demo first. It processes public fixtures and schedules missing drafts
for completed halves of the simulation. The clock defaults to January 12, 2026
(July 1949). The scheduler runs on demo, reset, process or schedule invocations.
It catches up at the next run, without a background service. Do not run schedule
against an unseeded demo unless you want empty drafts.

```powershell
.\Start-Demo.ps1 reports
.\Start-Demo.ps1 export --scope all
.\Start-Demo.ps1 review --scope Canada --number 1
.\Start-Demo.ps1 submit --scope Canada --number 1
.\Start-Demo.ps1 approve --scope Canada --number 1 --actor Historian
.\Start-Demo.ps1 publish --scope Canada --number 1
```

Scope defaults to world. Other choices are newspaper or an exact country name.
Use --period 1949-H1 to select an older completed period. PDF and Markdown files
go to exports. Published means a local database entry only. The demo actor is a
label and provides no authentication. Inspect the source excerpts before approving.
The generator checks structural support. Human reviewers must check meaning,
particularly after edits.

To revise a cited paragraph, use the latest revision number and event key.
Revisions start as drafts. A published copy remains current until its successor
is published. To reject a pending revision use reject with --note.

```powershell
.\Start-Demo.ps1 edit --scope Canada --number 1 --section "Economic developments" --key evt-021 --text "In March Ottawa announced a manufacturing program."
.\Start-Demo.ps1 regenerate --scope Canada --number 2 --section "Economic developments"
```

Omit --section to rebuild the entire edition, replacing manual edits. This is
required when eligible evidence changes. Older revisions remain in the database.
Review and export fail closed for stale evidence. Local copies already exported
are static and are not revoked automatically. Reset removes demo reports as well
as archive data. It leaves existing files in exports untouched.

## Optional AI writing

The demo, scheduler, status check and exports run offline. Only ai-draft and
ai-extract contact the configured model. No Discord or Reddit connection is used.
The adapters have been tested with simulated responses. Real model output needs
human review. See [OpenAI API setup](https://developers.openai.com/api/docs/quickstart)
and [Ollama structured output](https://docs.ollama.com/capabilities/structured-outputs).

### First OpenAI draft

Use a dedicated API key with API billing enabled. Keep it out of chat and Git.
In PowerShell 7, enter it at the masked prompt. Close the terminal after use or
clear the session variable as shown. A local ignored .env is also supported.

```powershell
.\Start-Demo.ps1
.\Start-Demo.ps1 reports
$env:OPENAI_API_KEY = Read-Host "OpenAI API key" -MaskInput
try {
    .\Start-Demo.ps1 ai-status
    .\Start-Demo.ps1 ai-draft --scope world --number 1 --section "Executive summary"
    .\Start-Demo.ps1 export --scope world
} finally {
    Remove-Item Env:OPENAI_API_KEY
}
```

Use the latest draft number shown by reports. Compare the new export with
the original using export --number 1. Scope can be newspaper or a country.
Omit --section to rewrite all prose in that edition. Chronology, headings
and citations remain under application control. Full editions may exceed model
limits, so prefer single sections. Regenerate restores template wording.

Each uncached draft can send two requests, writing and a separate check by the
same model. Each request allows up to 64,000 input bytes of JSON plus instructions
and schema, and up to 8,192 output tokens. These are per-request limits, not a
spending cap. Failed calls can still incur charges. No automatic retries.
OpenAI receives selected public fictional evidence, then evidence with proposed
text. ai-extract --revision UUID sends one eligible simulated message body and
country roster for a candidate interpretation. It never overwrites archived facts.
Use event --key evt-004 to find revision IDs.

### Switch to the model on the bot host

Install a local model that supports structured output and run Ollama on the
same machine. In .env set CWP_AI_PROVIDER=ollama and CWP_OLLAMA_MODEL to the
exact local tag shown by ollama list. Run ai-status, then the same draft command.
The client only connects to 127.0.0.1 port 11434 for Ollama. Use a local-only
server and model if offline operation is required. A container has its own
loopback interface, so this setup assumes a shared network namespace.
Use CWP_AI_PROVIDER=openai to switch back. CWP_OPENAI_MODEL defaults to gpt-4.1-mini.
