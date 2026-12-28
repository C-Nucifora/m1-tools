#!/usr/bin/env bash
# Verify the released-graph acceptance test refuses a partial file list and
# distinguishes the intended diagnostic from an unrelated process failure.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cat > "$tmp/type checker" <<'PY'
#!/usr/bin/env python3
import json
import os
import pathlib
import sys

assert sys.argv[1:5] == ["--project", "./Project.m1prj", "--format", "json"]
scripts = [pathlib.Path(f) for f in sys.argv[5:]]
assert scripts and sorted(scripts) == sorted(pathlib.Path("Scripts").glob("*.m1scr"))
mode = os.environ["MODE"]
rows = []
bad = False
for file in scripts:
    diagnostics = []
    if "Missing Output" in file.read_text() and mode != "ignored":
        bad = True
        diagnostics.append({"code": "T031" if mode != "wrong" else "T002"})
    rows.append({"path": str(file), "syntax_errors": [], "diagnostics": diagnostics})
if mode == "partial":
    rows.pop()
print(json.dumps({"files": rows, "summary": {"files": len(rows), "errors": int(bad)}}))
sys.exit(2 if mode == "broken" and bad else int(bad))
PY
chmod +x "$tmp/type checker"
MODE=good python3 "$here/check-acceptance.py" "$tmp/type checker"
for mode in ignored wrong partial broken; do
  if MODE="$mode" python3 "$here/check-acceptance.py" "$tmp/type checker" >/dev/null 2>&1; then
    echo "accepted a checker in mode $mode" >&2
    exit 1
  fi
done
