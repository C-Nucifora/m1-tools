#!/usr/bin/env python3
"""Run the same synthetic M1 scripts through the formatter, linter and type checker."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = ("m1-fmt", "m1-lint", "m1-typecheck")
SOURCE = "Update.m1scr"
TYPE_RULES = "T002,T030,T064,T065,T085"


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, help="look for tools in DIR instead of PATH")
    parser.add_argument(
        "--candidate",
        action="append",
        default=[],
        metavar="TOOL=PATH",
        help="override one executable, repeat for multiple tools",
    )
    parser.add_argument("--strict", action="store_true", help="include candidate-only cases")
    args = parser.parse_args()
    candidates = {}
    for item in args.candidate:
        name, _, value = item.partition("=")
        if name not in TOOLS or not value or name in candidates:
            parser.error(f"expected a unique TOOL=PATH for one of {', '.join(TOOLS)}")
        candidates[name] = Path(value)
    tools = {}
    for name in TOOLS:
        if name in candidates:
            path = candidates[name]
        else:
            search = str(args.bin_dir.resolve()) if args.bin_dir else None
            path = shutil.which(name, path=search)
        if not path or not Path(path).is_file() or not os.access(path, os.X_OK):
            parser.error(f"cannot run {name} at {path or args.bin_dir or 'PATH'}")
        tools[name] = Path(path).resolve()
    return tools, args.strict


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run(tool, cwd, *args, status=0):
    env = os.environ.copy()
    for key in ("M1_PROJECT", "M1_CONFIG", "M1_MODULES_PATH", "M1_CORPUS_PATH"):
        env.pop(key, None)
    result = subprocess.run([tool, *args], cwd=cwd, env=env, capture_output=True, check=False)
    if result.returncode != status:
        error = result.stderr.decode(errors="replace").strip()
        output = result.stdout.decode(errors="replace").strip()
        raise ValueError(
            f"{tool.name} exited {result.returncode}, expected {status}\n{error}\n{output}"
        )
    return result.stdout


def check_report(tool, cwd, rules, expected, syntax, *, whole=False):
    args = ["--format", "json", "--select", rules]
    if whole:
        args.extend(["--project", "Project.m1prj"])
    else:
        args.append(SOURCE)
    # L014 and opt-in T064 are warnings and do not fail their CLIs.
    errors = bool(syntax or set(expected) - {"L014", "T064"})
    report = json.loads(run(tool, cwd, *args, status=int(errors)))
    files = report["files"]
    paths = [Path(f["path"]).name for f in files]
    wanted = ["Scale.m1scr", SOURCE] if whole else [SOURCE]
    require(sorted(paths) == wanted, f"{tool.name} checked {paths}, expected {wanted}")
    for file, name in zip(files, paths):
        spans = [[d["byte_range"]["start"], d["byte_range"]["end"]] for d in file["syntax_errors"]]
        want_spans = syntax if name == SOURCE else []
        require(spans == want_spans, f"{tool.name} syntax spans {spans}, expected {want_spans}")
        codes = sorted(d["code"] for d in file["diagnostics"])
        wanted_codes = sorted(expected) if name == SOURCE else []
        require(codes == wanted_codes, f"{tool.name} reported {codes}, expected {wanted_codes}")
    require(not report.get("project"), f"unexpected project diagnostics {report.get('project')}")


def check_case(tools, cwd, case, strict):
    script = cwd / SOURCE
    raw = (case["source"] + "\n").encode()
    canonical = (case.get("formatted", case["source"]) + "\n").encode()
    syntax = case.get("syntax", [])
    script.write_bytes(raw)
    first = run(tools["m1-fmt"], cwd, SOURCE, status=int(bool(syntax)))
    require(first == canonical, f"formatter produced {first!r}, expected {canonical!r}")
    require(script.read_bytes() == raw, "formatter changed its input file")
    rules = case.get("type_rules", TYPE_RULES + (",T007,T008" if strict else ""))
    for data in dict.fromkeys((raw, first)):
        script.write_bytes(data)
        check_report(tools["m1-lint"], cwd, "L006,L014", case.get("lint", []), syntax)
        check_report(tools["m1-typecheck"], cwd, rules, case.get("typecheck", []), syntax)
    if not syntax:
        second = run(tools["m1-fmt"], cwd, SOURCE)
        require(second == first, "a second formatting pass changed the script")
    if strict:
        check_report(
            tools["m1-typecheck"], cwd, rules, case.get("typecheck", []), syntax, whole=True
        )


def main():
    tools, strict = arguments()
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    selected = [case for case in cases if strict or not case.get("strict")]
    require(selected and any(c.get("syntax") for c in selected), "missing syntax fixtures")
    failures = 0
    with tempfile.TemporaryDirectory(prefix="m1-language-") as temp:
        cwd = Path(temp)
        for file in ("Project.m1prj", "Scale.m1scr"):
            shutil.copyfile(HERE / file, cwd / file)
        for case in selected:
            try:
                check_case(tools, cwd, case, strict)
            except (OSError, KeyError, TypeError, ValueError) as error:
                print(f"FAIL {case['name']} — {error}", file=sys.stderr)
                failures += 1
    print(f"{len(selected) - failures}/{len(selected)} language cases passed")
    return int(failures != 0)


if __name__ == "__main__":
    sys.exit(main())
