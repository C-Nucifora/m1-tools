#!/usr/bin/env python3
"""Exercise release binaries and local candidates against the same synthetic projects."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "scripts"))
from protocol import CheckFailed, replay
from toolchain_pins import pins

LANGUAGE = ("m1-fmt", "m1-lint", "m1-typecheck")
CLI = (*LANGUAGE, "m1-cfg-export", "m1-doc", "m1-project", "m1-can", "m1-eval", "m1-visualiser")
SERVERS = ("m1-lsp", "m1-mcp")
PYTHON = (sys.executable, "-I", "-B")
OUTPUT = "Root.Controller.Output"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(2, "Invalid arguments. See --help.\n")


def require(ok, reason):
    if not ok:
        raise CheckFailed(reason)


def binaries(names, directory, workspace, profile):
    tools = {}
    for name in names:
        package = "m1-typecheck" if name == "m1-cfg-export" else name
        folder = directory if directory else workspace / package / "target" / profile
        binary = folder / (name + (".exe" if os.name == "nt" else ""))
        require(binary.is_file() and os.access(binary, os.X_OK), f"missing executable {name}")
        tools[name] = binary.resolve()
    return tools


def run(directory, *args, expected=0, redacted=False):
    result = subprocess.run(args, cwd=directory, capture_output=True, check=False)
    if result.returncode != expected:
        step = "tool"
        if args[:3] == PYTHON:
            step = Path(args[3]).name
        elif args[0] == "bash":
            step = Path(args[1]).name
        raise CheckFailed(f"{step} exited {result.returncode}, expected {expected}")
    if redacted:
        output = result.stdout + result.stderr
        require(
            not any(
                s in output
                for s in (
                    b"Root.Controller",
                    b"Root.Repeater",
                    b"Traceback",
                    os.fsencode(directory),
                    b"Controller Update.m1scr",
                )
            ),
            "private data in a regression summary",
        )
    return result.stdout


def check_pins(work, tools, ci):
    versions = pins("m1-ci", (ci / "tools.env").read_text())
    require(
        set(versions) == set(CLI) - {"m1-doc", "m1-cfg-export"},
        "update the release check to match the tool set in m1-ci",
    )
    for name, version in versions.items():
        expected = f"{name} {version.removeprefix('v')}"
        actual = run(work, tools[name], "--version").decode().strip()
        require(actual == expected, f"expected {expected} from the release directory")
    # The second executable in the typecheck release reports its package name.
    exporter = tools["m1-cfg-export"]
    version = versions["m1-typecheck"].removeprefix("v")
    require(
        run(work, exporter, "--version").decode().strip()
        in {f"m1-typecheck {version}", f"m1-cfg-export {version}"}
        and b"--missing-only" in run(work, exporter, "--help").split(),
        "expected the calibration exporter from the pinned typecheck release",
    )
    print("Release binaries match the M1-CI pins", flush=True)


def check_language(work, tools, candidate):
    args = []
    for tool in LANGUAGE:
        args.extend(["--candidate", f"{tool}={tools[tool]}"])
    if candidate:
        args.append("--strict")
    result = run(work, *PYTHON, ROOT / "tests/language-compat/run.py", *args)
    cases = json.loads((ROOT / "tests/language-compat/cases.json").read_bytes())
    count = sum(candidate or not case.get("strict") for case in cases)
    require(
        count and result.strip() == f"{count}/{count} language cases passed".encode(),
        "incomplete language report",
    )
    print(f"{count}/{count} language cases passed", flush=True)
    run(work, *PYTHON, ROOT / "scripts/check-acceptance.py", tools["m1-typecheck"])
    corpus = ROOT / "tests/acceptance-corpus"
    run(
        work,
        "bash",
        ROOT / "scripts/eval-golden.sh",
        tools["m1-eval"],
        corpus,
        corpus / "golden/whole-project.golden",
    )
    print("Whole-project mutation and multi-rate scheduler passed", flush=True)


def check_models(work, tools, ci, workspace, candidate):
    evaluator = tools["m1-eval"]
    if candidate:
        features = json.loads(run(work, evaluator, "--capabilities"))
        require(
            features["version"] == 1
            and {
                "simulation.actuators",
                "simulation.buses",
                "simulation.sensors",
                "simulation.serial_devices",
                "can_buffers",
                "debug_trace",
                "execution_coverage",
                "aligned_trace",
                "strict_inputs",
            }
            <= set(features["features"]),
            "missing candidate evaluator features",
        )
        run(work, tools["m1-can"], "load", "--help")
        run(work, tools["m1-project"], "diff", "--help")
    run(
        work,
        *PYTHON,
        ci / "tests/can-load.py",
        "--can-bin",
        tools["m1-can"],
        "--eval-bin",
        evaluator,
    )
    run(
        work,
        *PYTHON,
        ci / "tests/impact.py",
        "--eval-bin",
        evaluator,
        "--visualiser-bin",
        tools["m1-visualiser"],
        "--project-bin",
        tools["m1-project"],
    )
    check = (*PYTHON, ci / "scripts/check-conformance.py", "--eval-bin", evaluator)
    demo = ci / "examples/conformance/suite.toml"
    run(work, *check, demo, "--synthetic")
    rejected = run(work, *check, demo, expected=1)
    require(rejected.count(b"M1 Sim capture required") == 1, "missing synthetic capture gate")
    if candidate:
        source = workspace / "m1-eval/tests/fixtures"
        benches = ("can-bench", "controls-bench")
        (work / "conformance").mkdir()
        cases = []
        for name in benches:
            shutil.copytree(source / name, work / name)
            fixture = Path("conformance") / f"synthetic-{name}.toml"
            shutil.copyfile(source / fixture, work / fixture)
            cases.append(f'[[case]]\nfixture = "{fixture.as_posix()}"\n')
        suite = work / "models.toml"
        suite.write_text("\n".join(cases))
        run(work, *check, suite, "--synthetic")
        result = run(work, *check, suite, expected=1)
        require(result.count(b"M1 Sim capture required") == 2, "missing per-case capture gate")
    print("Bus budgets, impact reports and synthetic evidence checks passed", flush=True)


def replay_failure(work, tools, ci, candidate):
    for name in ("regression", "virtual-can", "impact"):
        shutil.copytree(ci / "examples" / name, work / name)
    project = work / "regression/Project.m1prj"
    script = project.parent / "Controller Update.m1scr"
    scenario = project.parent / "scenario.toml"
    run(work, tools["m1-doc"], "--format", "json", "--project", project, "--out", "doc")
    docs = json.loads((work / "doc/m1-doc.json").read_bytes())
    functions = [f for g in docs["groups"] for f in g["functions"]]
    require(
        any(
            f["path"] == "Root.Controller.Update" and f["source_path"] == script.name
            for f in functions
        ),
        "documentation lost the controller script",
    )
    calibration = (
        *PYTHON,
        ci / "scripts/check-calibration.py",
        project,
        "--exporter",
        tools["m1-cfg-export"],
        "--require-all",
    )
    run(work, *calibration, "impact/candidate.m1cfg")
    (work / "empty.m1cfg").write_text('<Configuration><Group Name=""/></Configuration>')
    missing = run(work, *calibration, "empty.m1cfg", expected=1)
    require(missing.strip() == b"Missing project parameters: 1", "exporter missed the parameter")
    evaluator = tools["m1-eval"]
    visualiser = tools["m1-visualiser"]
    run(
        work,
        *PYTHON,
        ci / "scripts/check-impact.py",
        "impact/review.toml",
        "--eval-bin",
        evaluator,
        "--project-bin",
        tools["m1-project"],
        "--visualiser-bin",
        visualiser,
        "--report",
        "impact.json",
    )
    regression = (
        *PYTHON,
        ci / "scripts/check-regression.py",
        "regression/suite.toml",
        "--eval-bin",
        evaluator,
        "--impact",
        "impact.json",
        "--failure-file",
        "failure.json",
    )
    run(work, *regression, redacted=True)
    failure = work / "failure.json"
    require(not failure.exists(), "passing suite left a failure receipt")
    trace = [evaluator, "--project", project, "--scenario", scenario]
    if candidate:
        trace.extend(["--debug-trace", "--strict-inputs"])
    run(work, *trace, "--out", "before.json")
    source = script.read_text()
    require("40.0" in source, "expected limit is missing from synthetic controller")
    script.write_text(source.replace("40.0", "45.0"))
    summary = run(work, *regression, expected=1, redacted=True)
    require(
        b"case 2 passed" in summary and OUTPUT.encode() not in summary,
        "regression skipped a case or exposed the channel",
    )
    receipt = json.loads(failure.read_bytes())
    expected = {
        "channel": OUTPUT,
        "case_index": 1,
        "tick": 1,
        "expected": 40,
        "actual": 45,
        "scenario": "regression/scenario.toml",
        "project": "regression/Project.m1prj",
    }
    require(expected.items() <= receipt.items(), "incorrect regression receipt")
    run(work, *trace, "--out", "after.json")
    before = json.loads((work / "before.json").read_bytes())
    after = json.loads((work / "after.json").read_bytes())
    require(
        before["channels"][OUTPUT][1] == 40 and after["channels"][OUTPUT][1] == 45,
        "trace samples disagree with CI",
    )
    if candidate:
        require(
            any(
                e["tick"] == 1
                and e["kind"] == "write"
                and e["name"] == OUTPUT
                and e["value"] == 45
                and e["inputs"]
                for e in after["debug"]["events"]
            ),
            "debug trace lost the assignment behind the failure",
        )
        run(
            work,
            visualiser,
            "--project",
            project,
            "--overlay-trace",
            "after.json",
            "--compare-trace",
            "before.json",
            "--impact",
            "impact.json",
            "--failure",
            failure,
            "--format",
            "json",
            "--out",
            "view.json",
        )
        view = json.loads((work / "view.json").read_bytes())
        require(
            view["failure"]["channel"] == OUTPUT
            and view["overlay"]["start_tick"] == 1
            and view["overlay"]["nodes"][OUTPUT]["delta"] == [0, 5, 5, 0, 0]
            and view["impact"]["observed"]["channels"][0]["first_tick"] == 0,
            "visualiser lost the failure, delta or calibration comparison",
        )
        replay(tools, work, script, receipt)
        print("Debugger, visualiser, LSP and MCP agree on tick 1", flush=True)
    print("Regression caught the change from 40 to 45. Both cases ran.", flush=True)


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--workspace", type=Path, default=ROOT.parent, help="trusted sibling checkouts"
    )
    parser.add_argument("--release-dir", type=Path, help="directory of released binaries")
    choices = parser.add_mutually_exclusive_group()
    choices.add_argument("--candidate-dir", type=Path, help="directory of candidate binaries")
    choices.add_argument(
        "--sibling-builds",
        choices=("debug", "release"),
        help="use each sibling's target directory for candidates",
    )
    args = parser.parse_args()
    if not (args.release_dir or args.candidate_dir or args.sibling_builds):
        parser.error("choose a release directory, a candidate directory or sibling builds")
    workspace = args.workspace.resolve(strict=True)
    ci = workspace / "m1-ci"
    require((ci / "tests/impact.py").is_file(), "use a local m1-ci checkout with impact tests")
    for name in ("M1_PROJECT", "M1_CONFIG", "M1_MODULES_PATH", "M1_CORPUS_PATH", "M1_EVAL_PATH"):
        os.environ.pop(name, None)
    for candidate, folder in ((False, args.release_dir), (True, args.candidate_dir)):
        if not folder and not (candidate and args.sibling_builds):
            continue
        print("Candidate tools" if candidate else "Released tools", flush=True)
        tools = binaries(
            CLI + SERVERS if candidate else CLI, folder, workspace, args.sibling_builds
        )
        with TemporaryDirectory(prefix="m1 stack ") as directory:
            work = Path(directory).resolve()
            if not candidate:
                check_pins(work, tools, ci)
            check_language(work, tools, candidate)
            check_models(work, tools, ci, workspace, candidate)
            replay_failure(work, tools, ci, candidate)


if __name__ == "__main__":
    try:
        main()
    except CheckFailed as error:
        sys.exit(f"Stack compatibility check failed ({error})")
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        sys.exit("Stack compatibility check failed. Check the tool paths and response formats.")
