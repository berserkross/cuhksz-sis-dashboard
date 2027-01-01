"""Check successful synthetic Windows acceptance calls from one UTF-8 JSON object."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dashboard.mcp import MAX_INPUT, parse_json, write_json
from dashboard.queries import SCHEMAS, _validate


CODES = {"PAP1001H", "INK3070", "CLR2010"}
LOOKUPS = {"search_classes": {"snapshot_id": 2}, "get_course_catalog": {"scope": "demo"}}
COMPARISON = {"snapshot_id": 2, "early": 600, "gap": 30, "freeDays": 6}
A, B, C = ("0001", "0002"), ("0001", "0002", "0003"), ("0001",)
PAIRS = {frozenset(pair) for pair in ((A, B), (A, C), (B, C))}


def check(trace):
    """Validate every call before counting coverage. The trace contains no results."""
    if type(trace) is not dict or trace.keys() != {"tools", "skill", "calls"}:
        raise ValueError("Invalid trace")
    tools, calls = trace["tools"], trace["calls"]
    if (trace["skill"] is not True or type(tools) is not list or len(tools) != 6
            or not all(type(t) is str for t in tools) or set(tools) != SCHEMAS.keys()):
        raise ValueError("Invalid tool discovery or Skill")
    if type(calls) is not list or not calls:
        raise ValueError("Missing calls")

    courses = {name: set() for name in LOOKUPS}
    pairs = set()
    detail = weekly = False
    for index, call in enumerate(calls):
        if type(call) is not dict or call.keys() != {"name", "args"}:
            raise ValueError("Invalid call")
        name, args = call["name"], call["args"]
        try:
            _validate(name, args)
        except ValueError:
            raise ValueError("Invalid tool or arguments") from None
        if index == 0 and name != "list_terms":
            raise ValueError("List terms first")

        # Ignore validated pagination, never mutate the submitted arguments.
        args = {k: v for k, v in args.items() if k not in ("limit", "offset")}
        if name == "list_terms":
            if args and args != {"term": "演示 0190"}:
                raise ValueError("Wrong term")
        elif name in LOOKUPS:
            code = "".join(args.pop("code", "").upper().split())
            if code not in CODES or args != LOOKUPS[name]:
                raise ValueError("Invalid course lookup")
            courses[name].add(code)
        elif name == "get_section":
            if args.get("snapshot_id") != 2 or args["number"] not in B:
                raise ValueError("Invalid section")
            detail |= args["number"] == "0002"
        elif name == "diff_snapshots":
            if args != {"before": 1, "after": 2, "group": "weekly"}:
                raise ValueError("Invalid weekly comparison")
            weekly = True
        elif name == "compare_plans":
            pair = frozenset(tuple(sorted(args.pop(side))) for side in ("left", "right"))
            if pair not in PAIRS or args != COMPARISON:
                raise ValueError("Invalid plan comparison")
            pairs.add(pair)

    if not (detail and weekly and pairs == PAIRS and all(found == CODES for found in courses.values())):
        raise ValueError("Incomplete acceptance trace")


def main(argv=None, *, stdin=None, stdout=None):
    argv = sys.argv[1:] if argv is None else argv
    source = sys.stdin.buffer if stdin is None else stdin
    sink = sys.stdout.buffer if stdout is None else stdout
    try:
        if argv:
            raise ValueError("Expected stdin only")
        check(parse_json(source.read(MAX_INPUT + 1)))
    except (ValueError, OSError):
        write_json(sink, {"error": "Invalid synthetic client trace"})
        return 2
    write_json(sink, {"ok": True})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
