#!/usr/bin/env python3
"""Prove the type checker visits every acceptance script and diagnoses a deliberate error."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

CORPUS = Path(__file__).resolve().parents[1] / "tests" / "acceptance-corpus"
MUTANT = Path("Scripts/Engine.Update.m1scr")


def owned_scripts(root):
    def fail(error):
        raise error

    for current, dirs, files in os.walk(root, onerror=fail):
        here = Path(current)
        if here != root and any(f.lower() == "project.m1prj" for f in files):
            dirs.clear()
            continue
        dirs[:] = [d for d in dirs if d.lower() != ".git" and not (here / d).is_symlink()]
        for name in files:
            path = here / name
            if name.lower().endswith(".m1scr") and not path.is_symlink():
                yield path.relative_to(root)


def check(binary, directory, scripts, *, mutated=False):
    run = subprocess.run(
        [binary, "--project", "./Project.m1prj", "--format", "json", *scripts],
        cwd=directory,
        stdout=subprocess.PIPE,
        check=False,
    )
    if run.returncode != int(mutated):
        sys.exit(f"unexpected typecheck exit {run.returncode} (mutated={mutated})")
    report = json.loads(run.stdout)
    files = report["files"]
    paths = [Path(row["path"]) for row in files]
    if sorted(paths) != scripts or report["summary"]["files"] != len(scripts):
        sys.exit(f"type checker visited {paths}, expected {scripts}")
    if any(row["syntax_errors"] for row in files):
        sys.exit("unexpected syntax error in the acceptance project")
    if mutated:
        codes = [
            d["code"] for row in files if Path(row["path"]) == MUTANT for d in row["diagnostics"]
        ]
        if "T031" not in codes:
            sys.exit(f"missing T031 on the changed script, got {codes}")
    elif report["summary"]["errors"]:
        sys.exit("unexpected type errors in the unchanged project")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("typecheck", type=Path)
    args = parser.parse_args()
    binary = args.typecheck.resolve(strict=True)
    scripts = sorted(owned_scripts(CORPUS))
    if MUTANT not in scripts:
        sys.exit(f"missing acceptance fixture {MUTANT}")
    check(binary, CORPUS, scripts)
    with TemporaryDirectory(prefix="typecheck mutation ") as temp:
        root = Path(temp)
        for file in [Path("Project.m1prj"), Path("parameters.m1cfg"), *scripts]:
            (root / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(CORPUS / file, root / file)
        # The synthetic calibration never takes this branch. A passing
        # evaluator run alone cannot rule out a broken assignment.
        with (root / MUTANT).open("a", encoding="utf-8") as file:
            file.write("\nif (Gain > 1000.0)\n{\n\tMissing Output = Speed;\n}\n")
        check(binary, root, scripts, mutated=True)
    print(f"Checked {len(scripts)} scripts and caught the T031 mutation.")


if __name__ == "__main__":
    main()
