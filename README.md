# CWP Historical Archive

A Discord-first historical archive for ColdWarPowers. The offline demo runs
without a website, Discord token or paid AI. The optional Discord pilot
publishes fictional reports. Message imports are off by default.

## Temporary access for testing

Every server member who can use slash commands in the configured testing
or review channel can use all enabled commands, including setup, collection,
corrections, approval and publication. Previews remain private to the requester.
Only public sources with appropriate read access are eligible for review.
This is intended for a trusted test server. Role restrictions are not enabled.

## Optional Reddit inbox

Get [Reddit approval](https://support.reddithelp.com/hc/en-us/articles/42728983564564-Responsible-Builder-Policy)
for this use before enabling the collector. Subreddit permission is separate.
Follow the [Data API requirements](https://support.reddithelp.com/hc/en-us/articles/16160319875092-Reddit-Data-API-Wiki).
The pilot supports an approved confidential app with read-only application OAuth.
In the ignored local .env set CWP_REDDIT_CLIENT_ID, CWP_REDDIT_CLIENT_SECRET
and CWP_REDDIT_CONTACT (Reddit username without the u/ prefix).
Never put credentials in Discord, chat or Git.

Run `.\.venv\Scripts\python.exe -m cwp.pilot --live --reddit` to enable
polling of public submissions on r/ColdWarPowers alongside the existing
Discord allowlist. Omit `--reddit` to disable it. Members can run
`/cwp-reddit-status` and `/cwp-reddit-backfill since:2026-12-01` in the
testing or review channel. Dates are inclusive from midnight UTC.

The first live poll starts at activation. Subsequent polls run about every
two minutes, resuming from the last successful poll with overlap. The newest
listing is paginated until the cutoff or the available history ends. A gap
warning means full coverage cannot be confirmed. There is no guarantee of
unlimited historical access. Repeating an import updates existing posts by
Reddit ID. The inbox stores the current title, text, creation timestamp and
permalink without comments, author profiles or old versions. The running
collector rechecks up to 100 records older than 24 hours per poll for edits
and removals. Rechecks stop when the process stops. Keep the collector
running while retaining data and follow Reddit's deletion requirements.
Reddit submissions are separate from event extraction and publication.

## World Historical Review from Discord

The review starts with **The World as a Whole**, a brief account of the main
trends and outstanding questions. Short regional sections follow. Open the
named links below each section to read the original Discord posts. The bot
groups each event once, using the recorded countries and geographic clues
in the headline or evidence. It groups unmatched events under international
and unassigned developments. Check regional placement for cross-border deals.

Use `/cwp-narrative year:1952 include_pending:True` for a fresh private
preview without publication controls. Omit include_pending for approved
events only. Set the optional `CWP_REVIEW_MODEL` in .env to an installed
local Ollama model for reports while keeping `CWP_OLLAMA_MODEL` for event
extraction. Restart after changes.

Restart the pilot with `--live` or `--collection` to apply the local migration.
Members can run these commands in the testing or review channel.

- `/cwp-report year:1952 include_pending:True` privately previews approved
  and pending events. This preview has no publication controls.
- `/cwp-report year:1952` uses approved events only. Read the private Discord
  messages and check their source links. **Approve & post** sends the same
  numbered messages to the world channel selected in `/cwp-setup`. Neither
  the preview nor the post includes attachments. The requester gets a private
  link to the first published message.

The year refers to the event date in the game. Events without a recognizable
date are omitted. The review includes only the latest tracked and accessible
revisions. Repeating the command reopens the saved report when sources are
unchanged. Source changes require a new preview. An uncertain delivery
remains in the sending state to avoid double posting.

Local Ollama summarizes event topics and outstanding conditions for each
region separately, in groups of up to five events. The overview uses a
sample of up to 24 topics balanced across regions and is limited to 65 words.
If a summary fails validation, the bot lists the sources for that section.
Numeric and wording checks are limited, so
review every summary before posting. The original `/cwp-review` still opens
the seeded demo reports.

## Speaker attribution

New imports retain matching country role names and IDs with each original
message. Roles observed later are tentative. Explicit country headings can
suggest an NPC speaker for that message only. No permanent player assignment
is created. Use `/cwp-verify` with action `correct`, field `speaker`, and a
value such as `NPC Argentina`, `player Canada`, `unknown`, `moderator ruling`
or `out of character`. Resolve conflicting evidence before approval. Reports
exclude rulings and out-of-character records and display only confirmed
speaker labels.

## Milestone 7 event review

Starting with `--live` or `--collection` applies the Alembic migration for
event reviews. Use event commands in the testing or review channel.
The requester must be able to read the source channel and its history.

1. With Ollama running and CWP_OLLAMA_MODEL configured, use `/cwp-process`
   with a tracked channel and its message link or ID. Earlier previews must
   be processed again. Repeating a request preserves existing decisions.
2. Use `/cwp-events` for current IDs and `/cwp-event` for the original link,
   dates, status, duration, figures, countries and numbered quotes. Possible
   connections give priority to a shared forum discussion or named agreement.
   They are suggestions only. Use `/cwp-verify` with action `refine` to apply
   updated title and classification rules to an untouched pending event.
   The command leaves manually corrected and approved records alone.
3. Use `/cwp-verify` with action `correct`, field `kind 2` and value
   `historical observation` to reclassify the second quote. Other labels
   include commitment, forecast, proposal, decision, implementation,
   scheduled implementation, announcement, allegation, denial and other. Change a quote with
   `quote 2` using exact source text. Metadata fields include title, date,
   effective_date, status, duration, countries and amounts. For lists,
   separate entries with a vertical bar.
4. Inspect the correction and use the new versioned ID to approve or reject.
   Decisions are final for that source revision. Edits require fresh review.
   Untracked channels and older revisions disappear from current results.
   The database retains the original proposal, changes and decision history.

Only the quotes are checked against the source automatically. Verify all
metadata and interpretations. Approved events remain in the reviewed archive
and do not automatically enter report generation or publication.

## Forum posts and date-based imports

With collection enabled, a member can select a public Discord forum
or text channel using `/cwp-track`. Selecting a forum covers public post
starters and replies. Live mode also collects new posts and message edits.
Use the parent forum as the channel for `/cwp-process` and paste the post
or reply link. Each message remains a separate source.

In the testing or review channel, run
`/cwp-backfill channel:#announcements since:2026-12-01` to import from
midnight UTC on December 1 through the start of the scan. This uses Discord
creation time, independent of edits and in-game dates. Older posts can
contribute newer replies. The scan includes active and archived public posts.
Use the optional `post` link to restrict a forum import to one discussion.

Leave `limit` empty with `since`. Date scans save batches of 100. Large
imports can outlast the Discord interaction. Check `/cwp-status` and repeat
the same scan after interruptions to recover missing records. Without a
date, a forum preview considers up to ten discussions by recent activity
from active posts and the ten most recently archived posts, prioritizing
starters within the message limit. Use a date scan for full coverage.

## Milestone 6 archive test

To enable continuous collection on Windows and remember the token, run

```powershell
.\.venv\Scripts\python.exe -m cwp.pilot --live --save-token
```

Enter the token at the hidden prompt. Successful login saves a per-server
generic credential for the current Windows user. Future launches need only
`--live`. Repeat `--save-token` to replace it or use `--forget-token` alone to
remove it and exit. A CWP_BOT_TOKEN environment variable takes precedence
on ordinary launches. On an existing checkout run
`.\.venv-tools\bin\uv.exe sync --locked` to install the new Windows dependency.

Live mode includes the manual commands below. It immediately uses existing
channel selections. New human text and edits are archived while connected.
Use backfill to catch up after downtime. For manual-only testing use
`--collection` instead. Launch without either flag to disable both.

Use only fictional announcements in a dedicated text channel visible to
everyone on the private test server. Keep it separate from review, testing
and publication channels. For this optional test, enable Message Content
Intent on the application's Bot page and grant the bot View Channel and
Read Message History on the source. Stop the previous pilot with Ctrl+C
and run from the project root after completing the demo setup.

```powershell
.\.venv\Scripts\python.exe -m cwp.pilot --collection
```

In the testing or review channel, try the following.

1. Run `/cwp-track channel:#fictional-announcements` and confirm the selection
   with `/cwp-channels`. Selection persists but reads no messages.
2. Run `/cwp-backfill channel:#fictional-announcements limit:10` to scan
   the newest ten messages (default 25, maximum 100). Only human text
   is imported. Attachments, bot messages and webhooks are skipped.
3. Repeat the import, then edit one announcement and import again.
   Expect zero new records on repeat and one revision after the edit.
   Check the message count with `/cwp-status`.
4. Run `/cwp-untrack channel:#fictional-announcements` to disable imports.
   Restart without `--collection` to remove the collection commands.

The configured archive database retains text revisions, author and message
IDs, timestamps and links after untracking or Discord deletion. Imports are
unreviewed and excluded from reports. There is no
deletion sync or automatic publication in this test.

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
Run this command in the testing channel using the channel picker.

```text
/cwp-setup review:#moderator-review world:#world-history country:#country-reports newspaper:#international-newspaper
```

Use `/cwp-review` in the testing or review channel. Choose `world`, `Canada`
or `newspaper` as the scope. The preview is private to the requester. Approve,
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
