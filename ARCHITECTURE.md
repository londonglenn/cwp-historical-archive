# Architecture

A single Python package owns the application. The CLI applies Alembic migrations,
then seeds the demo in a transaction. The local CLI exercises the backend directly. Discord will be the only player interface. No server runs.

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
before deployment. Only local synthetic data belongs in this build.

## Evidence pipeline

Sample validation requires a synthetic public record. Ingestion checks an enabled
season and platform location before storing a revision. Trusted local fixture
annotations supply one claim per record. The deterministic provider reads the
annotation and checks for a verbatim excerpt. This is structural validation only.
Semantic review remains outstanding. Never import real community material.

Repeated records reuse the latest revision. A changed record supersedes it.
Only current, enabled, available revisions without citations need extraction.
Withdrawal hides a record from searches and citation lookup but retains local
history. Production data erasure policies are outside this demo.

Shared event keys reconcile multiple accounts. The current view uses the latest
effective label and ranks accounts by location priority (1 is highest).
Different statements or statuses at that label trigger review. This conservative
rule can flag paraphrases and miss disagreements across dates. It does not
interpret arbitrary free text. Historical cutoff queries use effective dates
and current source revisions, not past database snapshots.

## Reporting

The offline scheduler checks recorded period closures against the active calendar.
The service uses the latest eligible state per event through the final month.
Disputed, unconfirmed and year-only records are omitted. The newspaper selects
up to ten leading stories by significance. Each passage references a winning
source revision. No generation step invokes an external model.

Schedule creates only missing editions. Changes to eligible input invalidate
the stored fingerprint and require explicit regeneration. Editing preserves
the passage citation but requires a fresh decision. The publisher records
only approved editions with a local destination. Discord delivery and real
moderator permissions remain outside this prototype.

## Optional model boundary

CLI commands explicitly choose AI. Existing jobs use deterministic templates.
The configured provider accepts a system prompt, JSON data and a Pydantic schema.
OpenAI uses Responses with store disabled. Ollama uses non-streaming local chat.
No tools, redirects or automatic provider fallback are enabled.

Drafting validates the archive snapshot, maps passages to short temporary IDs,
and checks returned IDs, unexpected numbers and basic link and markup patterns.
A separate prompt evaluates each passage against its individual evidence. This is
a second model opinion, not proof of accuracy. Only a successful run can produce
a new draft. The moderator still controls approval and local publication.
Prompts are versioned under src/cwp/prompts. Cache lookup follows source checks.
