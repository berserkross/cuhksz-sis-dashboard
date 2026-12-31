# CUHKSZ SIS Dashboard

[简体中文](README.zh-CN.md) · [Operations](docs/OPERATIONS.md) · [Acceptance matrix](docs/PHASE1.md) · [Checkpoint](PROJECT_STATUS.md) · [Resume](docs/STATUS.md) · [Windows MCP clients](docs/WINDOWS_CLIENTS.md)

**0.3.0-rc.1** · An unofficial local course browser and planner for CUHK-Shenzhen. Search offline, compare term snapshots, save alternative schedules and optionally check one course in a dedicated Chrome window. SIS access is read-only. The app never enrolls, drops, changes a cart, submits an application or polls SIS in the background.

## Run locally

Python 3.11+ is enough for offline use. On Windows, double-click [run.cmd](run.cmd) to check the running build and open system Chrome. Alternatively, run this from the repository root.

```sh
python -B app.py
```

Open [the local dashboard](http://127.0.0.1:8716/). Keep the terminal open and use Ctrl+C to stop the server. Restart and reload the tab after a code update.

1. **Try the demo.** A new database opens with six synthetic sections. Under **导入数据**, preview and import the [static JSON](fixtures/synthetic-static.json) followed by [v3 JSON](fixtures/synthetic-v3.json). In **同步历史**, select **周时段不同** to inspect the weekday change. For [UTF-8 CSV](fixtures/synthetic.csv), supply a stable term label.
2. **Build a schedule.** Press `/` to search. An exact course code or class number shows the whole course. Filter by instructor and meeting time. Add candidates, lock sections and generate combinations. Inspect conflicts and uncertain pairings, compare plans A/B/C, copy class numbers or export dated meetings as ICS.
3. **Manage versions.** The header selects a view. Switch the active version in **同步历史**. Plans are shared across versions of a term. A merge retains observations outside the refreshed range. Seat counts reflect the observation time. Check eligibility and pairing requirements with the university.
4. **Browse the catalog.** Import [catalog JSON](fixtures/synthetic-catalog.json) independently of term offerings. Course descriptions, revisions and observed terms are stored separately.
5. **Find an outline.** Ask a connected assistant to look up PAP1001H in the demo catalog, or use [`get_course_catalog`](docs/TOOLS.md#课程目录与-course-outline). The tool returns saved catalog evidence and manual SIS navigation hints. It cannot identify the applicable term, confirm access or retrieve an outline.

## Optional live checks

Use system Chrome and the Python driver. On Windows with uv, [setup-online.cmd](setup-online.cmd) prepares the optional runtime. Choose **SIS 查询** to open the dedicated window. Complete SSO and MFA yourself on the university site. Review the preview before saving to the local database. Disconnect when finished.

Class Search and Browse Catalog were checked against live pages. Multiple outlines and download rights remain unverified. Personal Center requires separate one-time consent for each module. Course Load Change results did not pass the live format check. Other summary readers have synthetic coverage only. The UI includes a labeled offline demonstration. See [validation boundaries](docs/PHASE1.md).

## Local data and maintenance

The server listens on loopback only. The database and backups under `local/` are plaintext. Keep the port private, protect exports and back up before upgrading.

```sh
python -B scripts/maintenance.py check
python -B scripts/maintenance.py backup
python -B cli.py --schema
```

[JSON CLI, stdio MCP and the repository Skill](docs/TOOLS.md) share six read-only queries. No client configuration is changed. Only project files, documentation and synthetic examples belong in version control. Review staged filenames and diffs, then run `python -B scripts/audit.py --history` before publication.

[Reuse decisions](docs/REUSE.md) · [Offline checks](.github/workflows/check.yml) · [Changelog](CHANGELOG.md) · [Rights notice](LICENSE)
