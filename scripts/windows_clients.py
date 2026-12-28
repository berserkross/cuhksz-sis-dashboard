"""Print a Windows MCP fragment to stdout. Never read or edit client settings."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
FILES = {"codex": "codex.toml", "dsh": "dsh.cordis.yml", "claude": "claude.json"}


def render(client, root=ROOT):
    template = (ROOT / "templates" / "windows" / FILES[client]).read_text(encoding="utf-8")
    paths = {"PYTHON": Path(sys.executable).absolute(), "CLI": root.absolute() / "cli.py"}
    if any(not p.is_file() for p in paths.values()):
        raise ValueError("Missing Python executable or cli.py")
    # JSON string escapes work in TOML basic strings and YAML flow style too.
    return re.sub(r'"@(CLI|PYTHON)@"', lambda m: json.dumps(str(paths[m[1]]), ensure_ascii=False),
                  template)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", choices=FILES)
    print(render(parser.parse_args().client), end="")
