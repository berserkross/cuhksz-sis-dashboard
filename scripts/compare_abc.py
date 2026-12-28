"""Compare three explicitly supplied lists on one local snapshot. UTF-8 JSON stdin."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dashboard.mcp import DATABASE, MAX_INPUT, parse_json, write_json
from dashboard.queries import execute


def compare(request, database=DATABASE):
    required = {"term", "snapshot_id", "A", "B", "C"}
    preferences = {"early": 540, "gap": 10, "freeDays": 2}
    if (not isinstance(request, dict) or not required <= request.keys() <= required | preferences.keys()
            or not isinstance(request["term"], str) or not request["term"].strip()
            or any(not request[k] for k in "ABC")):
        raise ValueError("请提供学期 term、固定 snapshot_id 和 A、B、C 三组非空班号")
    preferences.update({k: request[k] for k in preferences if k in request})
    plans = {}
    for left, right in ("AB", "AC", "BC"):
        data = execute(database, "compare_plans", dict(
            snapshot_id=request["snapshot_id"], left=request[left], right=request[right], **preferences))
        if data["term"] != request["term"] or data["snapshot_id"] != request["snapshot_id"]:
            raise ValueError("快照与指定学期不一致，请重新核对版本")
        for key, side in ((left, "left"), (right, "right")):
            if plans.setdefault(key, data[side]) != data[side]:
                raise ValueError("同一方案两次比较结果不一致，请重新核对")
    return dict(term=request["term"], snapshot_id=request["snapshot_id"],
                preferences=preferences, plans=plans)


def main():
    try:
        if sys.argv[1:]:
            raise ValueError("仅接受标准输入的 JSON 对象")
        result = compare(parse_json(sys.stdin.buffer.read(MAX_INPUT + 1)))
    except ValueError as exc:
        write_json(sys.stdout.buffer, {"error": str(exc)})
        return 2
    write_json(sys.stdout.buffer, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
