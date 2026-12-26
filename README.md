# CUHKSZ SIS Dashboard

[简体中文](README.zh-CN.md) · [Checkpoint](PROJECT_STATUS.md) · [Resume](docs/STATUS.md) · [Gap matrix](docs/GAP_MATRIX.md)

The 0.1.0 web interface imports CSV. Static and v3 JSON parsing, a separate planning engine, a JSON CLI and a read-only stdio server have offline tests. Live SIS sync and web integration of these modules are pending.

An unofficial, local-first course browser and planning workspace. No enrollment actions, account storage or background SIS traffic. Only synthetic examples belong in version control. Keep local imports and exports outside tracked paths.

Use Python 3.11+ and Git. Check the staged content with `python -B scripts/audit.py` and include past revisions with `--history`. Review filenames and diffs before pushing.

## Run locally

Use Python 3.11+. No package installation, login or campus connection is needed.

- On Windows, double-click [run.cmd](run.cmd) to open the dashboard in system Chrome.
- Or run `python -B app.py` and open [the local dashboard](http://127.0.0.1:8716/).
- A new database opens with six synthetic sections. Import a UTF-8 CSV matching [the template](fixtures/synthetic.csv) and assign a stable term label.

Press `/` to search. Click a section for details or use **+** to add it to a local plan. Switch between A, B and C, inspect the weekly view, and export dated meetings as an ICS calendar. Compare two imports from the same term to review changes. Seats and status are historical. Confirm enrollment conditions and schedule exceptions independently.

## Maintenance

The server binds to loopback only. Data and backups live in plaintext under `local/`. Do not expose the port or upload the database. Run `python -B scripts/maintenance.py check` for integrity checks and `python -B scripts/maintenance.py backup` for a verified backup.

See [operations and recovery](docs/OPERATIONS.md), [offline CI](.github/workflows/check.yml), [changelog](CHANGELOG.md) and [rights notice](LICENSE). This is an independent project with no university affiliation.
