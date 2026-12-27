"""Keep source time distinct from local installation time, including old imports."""
from datetime import datetime
import re


def source_time(value, warnings):
    if (not isinstance(warnings, list) or any(
            isinstance(w, str) and w.startswith("缺少快照采集时间") for w in warnings)):
        return ""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d[0-9T :.+Z-]{0,32}", value):
        return ""
    try:
        datetime.fromisoformat(value)
    except (ValueError, OverflowError):
        return ""
    return value
