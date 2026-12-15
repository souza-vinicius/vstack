#!/usr/bin/env python3
"""Read a Git patch from stdin and emit RIGHT-side path:line pairs or JSON."""
import argparse
import codecs
import json
import re
import sys

HUNK = re.compile(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def resolve(lines, include_context=False):
    path = None
    remaining = 0
    for raw in lines:
        if raw.startswith(b"diff --git "):
            remaining = 0
            path = None
        elif raw.startswith(b"\\ "):
            continue
        elif remaining:
            # Even "+++ b/..." is source text inside a hunk.
            if raw.startswith((b"+", b" ")):
                if path and (include_context or raw.startswith(b"+")):
                    yield {"path": path, "line": number}
                number += 1
                remaining -= 1
        elif raw.startswith(b"+++ "):
            name = raw[4:].rstrip(b"\r\n").split(b"\t", 1)[0]
            if name.startswith(b'"') and name.endswith(b'"'):
                name = codecs.escape_decode(name[1:-1])[0]
            path = None if name == b"/dev/null" else name.removeprefix(b"b/").decode(
                "utf-8", "surrogateescape"
            )
        elif match := HUNK.match(raw):
            number = int(match[1])
            remaining = int(match[2] or 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-context", action="store_true")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args()
    rows = resolve(sys.stdin.buffer, args.include_context)
    if args.format == "json":
        print(json.dumps(list(rows)))
    else:
        for row in rows:
            print(f"{row['path']}:{row['line']}")
