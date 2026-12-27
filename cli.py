"""Read-only JSON CLI. No client setup or database initialization.

python -B cli.py --schema          # inspect tools without opening a database
python -B cli.py list_terms
python -B cli.py search_classes '{"snapshot_id":1,"q":"ABC 1001H"}'
python -B cli.py get_section -    # read arguments from stdin
python -B cli.py                  # stdin JSON object with name and args
python -B cli.py mcp              # newline-delimited MCP over stdio
"""
import sys

from dashboard.mcp import DATABASE, MAX_INPUT, list_tools, parse_json, serve, write_json
from dashboard.queries import execute


def main(argv=None, *, db_path=DATABASE, stdin=None, stdout=None):
    argv = sys.argv[1:] if argv is None else argv
    source = stdin if stdin is not None else sys.stdin.buffer
    sink = stdout if stdout is not None else sys.stdout.buffer
    if argv in (["--schema"], ["--help"], ["-h"]):
        write_json(sink, {"tools": list_tools()})
        return 0
    if argv == ["mcp"]:
        serve(db_path, source, sink)
        return 0
    try:
        if not argv:
            request = parse_json(source.read(MAX_INPUT + 1))
            if (not isinstance(request, dict) or "name" not in request
                    or request.keys() - {"name", "args"}):
                raise ValueError("需要包含 name 和可选 args 的 JSON 对象")
            name, args = request["name"], request.get("args", {})
        elif len(argv) in (1, 2):
            name, args = argv[0], {}
            if len(argv) == 2:
                raw = source.read(MAX_INPUT + 1) if argv[1] == "-" else argv[1].encode("utf-8")
                args = parse_json(raw)
        else:
            raise ValueError("用法为 cli.py 工具名 [JSON] 或 cli.py mcp")
        data = execute(db_path, name, args)
    except ValueError as exc:
        write_json(sink, {"error": str(exc)})
        return 2
    write_json(sink, data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
