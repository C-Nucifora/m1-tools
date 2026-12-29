#!/usr/bin/env bash
# Exercise both the offline plan and exact PR head matching without a token.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export PATH="$work:$PATH"
cat >"$work/gh" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
[[ "$1" = api ]]
if [[ -n "${FAIL_API:-}" ]]; then exit 1; fi
case "$2" in
  *'/pulls?state=open&per_page=100')
    [[ "$3 $4" = '--paginate --slurp' ]]
    echo '[[{"number":1,"head":{"sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},"draft":false}],
    [{"number":2,"head":{"sha":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"},"draft":true},
    {"number":3,"head":{"sha":"cccccccccccccccccccccccccccccccccccccccc"},"draft":false}]]'
    ;;
  repos/example/m1-test/contents/Cargo.toml?ref=*)
    [[ "$3 $4" = '-H Accept: application/vnd.github.raw' ]]
    echo '[target."cfg(unix)".dependencies]'
    case "$2" in
      *a) echo 'alias={package="m1-core",git="https://github.com/example/m1-core.git",tag="v1.0.1"}' ;;
      *b) echo 'alias={package="m1-core",git="https://github.com/example/m1-core.git",tag="v2.0.0"}' ;;
      *c) echo 'alias={package="m1-core",git="https://github.com/fork/m1-core.git",tag="v2.0.0"}' ;;
    esac
    ;;
  repos/example/m1-ci/contents/tools.env?ref=*)
    if [[ -n "${BAD_ENV:-}" ]]; then
      echo 'M1_TEST_VERSION=$(exit 5)'
    elif [[ "$2" = *a ]]; then
      echo 'M1_TEST_VERSION=v2.0.0 # ready'
    else
      echo 'M1_TEST_VERSION=v1.0.0'
    fi
    ;;
  *) exit 2 ;;
esac
STUB
chmod +x "$work/gh"
python3 -I - "$work" <<'PY'
import json
import os
from pathlib import Path
import subprocess
import sys
work = Path(sys.argv[1])
bom = work / "bom.json"

def repo(name, dep=None, merged=False, released=True):
    deps = {dep: "v1.0.0"} if dep else {}
    return dict(name=name, slug=f"example/{name}", release_tag="v2.0.0" if released else "",
                released_pins=deps, main_pins={dep: "v2.0.0"} if merged else deps)

def run(*args, failure=False, **env):
    cmd = ["python3", "-I", "scripts/release-plan.py", str(bom), *args]
    result = subprocess.run(cmd, env=dict(os.environ, **env), capture_output=True, text=True)
    assert (result.returncode != 0) == failure, (result.stdout, result.stderr)
    if failure:
        assert not result.stdout
    return result.stdout

rows = [repo("m1-ci", "m1-test"), repo("m1-test", "m1-core"), repo("m1-core"),
        repo("m1-merged", "m1-core", merged=True), repo("m1-new", "m1-test", released=False)]
bom.write_text(json.dumps({"repos": rows}))
assert "unverified" in run(FAIL_API="1")
plan = json.loads(run("--pulls", "--json"))
first, second = plan["stages"]
merged, pending = first
assert merged["updates"][0]["state"] == "awaiting release"
assert pending["updates"][0]["pulls"] == [dict(number=2, head="b"*40, draft=True)]
assert second[0]["updates"][0]["pulls"] == [dict(number=1, head="a"*40, draft=False)]
markdown = run("--pulls")
assert "Open PRs cover 2" in markdown
assert "https://github.com/example/m1-test/pull/2) (draft)" in markdown
assert "https://github.com/example/m1-ci/pull/1)" in markdown
assert "m1-new" not in markdown
run("--pulls", failure=True, FAIL_API="1")
run("--pulls", failure=True, BAD_ENV="1")
result = subprocess.run(["bash","scripts/check-skew.sh",str(bom)], capture_output=True, text=True)
assert result.returncode == 1 and "m1-test v2.0.0 pins m1-core" in result.stdout
core, tc = repo("m1-core"), repo("m1-typecheck", "m1-core")
can, ci = repo("m1-can", "m1-typecheck"), repo("m1-ci", "m1-typecheck")
can["released_pins"]["m1-core"] = "v1.0.0"
ci["released_pins"]["m1-can"] = "v2.0.0"
evaluator = repo("m1-eval", "m1-typecheck")
evaluator["released_pins"]["m1-can"] = "v2.0.0"
shared = [core, tc, can, ci, evaluator]
bom.write_text(json.dumps({"repos": shared}))
def blockers():
    report = json.loads(run("--json"))
    return [(r["repository"], u["dependency"], u["requires_release"])
            for stage in report["stages"] for r in stage for u in r["updates"]
            if u["requires_release"]]
assert blockers() == [
    ("example/m1-can", "m1-core", dict(name="m1-typecheck", release="v2.0.0", pin="v1.0.0")),
    ("example/m1-ci", "m1-typecheck", dict(name="m1-can", release="v2.0.0", pin="v1.0.0")),
    ("example/m1-eval", "m1-typecheck", dict(name="m1-can", release="v2.0.0", pin="v1.0.0")),
]
assert run().count("Wait for `m1-can`") == 2
tc["released_pins"]["m1-core"] = "v2.0.0"
can["main_pins"] = {**can["released_pins"], "m1-typecheck": "v2.0.0"}
bom.write_text(json.dumps({"repos": shared}))
assert [item[0] for item in blockers()] == ["example/m1-ci", "example/m1-eval"]
can["released_pins"]["m1-typecheck"] = "v2.0.0"
bom.write_text(json.dumps({"repos": shared}))
assert not blockers()
for invalid in ([], rows + rows[:1], [repo("a","b"),repo("b","a")],
                [repo("test", "unknown")], [repo("invalid/owner")]):
    bom.write_text(json.dumps({"repos": invalid}))
    run(failure=True)
bom.write_text(json.dumps({"repos": [repo("m1-core")]}))
assert "All released internal pins match" in run("--pulls", FAIL_API="1")
print("Release stages, immutable PR heads, draft and fork matching, and skew guard passed")
PY
