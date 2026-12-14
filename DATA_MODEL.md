# Foundation schema

Migration 3fd174ac1dc1 creates eleven tables. Each row has a UUID string key and
a creation timestamp written in UTC. All tables except seasons reference a season.
Composite foreign keys require linked rows to share a season.

| Table | Meaning |
| --- | --- |
| seasons | Unique name and in-game divergence date |
| calendar_rules | Numbered configuration snapshots with timezone, reference, paused weekdays, pause dates and corrections |
| calendar_entries | One mapping per rule and real day, with YYYY-MM month and pause flag |
| reporting_periods | First observed closure per season, year and half |
| countries | Stable season-local key and activity flag |
| country_names | Effective names and aliases |
| country_governments | Effective administration descriptions |
| players | Season-specific display identities |
| platform_identities | Unique external identifier per platform and season |
| country_assignments | Player and country with effective dates |
| audit_logs | Actor, action and structured decision metadata |

Country intervals include both endpoints. Null end dates mean ongoing.
The first release stores explicit pauses and corrections inside each versioned
calendar configuration. Compare versions for historical changes. Report scheduling
and source evidence will have separate migrations.

## Evidence migration 8e31e732d188

Approved locations define source priority and enabled state. Source records are
unique by season, platform and external ID. Revisions preserve the simulated
message body, annotations and hash. Publication time is a UTC ISO string.
Events group factual claims by stable key. Claims store effective labels,
precision, status, category, significance and provider metadata. Participants
attach countries and regions to each account, preserving changing descriptions.
Claim citations link excerpts to revisions. Event citations link the same
revisions to the shared event. Event relationships are reserved for later use.

## Reporting migration 5b82d0c7b150

Reports are unique by season, period and scope. Report revisions store sequential
numbers, lifecycle state and an input fingerprint. Ordered sections contain
passages with event keys and source revision references. Report claims bind each
edition to its distinct claim and revision dependencies. Approval records store
one decision per revision. Publication records enforce one delivery per revision
and destination. All moderation transitions are logged in audit_logs.

## AI migration c3d41e8f8d68

ai_runs stores validated model responses and usage metadata, scoped by season.
The cache key covers provider, model, task, prompt, JSON schema, input and
source revision IDs. The record includes UTC creation time, prompt digest and
dependencies. Successful draft checks reference both run IDs in the audit log.
Failures roll back the transaction. These logs are not a billing ledger.
Cached synthetic content is retained until demo reset. Production retention
and purge policies must address model outputs as well as source revisions.
