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
