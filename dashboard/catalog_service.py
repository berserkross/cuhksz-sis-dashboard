"""Small, local-only catalog API. Catalog records never change a term snapshot."""
import base64
import binascii
import hashlib

from . import catalog


def request(store, payload):
    action = payload.get("action")
    if action == "browse":
        args = {k: v for k, v in payload.items() if k != "action"}
        if set(args) - {"q", "subject", "offset", "limit", "code", "synthetic"}:
            raise ValueError("不支持该目录筛选条件")
        with store.db() as db:
            db.execute("BEGIN")
            return catalog.browse(db, **args)
    required = {"action", "file"}
    if action == "import":
        required.add("digest")
    if (action not in ("import", "preview") or set(payload) != required
            or not isinstance(payload["file"], str)):
        raise ValueError("请先选择课程目录 JSON 文件")
    try:
        raw = base64.b64decode(payload["file"], validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("请重新选择课程目录文件") from None
    rows = catalog.parse_catalog(raw)
    digest = hashlib.sha256(raw).hexdigest()
    if len({r["synthetic"] for r in rows}) != 1:
        raise ValueError("演示目录和正式目录请分别导入")
    if action == "preview":
        return dict(count=len(rows), courses=len({r["code"] for r in rows}),
                    digest=digest, synthetic=rows[0]["synthetic"])
    if payload["digest"] != digest:
        raise ValueError("目录文件已变化，请重新预览")
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE")
        return catalog.save_catalog(db, rows, "file")
