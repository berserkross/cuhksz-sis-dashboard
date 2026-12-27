"""Local-only plan metadata and bounded calls to the shared scheduling engine."""
import json
import re

from . import planning
from .versions import pack, read_rows

_CODE = r"[A-Z]{2,10}[0-9]{3,6}[A-Z]{0,3}"
_ITEM = _CODE + r"/[0-9]{1,7}"
PREFERENCES = {"early": 1439, "freeDays": 7, "gap": 1440}


def ensure(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS plan_options(
            term TEXT, name TEXT, body TEXT NOT NULL,
            PRIMARY KEY(term,name),
            FOREIGN KEY(term,name) REFERENCES plan(term,name) ON DELETE CASCADE)
    """)


def _strings(items, pattern, limit):
    if (not isinstance(items, list) or len(items) > limit
            or not all(isinstance(v, str) and re.fullmatch(pattern, v) for v in items)
            or len(items) != len(set(items))):
        raise ValueError("请核对候选课号、班号或重复项")


def validate(options, items):
    if not isinstance(options, dict) or set(options) != {"locks", "candidates", "preferences"}:
        raise ValueError("排课设置不完整")
    _strings(options["locks"], _ITEM, 150)
    _strings(options["candidates"], _CODE, 32)
    if not set(options["locks"]) <= set(items):
        raise ValueError("请先解除锁定再移除班次")
    prefs = options["preferences"]
    if (not isinstance(prefs, dict) or set(prefs) != PREFERENCES.keys()
            or not all(type(v) is int and 0 <= v <= PREFERENCES[k] for k, v in prefs.items())):
        raise ValueError("课间、早课或空闲日偏好超出范围")


def update(db, term, name, items, options, prior, available):
    if options is None and prior is None:
        return
    previous = json.loads(prior[0]) if prior else {}
    if set(previous.get("locks", ())) - set(items):
        raise ValueError("请先解除锁定再移除班次")
    options = previous if options is None else options
    validate(options, items)
    if set(options["candidates"]) - available - set(previous.get("candidates", ())):
        raise ValueError("候选中存在本版本未收录的课程")
    db.execute("INSERT OR REPLACE INTO plan_options VALUES(?,?,?)", (term, name, pack(options)))


def run(db, sid, action, items, options):
    _strings(items, _ITEM, 150)
    validate(options, items)
    if action not in ("analyse", "solve"):
        raise ValueError("请选择分析或自动排课")
    db.execute("BEGIN")
    if not db.execute("SELECT 1 FROM snapshot WHERE id=?", (sid,)).fetchone():
        raise ValueError("快照不存在")
    rows = read_rows(db, sid)
    matched = {r["code"] + "/" + r["number"]: r for r in rows}
    stale = [k for k in items if k not in matched]
    prefs = options["preferences"]
    if action == "analyse":
        analysis = planning.analyse([matched[k] for k in items if k in matched], prefs)
        if stale:
            if analysis["status"] != "infeasible":
                analysis["status"] = "partial"
            analysis["warnings"].append("本快照未见原班次，分析不含：" + "、".join(stale))
        return analysis

    if stale:
        return dict(status="partial", plans=[], truncated=False,
                    warnings=["快照中缺失原班次，请先核对或切换版本：" + "、".join(stale)])
    codes = list(dict.fromkeys([matched[k]["code"] for k in items] + options["candidates"]))
    if len(codes) > 32:
        raise ValueError("一次最多组合 32 门课程")
    locks = [matched[k]["number"] for k in options["locks"]]
    response = planning.solve(rows, codes, locks, prefs)
    owners = {r["number"]: r["code"] for r in rows}
    for plan in response["plans"]:
        plan["items"] = [owners[n] + "/" + n for n in plan["numbers"]]
    return response
