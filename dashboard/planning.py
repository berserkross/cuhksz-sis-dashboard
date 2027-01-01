"""Offline timetable checks and bounded search over a single snapshot.

Numbers stay strings. A feasible timetable says nothing about eligibility or
live availability. A missing pairing rule never authorises a tutorial choice.
"""
from __future__ import annotations

import re
from bisect import insort
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from itertools import chain, combinations, islice
from math import isfinite
from time import monotonic

from .provenance import MISSING_LABELS


_DAYS = "一二三四五六日"
_TIME = re.compile(
    r"(?:星期|周)?([一二三四五六日天])\s*([0-9]{1,2}):([0-5][0-9])"
    r"\s*[-–—]\s*([0-9]{1,2}):([0-5][0-9])"
)
_ISO = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_RANGE = re.compile(rf"({_ISO})\s*[-–—]\s*({_ISO})")
_UNITS = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(?:学分|units?|credits?)?", re.I)
_NOTICE = "仅核对课表，选课资格、先修要求和实时余位均未核实。"
_MAX_NODES = 50_000


@dataclass(frozen=True, slots=True)
class _Meeting:
    day: int
    start: int
    end: int
    room: str
    # Inclusive ordinal range of actual occurrences. Both are None if undated.
    first: int | None
    last: int | None


@dataclass(frozen=True, slots=True)
class _Rule:
    minimum: int
    maximum: int
    allowed: frozenset[str]


@dataclass(slots=True)
class _Section:
    number: str
    code: str
    kind: str
    units: Decimal | None
    slots: tuple[_Meeting, ...]
    score_slots: tuple[_Meeting, ...]
    missing_time: bool
    rule: _Rule | None


def _code(value):
    return "".join(value.upper().split())


def _csv_slots(row):
    times, dates, rooms = (
        [item.strip() for item in row.get(key, "").split("|")]
        for key in ("time", "dates", "rooms")
    )
    count = len(dates) if len(times) == 1 else len(times)

    def pick(parts, index):
        if len(parts) == 1:
            return parts[0]
        return parts[index] if len(parts) == count else ""

    for i in range(count):
        clock = _TIME.fullmatch(pick(times, i))
        if not clock:
            yield None
            continue
        name, h1, m1, h2, m2 = clock.groups()
        span = _RANGE.fullmatch(pick(dates, i))
        yield {
            "day": 7 if name == "天" else _DAYS.index(name) + 1,
            "start": 60 * int(h1) + int(m1), "end": 60 * int(h2) + int(m2),
            "from": span[1] if span else "", "to": span[2] if span else "",
            "room": pick(rooms, i),
        }


def _meeting(item):
    if not isinstance(item, dict):
        return None
    day, start, end = (item.get(key) for key in ("day", "start", "end"))
    if not all(type(x) is int for x in (day, start, end)):
        return None
    if not (1 <= day <= 7 and 0 <= start < end < 1440):
        return None
    first = last = None
    left, right = item.get("from"), item.get("to")
    if all(isinstance(v, str) and re.fullmatch(_ISO, v) for v in (left, right)):
        try:
            lo, hi = date.fromisoformat(left), date.fromisoformat(right)
        except ValueError:
            pass
        else:
            if lo <= hi:
                first = lo.toordinal() + (day - lo.isoweekday()) % 7
                last = hi.toordinal() - (hi.isoweekday() - day) % 7
                if first > last:  # No occurrence of this weekday in the interval.
                    return None
    room = str(item.get("room") or "").strip()
    if room.casefold() in MISSING_LABELS:
        room = ""
    return _Meeting(day, start, end, room, first, last)


def _rule(raw):
    if not isinstance(raw, dict) or raw.get("status") != "known":
        return None
    low, high, numbers = (raw.get(k) for k in ("min_select", "max_select", "class_numbers"))
    if (type(low) is not int or type(high) is not int or not 0 <= low <= high
            or not isinstance(numbers, list) or not all(isinstance(n, str) and n for n in numbers)):
        return None
    return _Rule(low, high, frozenset(numbers))


def _section(row, check=None):
    items = row.get("meetings")
    if "meetings" not in row:
        items = _csv_slots(row)
    elif not isinstance(items, list):
        items = []
    slots = []
    for item in items:
        if check:
            check()
        slots.append(_meeting(item))
    kind = row.get("type", "").strip().upper()
    if kind in {"TUTORIAL", "辅导", "辅导班", "辅导课"}:
        kind = "TUT"
    elif kind in {"LECTURE", "讲课", "讲授"}:
        kind = "LEC"
    match = _UNITS.fullmatch(row.get("units", "").strip())
    unique = tuple(dict.fromkeys(m for m in slots if m))
    return _Section(
        row["number"], _code(row["code"]), kind,
        Decimal(match[1]) if match and isfinite(float(match[1])) else None,
        unique, _score_slots(unique),
        row.get("unknown_time") is True or not slots or None in slots,
        _rule(row.get("pairing")),
    )


def _overlap(a, b):
    """True for a collision, None for a potential collision, False otherwise."""
    if a.day != b.day or a.end <= b.start or b.end <= a.start:
        return False
    if a.first is None or b.first is None:
        return None
    return a.first <= b.last and b.first <= a.last


def _credits(groups):
    total = Decimal(0)
    unknown = []
    for code, sections in groups.items():
        values = {s.units for s in sections if s.units is not None}
        if len(values) > 1:
            values.discard(0)
        if values == {0} and any(s.kind != "TUT" and s.units is None for s in sections):
            # A zero-credit tutorial cannot establish its lecture's credit value.
            values.clear()
        if len(values) == 1:
            total += values.pop()
        else:
            unknown.append(code)
    return float(total), unknown


def _score_slots(slots):
    """Count overlapping runs of one section once, as in calendarMeetings."""
    if len(slots) < 2:
        return slots
    # Keep source order for ties and leave the original conflict checks intact.
    runs = list(slots)
    latest = {}
    dated = ((i, m) for i, m in enumerate(slots) if m.first is not None)
    for i, m in sorted(dated, key=lambda item: item[1].first):
        key = m.day, m.start, m.end, m.room
        j = latest.get(key)
        if j is None or runs[j].last < m.first:
            latest[key] = i
        else:
            if m.last > runs[j].last:
                runs[j] = replace(runs[j], last=m.last)
            runs[i] = None
    return tuple(m for m in runs if m is not None) if None in runs else slots


def _score(sections, preferences, check):
    prefs = preferences or {}

    def setting(key, default, maximum):
        value = prefs.get(key, default)
        return value if type(value) is int and 0 <= value <= maximum else default

    gap = setting("gap", 10, 1440)
    threshold = setting("early", 540, 1440)
    target = setting("freeDays", 2, 7)
    days = defaultdict(list)
    early = 0
    for section in sections:
        for slot in section.score_slots:
            days[slot.day].append(slot)
            early += slot.start < threshold

    # A weekly transition counts once even if it recurs all term. Re-evaluate
    # adjacency when a block starts/ends, without expanding every calendar day.
    short = set()
    for slots in days.values():
        dated = sorted((s for s in slots if s.first is not None), key=lambda s: s.start)
        changes = {d for s in dated for d in (s.first, s.last + 7)}
        for day in changes:
            check()
            active = [s for s in dated if s.first <= day <= s.last]
            for a, b in zip(active, active[1:]):
                if 0 <= b.start - a.end < gap and a.room and b.room and a.room != b.room:
                    short.add((a, b))
    free = 7 - len(days)
    score = 100 - 5 * early - 5 * len(short) - 10 * max(0, target - free)
    return {"freeDays": free, "early": early, "commutes": len(short), "score": score}


def _analyse(sections, preferences, check):
    groups = defaultdict(list)
    unknown, undated, conflicts, warnings = [], [], {}, []
    for s in sections:
        groups[s.code].append(s)
        if s.missing_time:
            unknown.append(s.number)
        if any(m.first is None for m in s.slots):
            undated.append(s.number)
    credits, unknown_credits = _credits(groups)
    if sections:
        warnings.append(_NOTICE)
    if unknown:
        warnings.append("上课时间缺失或无效：" + "、".join(unknown))
    if undated:
        warnings.append("教学日期待核：" + "、".join(undated))
    if any(not m.room for s in sections for m in s.slots):
        warnings.append("部分教室未知，通勤次数仅统计已知的换教室安排。")
    if unknown_credits:
        warnings.append("学分缺失或不一致，未计入合计：" + "、".join(unknown_credits))

    partial = not sections
    review = bool(unknown or undated or unknown_credits)
    hard = False

    def conflict(a, b, reason, *, possible=False):
        nonlocal hard
        hard |= not possible
        key = frozenset((a.number, b.number))
        if key in conflicts:
            conflicts[key]["reason"] += "，" + reason
        else:
            conflicts[key] = {"a": a.number, "b": b.number, "reason": reason}

    for code, group in groups.items():
        mains = [s for s in group if s.kind != "TUT"]
        tutorials = [s for s in group if s.kind == "TUT"]
        if not mains:
            partial = True
            warnings.append(f"{code} 只选了辅导班，缺少主班。")
        for a, b in combinations(mains, 2):
            if a.kind == b.kind:
                conflict(a, b, "同一课程的同类主班重复选择")
            else:
                review = True
                warnings.append(f"{code} 多种教学组件的组合要求待核。")
        for main in mains:
            rule = main.rule
            if rule is None:
                review = True
                warnings.append(f"{code} 班号 {main.number} 的辅导班配对未知，请核实。")
                continue
            for tut in tutorials:
                if tut.number not in rule.allowed:
                    conflict(main, tut, "该辅导班不在主班允许的配对范围内")
            if len(tutorials) < rule.minimum:
                partial = True
                warnings.append(f"{code} 班号 {main.number} 须选至少 {rule.minimum} 个辅导班。")
            if len(tutorials) > rule.maximum:
                conflict(main, tutorials[rule.maximum], f"该主班最多可选 {rule.maximum} 个辅导班")

    for a, b in combinations(sections, 2):
        check()
        certain, possible = "", ""
        for x in a.slots:
            check()
            for y in b.slots:
                hit = _overlap(x, y)
                if hit is True:
                    certain = f"周{_DAYS[x.day - 1]}上课时间冲突"
                    break
                if hit is None:
                    possible = f"周{_DAYS[x.day - 1]}上课时间可能冲突（日期待核）"
            if certain:
                break
        if certain or possible:
            conflict(a, b, certain or possible, possible=not certain)

    status = "infeasible" if hard else "partial" if partial else "review" if review else "feasible"
    return {
        "credits": credits, "unknownCredits": unknown_credits,
        "conflicts": list(conflicts.values()), "unknown": unknown, "unknownDates": undated,
        "warnings": warnings, "status": status, **_score(sections, preferences, check),
    }


def analyse(rows, preferences=None):
    """Check selected sections independently of the search, counting each number once.

    'unknown' is missing clock information. 'unknownDates' preserves weekly
    slots with missing ranges. A possible clash is advisory, never a hard veto.
    Soft counts cover seven weekdays. Defaults: gap=10 minutes, early=540
    minutes after midnight, freeDays=2. Deduct five points per early slot or
    short transfer and ten per missing free day, starting at 100.
    """
    unique = {row["number"]: row for row in rows}
    return _analyse([_section(r) for r in unique.values()], preferences, lambda: None)


class _Cutoff(Exception):
    """Unvisited branches remain. Nothing about impossibility can be inferred."""


class _SearchState:
    def __init__(self, timeout_ms):
        self.deadline = monotonic() + timeout_ms / 1000
        self.remaining = _MAX_NODES
        self.missing = set()
        self.uncertain = set()
        self.example = ""

    def check(self):
        if monotonic() >= self.deadline:
            raise _Cutoff("达到搜索时间上限，已保留通过校验的方案。")

    def visit(self):
        self.check()
        if self.remaining <= 0:
            raise _Cutoff("达到搜索节点上限，已保留通过校验的方案。")
        self.remaining -= 1


def _options(group, locks, state):
    """Lazily generate only same-course bundles consistent with locked numbers."""
    tutorials = {s.number: s for s in group if s.kind == "TUT"}
    pinned = sorted(locks.intersection(tutorials))
    main_locks = locks.difference(tutorials)
    fixed = tuple(tutorials[n] for n in pinned)
    for main in group:
        if main.kind == "TUT" or (main_locks and main_locks != {main.number}):
            continue
        state.visit()
        if main.rule is None:
            # Do not invent either a requirement or a choice for an unknown rule.
            state.uncertain.add(f"{main.code} 的辅导班配对待核，仅保留已锁定的辅导班。")
            yield (main, *fixed)
            continue
        rule = main.rule
        if len(fixed) > rule.maximum or not rule.allowed.issuperset(pinned):
            continue
        available = rule.allowed.intersection(tutorials)
        if rule.minimum > len(available) or (rule.maximum and available != rule.allowed):
            state.missing.add(f"{main.code} 主班 {main.number} 的辅导班候选不完整。")
        extra = [tutorials[n] for n in sorted(available.difference(pinned))]
        low = max(0, rule.minimum - len(fixed))
        high = min(len(extra), rule.maximum - len(fixed))
        for size in range(low, high + 1):
            for more in combinations(extra, size):
                yield (main, *fixed, *more)


def _clashes(prefix, batch, state):
    """Search pruning uses only definite timetable contradictions."""
    for i, current in enumerate(batch):
        for other in chain(prefix, islice(batch, i)):
            state.check()
            for x in current.slots:
                state.check()
                if any(_overlap(x, y) is True for y in other.slots):
                    if not state.example:
                        state.example = (
                            f"候选组合中，班号 {other.number} 与 {current.number}"
                            f" 在周{_DAYS[x.day - 1]}上课时间冲突。"
                        )
                    return True
    return False


def _search(domains, preferences, state):
    # Explicit stack keeps the search bounded even for huge requests. Each
    # iterator represents one course, and each cut restores its parent's prefix.
    def options(i):
        group, locks = domains[i]
        return _options(group, locks, state)

    requested = {group[0].code for group, _ in domains}
    required = set().union(*(pins for _, pins in domains))
    stack = [options(0)]
    selected = []
    cuts = [0]
    while stack:
        state.check()
        del selected[cuts[-1]:]
        batch = next(stack[-1], None)
        if batch is None:
            stack.pop()
            cuts.pop()
            continue
        state.visit()
        if _clashes(selected, batch, state):
            continue
        selected.extend(batch)
        if len(stack) < len(domains):
            cuts.append(len(selected))
            stack.append(options(len(stack)))
            continue

        # Validate the entire selection independently, including cardinalities,
        # memberships and every pair of meetings, before ranking a result.
        numbers = [s.number for s in selected]
        chosen = set(numbers)
        mains = [s.code for s in selected if s.kind != "TUT"]
        if len(mains) != len(requested) or set(mains) != requested:
            continue
        if len(chosen) != len(numbers) or not required <= chosen:
            continue
        analysis = _analyse(selected, preferences, state.check)
        if analysis["status"] in {"feasible", "review"}:
            yield {"numbers": numbers, "analysis": analysis}


def _rank(plan):
    analysis = plan["analysis"]
    return (analysis["status"] != "feasible", -analysis["score"], plan["numbers"])


def solve(rows, codes, locks=None, preferences=None, *, limit=8, timeout_ms=1200):
    """Find up to limit plans. A lock also requests its course if omitted.

    Missing courses may leave plans for the available subset (partial). Missing
    locks never get dropped. On timeout, only already checked plans are returned.
    Truncation also reports an exhaustive result set larger than the display limit.
    """
    if type(limit) is not int or limit <= 0:
        raise ValueError("方案数量上限须为正整数")
    state = _SearchState(timeout_ms)
    plans, warnings = [], []
    truncated = False

    def result(status):
        return {"status": status, "plans": plans, "warnings": warnings, "truncated": truncated}

    try:
        state.check()
        requested = dict.fromkeys(_code(c) for c in codes)
        catalog = defaultdict(list)
        owner = {}
        for row in rows:
            state.check()
            code, number = _code(row["code"]), row["number"]
            if number in owner:
                warnings.append(f"班号 {number} 重复，无法唯一定位教学班。")
                return result("review")
            catalog[code].append(row)
            owner[number] = code
        pinned = defaultdict(set)
        for number in locks or ():
            if number not in owner:
                warnings.append(f"未找到锁定班号 {number}，请核对快照。")
                return result("partial")
            code = owner[number]
            if code not in requested:
                requested[code] = None
                warnings.append(f"锁定班号 {number} 已将 {code} 加入排课范围。")
            pinned[code].add(number)

        domains = []
        for code in requested:
            group = []
            for row in catalog[code]:
                state.check()
                section = _section(row, state.check)
                if section.missing_time or any(m.first is None for m in section.slots):
                    state.uncertain.add(f"{code} 有教学时间或日期待核。")
                group.append(section)
            if not any(s.kind != "TUT" for s in group):
                state.missing.add(f"{code} 缺少主班候选。")
                if pinned[code]:
                    warnings.extend(sorted(state.missing))
                    return result("partial")
                continue
            domains.append((group, pinned[code]))
        if not domains:
            warnings.extend(sorted(state.missing) or ["尚未指定要排的课程。"])
            return result("partial")
        partial = bool(state.missing)
        domains.sort(key=lambda item: len(item[0]))
        for plan in _search(domains, preferences, state):
            insort(plans, plan, key=_rank)
            if len(plans) > limit:
                truncated = True
                plans.pop()
        state.check()
    except _Cutoff as exc:
        truncated = True
        warnings.append(str(exc))
        warnings.extend(sorted(state.missing))
        return result("timeout")

    warnings.extend(sorted(state.missing))
    if plans:
        if any(plan["analysis"]["status"] == "review" for plan in plans):
            warnings.append("部分方案含待核项，请查看各方案的分析。")
        return result("partial" if partial else plans[0]["analysis"]["status"])
    if state.example:
        warnings.append(state.example)
    if state.missing:
        return result("partial")
    if state.uncertain:
        warnings.extend(sorted(state.uncertain))
        return result("review")
    warnings.append("已遍历全部候选，无法同时满足锁班、配对和上课时间约束。")
    return result("infeasible")
