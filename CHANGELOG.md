# Changelog

## Unreleased

- Fixed inconsistent early-class and commute penalties when a section repeats the same weekly meeting across overlapping date ranges or uses different placeholders for an unknown room. Schedule conflicts still use the original dates.
- Added a bounded synthetic client-trace checker and recorded Codex and Claude Code MCP acceptance. DSH configuration composition passed, while its model launch remains blocked by the current session authentication or model availability.

## 0.3.0-rc.1 · 2027-01-01

- Added `get_course_catalog` to the JSON CLI, stdio MCP and same-origin query endpoint. A full course code and explicit data scope return saved descriptions, requirements, revision IDs, observed outline states and a manual SIS locator.
- Preserved the five snapshot queries and A/B/C comparison. Catalog content is independent of term snapshots. No database migration, new SIS calls or attachment access.
- Extended the repository Skill, Codex template allowlist and isolated contract and Windows checks. Client configuration and real-client acceptance remain separate.

## 0.2.0 · 2026-12-28

- Added a six-view dashboard with term coverage, instructor and time filters, an independent course catalog and responsive navigation.
- Added static and v3 JSON alongside CSV, staged previews, conservative merges, reversible activation and a transactional v1 to v2 database upgrade. Snapshot differences distinguish weekly hours, repeat counts and incomplete timing evidence.
- Added explicit single-course reads in a dedicated Chrome window. The user handles authentication. No scheduled SIS traffic, enrollment actions or outline downloads.
- Added one-time consent, local synthetic examples and guarded in-memory application summaries. Real application summaries remain unverified. See the [acceptance matrix](docs/PHASE1.md).
- Added candidates, locks, preferences, bounded search, schedule comparison and calendar checks. Unverified tutorial associations stay unresolved.
- Shared five read-only queries between the HTTP endpoint, JSON CLI, stdio MCP and repository Skill. Added isolated browser tests, interruption drills and verified recovery.

Back up local data before upgrading. Start the new service and reload open pages. See [operations](docs/OPERATIONS.md).

## 0.1.0 · 2026-12-27

- Added local CSV import, versioned SQLite snapshots, change comparisons and data coverage indicators.
- Added classroom and section search, three saved plans per term, weekly conflict checks and ICS export.
- Added a Windows Chrome launcher, database checks, backups, recovery, local privacy scans and offline CI.
- Scope is limited to local snapshots. No live sync or registration operations.
