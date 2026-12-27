"""Offline, allow-listed conversion of static and version 3 course snapshots."""

import json
import math
import re
from datetime import date, datetime

_LIMIT = 12 * 1024 * 1024
_DAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
_ISO = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_STAMP = _ISO + (r"[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?"
                 r"(?:Z|[+-][0-9]{2}:[0-5][0-9])?")
_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\u202a-\u202e\u2066-\u2069]|<[/!a-zA-Z]")
_STATUS = {
    "open": "open", "开放": "open", "開放": "open", "可选": "open",
    "closed": "closed", "关闭": "closed", "關閉": "closed", "已满": "closed",
    "waitlist": "waitlist", "waitlisted": "waitlist", "wait list": "waitlist",
    "候补": "waitlist", "候補": "waitlist", "等候名单": "waitlist",
}


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON 字段重复")
        if key in ("__proto__", "prototype", "constructor"):
            raise ValueError("JSON 字段名不安全")
        result[key] = value
    return result


def _load(raw):
    if not isinstance(raw, bytes) or len(raw) > _LIMIT:
        raise ValueError("需要不超过 12 MiB 的 JSON 文件")
    # Limit highly compact collections before the decoder allocates Python objects.
    if raw.count(b"[") + raw.count(b"{") > 250000 or raw.count(b",") > 750000:
        raise ValueError("JSON 结构过于复杂")
    try:
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object)
    except (ValueError, RecursionError, OverflowError):
        raise ValueError("JSON 编码、格式、嵌套或重复字段异常") from None

    def check(value, depth):
        if depth > 32:
            raise ValueError("JSON 嵌套过深")
        if isinstance(value, dict):
            for key, v in value.items():
                check(key, depth + 1)
                check(v, depth + 1)
        elif isinstance(value, list):
            for v in value:
                check(v, depth + 1)
        elif isinstance(value, str):
            if len(value) > 16384 or _BAD.search(value):
                raise ValueError("JSON 文本过长或含不安全字符")
        elif isinstance(value, float) and not math.isfinite(value):
            raise ValueError("JSON 数字无效")

    check(doc, 0)
    return _dict(doc)


def _dict(value):
    if not isinstance(value, dict):
        raise ValueError("快照对象结构无效")
    return value


def _list(value, limit=20000):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError("列表格式或数量无效")
    return value


def _text(value, required=False, limit=4096):
    if value is None and not required:
        return ""
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError("文本字段缺失、过长或类型无效")
    return value.strip()


def _number(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9]{1,7}", value):
        raise ValueError("教学班号必须是数字字符串")
    return value


def _quantity(value, units=False):
    if value is None or value == "":
        return ""
    pattern = r"[0-9]{1,2}(?:\.[0-9]+)?" if units else r"[0-9]{1,6}"
    if (type(value) not in (str, int, float) or len(str(value)) > 32
            or not re.fullmatch(pattern, str(value))):
        raise ValueError("学分、容量或人数无效")
    return str(value)


def _date(value, stamp=False):
    value = _text(value, limit=64)
    if not value:
        return ""
    try:
        if re.fullmatch(_ISO, value):
            return date.fromisoformat(value).isoformat()
        if stamp and re.fullmatch(_STAMP, value):
            datetime.fromisoformat(value)
            return value
    except ValueError:
        pass
    raise ValueError("日期或采集时间无效")


def _range(value):
    value = _text(value, limit=80)
    if not value or value.lower() in ("tba", "tbd", "待定"):
        return "", ""
    parts = re.split(r"\s+[-–—]\s+", value)
    if len(parts) == 2:
        for fmt in ("%m/%d/%Y", "%Y/%m/%d", "%Y-%m-%d"):
            try:
                start, end = (datetime.strptime(p, fmt).date().isoformat() for p in parts)
            except ValueError:
                continue
            if start <= end:
                return start, end
    raise ValueError("教学日期范围无效")


def _minutes(value, static):
    if value is None or value == "":
        return None
    if static:
        match = re.fullmatch(r"([0-9]{1,2}):([0-5][0-9])", _text(value))
        if not match:
            raise ValueError("上课时刻格式无效")
        value = int(match[1]) * 60 + int(match[2])
    if type(value) is not int or not 0 <= value < 1440:
        raise ValueError("上课分钟数无效")
    return value


def _clock(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _join(values):
    return _text(" | ".join(dict.fromkeys(v for v in values if v)))


def _schedule(section, static, default_dates):
    records = _list(section.get("meetings", []), 128)
    meetings, times, dates, rooms, teachers = [], [], [], [], []
    base_room = _text(section.get("room"))
    base_teacher = _text(section.get("instructor"))
    missing = False
    for item in records:
        m = _dict(item)
        room = _text(m.get("room")) or base_room
        teachers.append(_text(m.get("instructor")) or base_teacher)
        if static:
            day = _text(m.get("day"))
            if day and day not in _DAYS:
                raise ValueError("星期无效")
            days = [_DAYS.index(day) + 1] if day else []
            start, end = (_minutes(m.get(k), True) for k in ("start", "end"))
            left, right = default_dates
        else:
            days = _list(m.get("weekdays", []), 7)
            if any(type(d) is not int or not 1 <= d <= 7 for d in days) or len(set(days)) != len(days):
                raise ValueError("星期无效或重复")
            start, end = (_minutes(m.get(k), False) for k in ("start_minutes", "end_minutes"))
            left, right = _date(m.get("start_date")), _date(m.get("end_date"))
            if left and right and left > right:
                raise ValueError("教学日期顺序无效")
        if start is not None and end is not None and start >= end:
            raise ValueError("上课时间顺序无效")
        span = f"{left} - {right}" if left and right else ""
        if not days or start is None or end is None:
            missing = True
            times.append("时间待定")
            rooms.append(room)
            dates.append(span)
            continue
        for day in days:
            meetings.append({"day": day, "start": start, "end": end, "room": room,
                             "from": left, "to": right})
            times.append(f"周{'一二三四五六日'[day-1]} {_clock(start)} - {_clock(end)}")
            rooms.append(room)
            dates.append(span)
        if len(meetings) > 128:
            raise ValueError("单班上课时段过多")

    def aligned(values):
        if len(set(values)) <= 1:
            return values[0] if values else ""
        return _text(" | ".join(values))

    fallback = " - ".join(default_dates) if all(default_dates) else ""
    result = dict(meetings=meetings, time=_text(" | ".join(times)),
                  dates=aligned(dates) if records else fallback,
                  rooms=aligned(rooms) if records else base_room,
                  teachers=_join(teachers) if records else base_teacher)
    if missing:
        result["unknown_time"] = True
    return result


def _pairing(value):
    if value is None:
        return None
    rule = _dict(value)
    status = rule.get("status")
    if status == "unknown":
        if (any(rule.get(k) is not None for k in ("min_select", "max_select"))
                or rule.get("class_numbers") not in (None, [])):
            raise ValueError("未知配对不能指定选择条件")
        return dict(status="unknown", min_select=None, max_select=None, class_numbers=[])
    low, high = rule.get("min_select"), rule.get("max_select")
    numbers = [_number(n) for n in _list(rule.get("class_numbers"), 512)]
    if (status != "known" or type(low) is not int or type(high) is not int
            or not 0 <= low <= high <= len(numbers) or len(set(numbers)) != len(numbers)):
        raise ValueError("配对数量、状态或班号无效")
    return dict(status=status, min_select=low, max_select=high, class_numbers=numbers)


def _components(detail):
    result = []
    for entry in _list(detail.get("components", []), 128):
        entry = _dict(entry)
        required = entry.get("required")
        if required is not None and type(required) is not bool:
            raise ValueError("课程组成的必选标记无效")
        result.append(dict(type=_text(entry.get("type"), True), label=_text(entry.get("label")),
                           required=required))
    return result


def _requirements(detail, static):
    if not static:
        req = _dict(detail.get("enrollment_requirements", {}))
        return _text(req.get("raw_text"))
    raw = _text(detail.get("requirements_text"))
    if raw:
        return raw
    return _join(_text(_dict(r).get("text")) for r in _list(detail.get("requirements", []), 128))


def _subject(value):
    value = _text(value, True, 10).upper()
    if not re.fullmatch("[A-Z]{2,10}", value):
        raise ValueError("学科代码无效")
    return value


def _course(item, static):
    course = item if static else _dict(item.get("course"))
    display = _text(course.get("code" if static else "course_code"), True, 64)
    code = "".join(display.split()).upper()
    match = re.fullmatch("([A-Z]{2,10})([0-9]{3,6}[A-Z]{0,3})", code)
    if not match:
        raise ValueError("课程代码无效")
    if "subject" in course and _subject(course["subject"]) != match[1]:
        raise ValueError("学科和课程代码不匹配")
    if "catalog" in course and _text(course["catalog"], True).upper() != match[2]:
        raise ValueError("课程编号和课程代码不匹配")
    detail = course.get("detail") if static else course
    detail = {} if detail is None else _dict(detail)
    info = dict(display_code=display, title=_text(course.get("title"), True),
                description=_text(detail.get("description")), units=_quantity(detail.get("units"), True),
                requirements=_requirements(detail, static), components=_components(detail))
    if static:
        info["sample_section"] = _text(detail.get("sample_section"), limit=128)
        for key in ("grading", "instruction_mode", "medium_of_instruction"):
            info[key] = _text(detail.get(key))
    return code, match[1], info


def _role(component):
    kind = component.upper()
    if kind in ("LEC", "LECTURE", "讲课", "讲授"):
        return "lecture"
    if kind in ("TUT", "TUTORIAL", "辅导", "辅导课", "辅导班"):
        return "tutorial"
    return "other"


def _sections(item, static, code, course, seen, numbers):
    sections = _list(item.get("sections"))
    if not sections or len(numbers) + len(sections) > 20000:
        raise ValueError("教学班为空或总数超出限制")
    sample = course.get("sample_section")
    dates = _range(item["detail"].get("class_dates")) if sample else ("", "")
    roles, identities, rows = {}, set(), []
    matched = False
    for section in sections:
        s = _dict(section)
        number = _number(s.get("class_number"))
        name = _text(s.get("section"), True, 128)
        component = _text(s.get("type" if static else "component"), True, 64)
        role = _role(component)
        if "kind" in s and s["kind"] != role:
            raise ValueError("教学班类型与分类不匹配")
        identity = (name.upper(), component.upper())
        if number in numbers or identity in identities:
            raise ValueError("班号或同课班次重复")
        roles[number] = role
        identities.add(identity)
        numbers.add(number)
        representative = sample in (number, f"{name}-{component}({number})")
        matched |= representative
        raw = _text(s.get("status"), limit=128)
        row = dict(code=code, display_code=course["display_code"], title=course["title"],
                   number=number, section=name, type=component, raw_status=raw,
                   status=_STATUS.get(raw.casefold(), "unknown"),
                   enrolled=_quantity(s.get("enrolled")), capacity=_quantity(s.get("capacity")),
                   units=course["units"], seen=seen,
                   requirements=course["requirements"] if not static or representative else "",
                   pairing=_pairing(s.get("tutorial_selection")))
        row.update(_schedule(s, static, dates if representative else ("", "")))
        rows.append(row)
    if sample and not matched:
        raise ValueError("代表班与本课教学班不匹配")
    # Check only after indexing the entire offering. A tutorial may precede its lecture.
    for row in rows:
        rule = row["pairing"]
        if rule is not None and (roles[row["number"]] != "lecture"
                                 or any(roles.get(n) != "tutorial" for n in rule["class_numbers"])):
            raise ValueError("配对必须从主课指向同一课程中有效的辅导班")
    if not course["components"]:
        course["components"] = [dict(type=t, label="", required=None)
                                for t in dict.fromkeys(r["type"] for r in rows)]
    return rows


def parse_json(raw: bytes, expected_term: str | None = None) -> dict:
    """Return a JSON-serializable snapshot, or raise ValueError without quoting the input."""
    return convert_document(_load(raw), expected_term)


def convert_document(doc, expected_term=None):
    """Convert a checked object from _load without parsing the same file twice."""
    static = "courses" in doc and "offerings" not in doc and "schema_version" not in doc
    v3 = ("offerings" in doc and "courses" not in doc
          and type(doc.get("schema_version")) is int and doc["schema_version"] == 3)
    if "version" in doc or not (static or v3):
        raise ValueError("不支持的 JSON 快照格式或版本")
    term = doc.get("term_code" if static else "term")
    if not isinstance(term, str) or not re.fullmatch("[0-9]{4}", term):
        raise ValueError("学期号必须为四位数字字符串")
    if expected_term is not None and term != expected_term:
        raise ValueError("快照学期与所选学期不符")
    if not static and doc.get("term_code", term) != term:
        raise ValueError("快照学期字段不一致")
    label = _text(doc.get("term" if static else "term_label"), limit=256) or term
    origin = _dict(doc.get("provenance", {})) if static else doc
    source = _text(origin.get("source"), limit=512) or ("static" if static else "v3")
    synthetic = doc.get("synthetic", False)
    if type(synthetic) is not bool:
        raise ValueError("合成数据标识无效")
    synthetic = synthetic or source.casefold().startswith("synthetic")
    observed = _date(doc.get("snapshot_date" if static else "collected_at"), stamp=not static)
    subjects = dict.fromkeys(_subject(s) for s in _list(doc.get("subjects", [])))
    per_subject = {} if static else {
        _subject(k): _date(_dict(v).get("at"), stamp=True)
        for k, v in _dict(doc.get("per_subject", {})).items()
    }
    entries = _list(doc["courses" if static else "offerings"])
    if not entries or ("count" in doc and (type(doc["count"]) is not int or doc["count"] != len(entries))):
        raise ValueError("快照为空或课程总数不符")
    courses, rows, numbers, warnings = {}, [], set(), []
    for entry in entries:
        item = _dict(entry)
        code, subject, info = _course(item, static)
        if code in courses:
            raise ValueError("规范化后课程代码重复")
        courses[code] = info
        subjects[subject] = None
        seen = per_subject.get(subject) or observed
        rows.extend(_sections(item, static, code, info, seen, numbers))
    if static:
        warnings.append("静态详情仅代表样本班，不能据此判断其他班的日期、资格或余位。")
    if not observed:
        observed = date.today().isoformat()
        warnings.append("缺少快照采集时间，observed 使用本地导入日期，未补写教学班采集时间。")
    if any(r["status"] == "unknown" for r in rows):
        warnings.append("部分教学班状态未知，不能视为开放。")
    if any(not r["meetings"] or r.get("unknown_time") for r in rows):
        warnings.append("部分教学班时间待定，冲突检查可能不完整。")
    return dict(term=term, label=label, source=source, format="static" if static else "v3",
                observed=observed, subjects=list(subjects), rows=rows, synthetic=synthetic,
                warnings=warnings, courses=courses)
