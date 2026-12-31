"""Test three Windows launch fragments on synthetic snapshots, without any host client."""
import argparse
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from scripts.check_contract import (
    TERM, TIMEOUT, TOOLS, catalog_cases, check_mcp, check_sdk, encode, invoke, prepare, verify_catalog,
)
from scripts.check_support import check, fresh_directory
from scripts.compare_abc import compare
from scripts.windows_clients import FILES, render


def command(client, raw, root):
    """Only execute the known Python interpreter and the freshly copied CLI."""
    spec = dict(command=sys.executable,
                args=["-E", "-S", "-B", "-X", "utf8", str(root / "cli.py"), "mcp"])
    if client == "codex":
        config = tomllib.loads(raw)
        row = config["mcp_servers"]["cuhksz_sis"]
        tools = row.pop("enabled_tools")
        check(len(tools) == len(TOOLS) and set(tools) == TOOLS, "Wrong Codex allowlist")
        check(config == {"mcp_servers": {"cuhksz_sis": spec}}, "Unexpected Codex config")
    elif client == "claude":
        config = json.loads(raw)
        row = config["mcpServers"]["cuhksz_sis"]
        check(config == {"mcpServers": {"cuhksz_sis": dict(type="stdio", **spec)}},
              "Unexpected Claude Code config")
    else:
        # Cordis uses YAML. The template deliberately uses the JSON subset.
        config = json.loads(raw)
        row = config[0]["insert"][0]["config"]
        entry = dict(id="mcp-cuhksz-sis", name="@deepseek-ai/dsh-mcp-client",
                     config=dict(serverName="cuhksz_sis", transport="stdio", env={}, **spec))
        check(config == [{"insert": [entry]}], "Unexpected DSH patch")
    return [row["command"], *row["args"]]


def launch(argv, cwd, payload):
    proc = subprocess.run(argv, cwd=cwd, input=payload, capture_output=True, timeout=TIMEOUT)
    check(proc.returncode == 0 and not proc.stderr, "MCP launch failed or unexpected diagnostic")
    return [json.loads(line) for line in proc.stdout.splitlines()]


def verify(work, *, sdk=False):
    root = work / "合成 SIS #1"
    root.mkdir()
    store, originals, (old, pinned) = prepare(root)
    check(store.list()[0]["active"] and store.list()[0]["id"] == pinned, "Missing active v3")
    # Simulate another window activating an older snapshot after discovery.
    store.activate(old, expected=pinned)
    database = store.path
    originals[database] = database.read_bytes()
    skill = (ROOT / "skills/cuhksz-sis-dashboard/SKILL.md").read_text(encoding="utf-8")
    example = json.loads(skill.split("```json\n", 1)[1].split("\n```", 1)[0])
    check(example["term"] == TERM and example["snapshot_id"] == pinned, "Stale Skill example")
    result = compare(example, database)
    (root / "scripts").mkdir()
    script = root / "scripts" / "compare_abc.py"
    script.write_bytes((ROOT / "scripts" / script.name).read_bytes())
    for request, valid in [(example, True), (dict(example, term="Other"), False),
                           (dict(example, C=["9999"]), False), (dict(example, C=[1]), False)]:
        proc = subprocess.run([sys.executable, "-B", str(script)], cwd=work,
                              input=encode(request), capture_output=True, timeout=TIMEOUT)
        response = json.loads(proc.stdout)
        check(proc.returncode == (0 if valid else 2) and not proc.stderr, "ABC process failed")
        check(response == result if valid else set(response) == {"error"}, "ABC output mismatch")
    plans = result["plans"]
    check([(plans[k]["status"], plans[k]["score"]) for k in "ABC"] ==
          [("feasible", 85), ("infeasible", 80), ("partial", 95)], "Wrong plan statuses or scores")
    check(plans["B"]["conflicts"] and any("辅导班" in w for w in plans["C"]["warnings"]),
          "Missing conflict or tutorial warning")

    calls = {
        "terms": ("list_terms", dict(term=TERM)),
        "course": ("search_classes", dict(snapshot_id=pinned, code="PAP 1001H")),
        "detail": ("get_section", dict(snapshot_id=pinned, number="0002")),
        "diff": ("diff_snapshots", dict(before=old, after=pinned, group="weekly")),
        **catalog_cases(),
    }
    for pair in ("AB", "AC", "BC"):
        calls[pair] = ("compare_plans", dict(snapshot_id=pinned, **result["preferences"],
                                            left=example[pair[0]], right=example[pair[1]]))
    errors = {
        "both": ("search_classes", dict(term=TERM, snapshot_id=pinned)),
        "numeric": ("get_section", dict(snapshot_id=pinned, number=2)),
        "duplicate": ("compare_plans", dict(snapshot_id=pinned, left=["0001", "0001"], right=[])),
        "missing": ("get_section", dict(snapshot_id=pinned, number="9999")),
        "saved": ("get_saved_plan", {"name": "A"}),
        "write": ("save_plan", {}),
        "wrong_snapshot": ("get_course_catalog", dict(code="PAP1001H", scope="demo", snapshot_id=pinned)),
        "download": ("get_course_catalog", dict(code="PAP1001H", scope="demo", download=True)),
    }
    calls.update(errors)
    expected = {}
    for key, (name, args) in calls.items():
        expected[key], = invoke(root, [name, "-"], encode(args), 2 if key in errors else 0)
    items = expected["terms"]["snapshots"]
    verify_catalog(expected)
    check([(i["id"], i["active"]) for i in items] == [(pinned, False), (old, True)]
          and all(i["coverage"]["origin"] == "demo" for i in items), "Discovery or demo marker")
    check([r["number"] for r in expected["course"]["rows"]] == ["0001", "0002"]
          and expected["detail"]["section"]["meetings"][0]["day"] == 3
          and expected["diff"]["total"] == 1, "Wrong pinned course or weekday")
    for k in ("course", "detail", "AB", "AC", "BC"):
        check(expected[k]["snapshot_id"] == pinned and expected[k]["term"] == TERM, "Snapshot drift")
    for k in ("AB", "AC", "BC"):
        check(expected[k]["left"] == plans[k[0]] and expected[k]["right"] == plans[k[1]],
              "Inconsistent pairwise results")

    for client, filename in FILES.items():
        # Test both render targets. Never start the production one.
        command(client, render(client), ROOT)
        fragment = work / filename
        with fragment.open("x", encoding="utf-8") as out:
            out.write(render(client, root))
        argv = command(client, fragment.read_text(encoding="utf-8"), root)
        check_mcp(root, calls, expected, errors, launch=lambda data: launch(argv, work, data))
        if sdk:
            keys = [key for key in calls if key not in errors]
            probe = check_sdk(work, calls, expected, argv=argv, keys=keys)
            asyncio.run(asyncio.wait_for(probe, timeout=30))
            print(f"OK {client}: independent MCP SDK, {len(keys)} successful calls")
        print(f"OK {client}: fragment, stdio, {len(TOOLS)} tools, {len(calls)} cases")
    for path, raw in originals.items():
        check(path.read_bytes() == raw, "Fixture or database changed")
    check(list(database.parent.iterdir()) == [database], "Unexpected sidecar")
    print("OK archived snapshot, ABC, rejection cases, original bytes. Client apps not started.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="fresh directory below project tmp/")
    parser.add_argument("--sdk", action="store_true", help="also use an installed Python MCP SDK")
    options = parser.parse_args()
    verify(fresh_directory(options.output), sdk=options.sdk)
