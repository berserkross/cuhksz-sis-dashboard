"""Offline CLI, MCP and HTTP contract check. Use a new directory under tmp/.

    python -B scripts/check_contract.py tmp/contract-run
"""
import argparse
import asyncio
import http.client
import json
from pathlib import Path
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
from dashboard import catalog
from scripts.check_support import check, fresh_directory


TIMEOUT = 10
TERM = "演示 0190"
TOOLS = {"list_terms", "search_classes", "get_section", "compare_plans", "diff_snapshots",
         "get_course_catalog"}
SAMPLES = ("terms", "search", "detail", "compare", "diff", "catalog")
TOOL_ERRORS = {"missing": "班号不存在", "bad_record": "目录记录无效"}


def prepare(work, *, corrupt_example=False):
    # The real entry point resolves its database relative to the copied modules.
    (work / "dashboard").mkdir()
    (work / "local").mkdir()
    for name in ("cli.py", "dashboard/mcp.py", "dashboard/queries.py", "dashboard/planning.py",
                 "dashboard/provenance.py", "dashboard/catalog.py", "dashboard/portal.py",
                 "dashboard/importers.py", "dashboard/versions.py"):
        with (work / name).open("xb") as target:
            target.write((ROOT / name).read_bytes())

    database = work / "local" / "dashboard.sqlite3"
    store = app.Store(database)
    originals = {}
    ids = []
    for kind in ("static", "v3"):
        path = ROOT / "fixtures" / f"synthetic-{kind}.json"
        check(path.resolve() == path, "Unexpected fixture path")
        originals[path] = path.read_bytes()
        snapshot = app.prepare(originals[path])
        check(snapshot["synthetic"] and snapshot["format"] == kind and snapshot["term"] == TERM,
              f"Expected synthetic {kind} fixture")
        ids.append(store.install(snapshot)["id"])
    path = ROOT / "fixtures" / "synthetic-catalog.json"
    check(path.resolve() == path, "Unexpected catalog fixture path")
    originals[path] = path.read_bytes()
    entries = catalog.parse_catalog(originals[path])
    check(all(e["synthetic"] for e in entries), "Expected synthetic catalog")
    with store.db() as db:
        catalog.save_catalog(db, entries, "file")
        if corrupt_example:
            # Isolated failure test only. Never put the broken row in a client demo.
            db.execute("INSERT INTO catalog_entry VALUES(1,'ZZX9000',?,'PRIVATE','', 'file')",
                       ("0" * 64,))
    originals[database] = database.read_bytes()
    return store, originals, ids


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")


def invoke(work, args, data, status=0):
    # Ignore PYTHONPATH and site packages. -I would also remove the copied script directory.
    proc = subprocess.run([sys.executable, "-E", "-S", "-B", "cli.py", *args], cwd=work,
                          input=data, capture_output=True, timeout=TIMEOUT)
    check(proc.returncode == status, f"CLI {args[:1]} exited {proc.returncode}, expected {status}")
    return [json.loads(line.decode("utf-8")) for line in proc.stdout.splitlines()]


def catalog_cases():
    def lookup(code="PAP 1001H", **filters):
        return "get_course_catalog", dict(code=code, scope="demo", **filters)

    return {
        "catalog": lookup(),
        "pin": lookup(revision_id="c5d285cd85ce39191021d4a1fc5597c2077ac89164dc45c4fdebd074b2a282af"),
        "not_pinned": lookup(revision_id="0" * 64),
        "standalone": lookup("INK3070"),
        "offering_only": lookup("CLR2010"),
        "page": lookup(limit=1, offset=1),
    }


def verify_catalog(data):
    result = data["catalog"]
    versions = result["versions"]
    check(result["scope"] == "demo" and result["term_mapping"] == "unverified"
          and result["locator"]["kind"] == "demo_only" and result["locator"]["number"] == "1001H"
          and result["outline_version"] is None and result["download_permission"] == "not_checked",
          "Catalog scope, locator or authority")
    check([(v["version"], v["outline"]) for v in versions] == [("1", "unavailable"), ("2", "available")]
          and data["page"]["versions"] == data["pin"]["versions"] == versions[1:]
          and data["page"]["total"] == 2 and data["pin"]["total"] == 1
          and data["not_pinned"]["status"] == "revision_not_found", "Catalog revision drift")
    check(data["standalone"]["versions"][0]["outline"] == "unknown"
          and data["offering_only"]["status"] == "not_recorded"
          and data["offering_only"]["versions"] == [], "Offering and catalog mixed")


def cases(before, after):
    plans = dict(snapshot_id=after, left=["0001", "0002"], right=["0001", "0002", "0003"],
                 early=600, gap=30, freeDays=6)
    valid = {
        "terms": ("list_terms", {}),
        "search": ("search_classes", dict(term=TERM, code="  pap  1001h ", q="纸艺")),
        "detail": ("get_section", dict(term=TERM, number="0001")),
        "compare": ("compare_plans", plans),
        "diff": ("diff_snapshots", dict(before=before, after=after)),
        "week_diff": ("diff_snapshots", dict(before=before, after=after, q="PAP 1001H", group="weekly")),
        "repeat_diff": ("diff_snapshots", dict(before=before, after=after, group="repeats", limit=1)),
        "empty": ("search_classes", dict(snapshot_id=before, code="   ")),
        **catalog_cases(),
    }
    errors = {
        "missing": ("get_section", dict(term=TERM, number="1")),
        "invalid_group": ("diff_snapshots", dict(before=before, after=after, group="unknown")),
        "invalid_gap": ("compare_plans", dict(plans, gap=1441)),
        "write": ("save", {}),
        "path": ("list_terms", {"path": "forbidden.sqlite3"}),
        "db_path": ("list_terms", {"db_path": "forbidden.sqlite3"}),
        "bad_record": ("get_course_catalog", dict(code="ZZX9000", scope="demo")),
        "bad_scope": ("get_course_catalog", dict(code="PAP1001H", scope="all")),
        "bad_term": ("get_course_catalog", dict(code="PAP1001H", scope="demo", term=TERM)),
        "bad_link": ("get_course_catalog", dict(code="PAP1001H", scope="demo", url="forbidden")),
    }
    return {**valid, **errors}, set(errors)


def verify(data, before, after):
    verify_catalog(data)
    terms = data["terms"]
    check(terms["total"] == 2 and [(s["term"], s["id"], s["active"]) for s in terms["snapshots"]]
          == [(TERM, after, True), (TERM, before, False)], "Wrong snapshots or active term")
    detail, search = data["detail"], data["search"]
    check(search["snapshot_id"] == detail["snapshot_id"] == after
          and search["rows"] == detail["rows"]
          and [row["number"] for row in search["rows"]] == ["0001", "0002"],
          "Spaced course code, Chinese search or section expansion failed")
    section = detail["section"]
    check(section == search["rows"][0] and section["code"] == "PAP1001H"
          and section["title"] == "立体纸艺与空间设计" and section["pairing"]["class_numbers"] == ["0002"],
          "Wrong section details or leading zeros")
    check(data["empty"]["total"] == 0 and data["empty"]["rows"] == [], "Expected an empty page")
    check(data["missing"] == {"error": "班号不存在"}, "Lost leading zeros in section lookup")

    left, right = data["compare"]["left"], data["compare"]["right"]
    check((left["early"], left["freeDays"], left["score"]) == (1, 5, 85)
          and (right["early"], right["freeDays"], right["score"]) == (2, 5, 80)
          and not left["conflicts"] and right["conflicts"], "Wrong plan preferences or conflicts")
    diff = data["diff"]
    week = data["week_diff"]
    check(week["total"] == week["groups"]["weekly"] == 1 and sum(week["groups"].values()) == 2
          and week["changes"][0]["number"] == "0002" and data["repeat_diff"]["total"] == 0,
          "Wrong weekly grouping or course filter")
    changes = {item["number"]: item for item in diff["changes"]}
    check(diff["comparable"] is True and diff["total"] == 3
          and changes["0001"]["before"]["enrolled"] is None
          and changes["0001"]["after"]["enrolled"] == "19"
          and changes["0002"]["before"]["meetings"][0]["day"] == 2
          and changes["0002"]["after"]["meetings"][0]["day"] == 3, "Wrong static-to-v3 diff")


def check_mcp(work, calls, expected, errors, *, launch=None):
    def request(label, method, **params):
        return {"jsonrpc": "2.0", "id": label, "method": method, "params": params}

    frames = [
        request("init", "initialize", protocolVersion="2000-01-01", capabilities={},
                clientInfo={"name": "synthetic", "version": "1"}),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        request("list", "tools/list"),
    ]
    frames.extend(request(key, "tools/call", name=name, arguments=args)
                  for key, (name, args) in calls.items())
    payload = b"".join(encode(frame) + b"\n" for frame in frames)
    replies = launch(payload) if launch else invoke(work, ["mcp"], payload)
    check([r["id"] for r in replies] == ["init", "list", *calls]
          and all(r["jsonrpc"] == "2.0" for r in replies), "MCP framing or request IDs")
    hello = replies[0]["result"]
    check(hello["protocolVersion"] == "2025-06-18" and set(hello["capabilities"]) == {"tools"},
          "MCP protocol negotiation")
    tools = replies[1]["result"]["tools"]
    schemas = {t["name"]: t["inputSchema"] for t in tools}
    check(len(tools) == len(TOOLS) and schemas.keys() == TOOLS, "MCP tool inventory")
    check(schemas["get_section"]["properties"]["number"]["type"] == "string"
          and {"early", "gap", "freeDays"} <= schemas["compare_plans"]["properties"].keys(),
          "MCP section number or plan preferences schema")
    for tool in tools:
        schema = tool["inputSchema"]
        check(tool["annotations"]["readOnlyHint"] is True and schema["additionalProperties"] is False
              and not ({"path", "db_path", "sql"} & schema["properties"].keys())
              and schema == app.queries.SCHEMAS[tool["name"]], f"MCP schema for {tool['name']}")
    for reply in replies[2:]:
        key = reply["id"]
        if key in errors and key not in TOOL_ERRORS:
            check(reply["error"]["code"] == -32602 and "result" not in reply, f"MCP accepted {key}")
            continue
        result = reply["result"]
        item, = result["content"]
        check(item["type"] == "text", f"MCP content type for {key}")
        if key in TOOL_ERRORS:
            check(result["isError"] is True and "structuredContent" not in result
                  and item["text"] == expected[key]["error"] == TOOL_ERRORS[key],
                  f"MCP execution error for {key}")
        else:
            check(result["isError"] is False
                  and json.loads(item["text"]) == result["structuredContent"] == expected[key],
                  f"MCP/CLI mismatch for {key}")


def check_http(store, calls, expected, errors):
    check(app.HOST == "127.0.0.1", "Expected loopback server")
    with app.DashboardServer(store, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            headers = {"Content-Type": "application/json", "Origin": "http://" + server.authority}
            for key, (name, args) in calls.items():
                conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=TIMEOUT)
                try:
                    conn.request("POST", "/api/query", encode({"name": name, "args": args}), headers)
                    response = conn.getresponse()
                    check(response.status == (400 if key in errors else 200),
                          f"HTTP {response.status} for {key}")
                    check(json.loads(response.read().decode("utf-8")) == expected[key],
                          f"HTTP/CLI mismatch for {key}")
                finally:
                    conn.close()
        finally:
            server.shutdown()
            thread.join(timeout=TIMEOUT)
            check(not thread.is_alive(), "HTTP server did not stop")


def check_skill(work, expected):
    path = ROOT / "skills" / "cuhksz-sis-dashboard" / "SKILL.md"
    text = path.read_text(encoding="utf-8")
    lines = text.split("```jsonl\n", 1)[1].split("\n```", 1)[0].splitlines()
    schema, = invoke(work, ["--schema"], b"")
    check([t["name"] for t in schema["tools"]] == [json.loads(line)["name"] for line in lines],
          "Skill examples must cover the CLI inventory in order")
    for key, line in zip(SAMPLES, lines, strict=True):
        reply, = invoke(work, [], line.encode("utf-8"))
        check(reply == expected[key], f"Skill example mismatch for {key}")


async def check_sdk(work, calls, expected, *, argv=None, keys=SAMPLES):
    # Optional independent client. The product and standard regression need no SDK.
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    argv = argv or [sys.executable, "-E", "-S", "-B", "cli.py", "mcp"]
    params = StdioServerParameters(command=argv[0], args=argv[1:], cwd=str(work))
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            listing = await session.list_tools()
            check({t.name for t in listing.tools} == TOOLS, "MCP SDK inventory")
            for key in keys:
                name, args = calls[key]
                reply = await session.call_tool(name, args)
                wire = reply.model_dump(by_alias=True)
                check(not wire["isError"] and wire["structuredContent"] == expected[key]
                      and json.loads(wire["content"][0]["text"]) == expected[key],
                      f"MCP SDK mismatch for {key}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--sdk", action="store_true", help="also run an installed Python MCP client")
    options = parser.parse_args()
    try:
        work = fresh_directory(options.output)
    except (ValueError, OSError) as exc:
        parser.error(f"Expected a fresh directory under tmp/ ({type(exc).__name__})")

    store, originals, ids = prepare(work, corrupt_example=True)
    calls, errors = cases(*ids)
    expected = {}
    try:
        for key, (name, args) in calls.items():
            reply, = invoke(work, [name, "-"], encode(args), 2 if key in errors else 0)
            if key in errors:
                check(set(reply) == {"error"} and reply["error"], f"Expected CLI rejection for {key}")
            expected[key] = reply
        verify(expected, *ids)
        check_mcp(work, calls, expected, errors)
        check_http(store, calls, expected, errors)
        check_skill(work, expected)
        if options.sdk:
            asyncio.run(asyncio.wait_for(check_sdk(work, calls, expected), timeout=30))
            print(f"OK: independent MCP SDK, all {len(TOOLS)} tools")
    finally:
        for path, content in originals.items():
            check(path.read_bytes() == content, f"Unexpected change to {path.name}")
        check(list((work / "local").iterdir()) == [store.path], "Unexpected database sidecar")
        check(not (work / "forbidden.sqlite3").exists(), "Unexpected database created")
    print(f"OK: {len(calls)} CLI/MCP/HTTP cases, {len(SAMPLES)} Skill examples, fixtures and database unchanged")


if __name__ == "__main__":
    main()
