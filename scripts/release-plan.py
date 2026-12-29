#!/usr/bin/env python3
"""Order dependency updates and find open PRs that already carry the exact tags."""

import argparse
import json
import re
import subprocess
import sys
from graphlib import TopologicalSorter
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from toolchain_pins import pins

# These consumers pass Rust types across crate boundaries. Upgrading only
# one side produces distinct types even when the public API is unchanged.
SHARED_TYPES = {
    ("m1-can", "m1-core"): "m1-typecheck",
    ("m1-ci", "m1-typecheck"): "m1-can",  # examples/can-inventory
    ("m1-eval", "m1-typecheck"): "m1-can",  # runtime_model_loaded
}


def prerequisite(repos, name, dependency, target):
    bridge = SHARED_TYPES.get((name, dependency))
    if bridge not in repos[name]["released_pins"]:
        return None
    upstream = repos[bridge]
    pin = upstream["released_pins"].get(dependency)
    if not pin or pin == target:
        return None
    return {"name": bridge, "release": upstream["release_tag"], "pin": pin}


def api(endpoint, *flags):
    result = subprocess.run(
        ["gh", "api", endpoint, *flags], stdout=subprocess.PIPE, check=True
    )
    return result.stdout.decode("utf-8")


def proposals(repo, repos):
    """Read head manifests as data. No PR source is checked out or executed."""
    slug = repo["slug"]
    sources = {name: dep["slug"] for name, dep in repos.items()}
    filename = "tools.env" if repo["name"] == "m1-ci" else "Cargo.toml"
    pages = json.loads(
        api(f"repos/{slug}/pulls?state=open&per_page=100", "--paginate", "--slurp")
    )
    for page in pages:
        for pull in page:
            number = pull["number"]
            sha = pull["head"]["sha"]
            if (
                type(number) is not int
                or number < 1
                or type(pull["draft"]) is not bool
                or not re.fullmatch("[0-9a-f]{40}", sha)
            ):
                raise ValueError("invalid PR identity")
            manifest = api(
                f"repos/{slug}/contents/{filename}?ref={sha}",
                "-H",
                "Accept: application/vnd.github.raw",
            )
            yield number, sha, pull["draft"], pins(repo["name"], manifest, sources)


def validate_bom(bom):
    rows = bom["repos"]
    repos = {r["name"]: r for r in rows}
    if (
        not rows
        or len(repos) != len(rows)
        or len({r["slug"] for r in rows}) != len(rows)
    ):
        raise ValueError("missing or duplicate repository")
    for name, repo in repos.items():
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or not re.fullmatch(
            r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo["slug"]
        ):
            raise ValueError("invalid repository slug")
        if not isinstance(repo["release_tag"], str):
            raise TypeError("invalid release tag")
        for field in ("released_pins", "main_pins"):
            if not isinstance(repo[field], dict):
                raise TypeError("invalid pin map")
            for dep, tag in repo[field].items():
                if dep not in repos or not isinstance(tag, str) or not tag:
                    raise ValueError(
                        f"{name} has an unknown or invalid internal dependency"
                    )
    return repos


def plan(bom, *, live):
    repos = validate_bom(bom)
    graph = TopologicalSorter(
        {
            name: set(repo["released_pins"]) | set(repo["main_pins"])
            for name, repo in repos.items()
        }
    )
    graph.prepare()
    steps = []
    while graph.is_active():
        ready = sorted(graph.get_ready())
        stage = []
        for name in ready:
            repo = repos[name]
            missing = []
            if not repo["release_tag"]:
                continue
            for dep, current in sorted(repo["released_pins"].items()):
                target = repos[dep]["release_tag"]
                if not target or current == target:
                    continue
                if repo["main_pins"].get(dep) == target:
                    state = "awaiting release"
                else:
                    state = "needs update" if live else "unverified"
                missing.append(
                    {
                        "dependency": dep,
                        "from": current,
                        "to": target,
                        "state": state,
                        "pulls": [],
                        "requires_release": prerequisite(repos, name, dep, target),
                    }
                )
            if not missing:
                continue
            if live and any(row["state"] == "needs update" for row in missing):
                for number, sha, draft, changes in proposals(repo, repos):
                    for row in missing:
                        if (
                            row["state"] != "awaiting release"
                            and changes.get(row["dependency"]) == row["to"]
                        ):
                            row["state"] = "in review"
                            row["pulls"].append(
                                {"number": number, "head": sha, "draft": draft}
                            )
            stage.append(
                {
                    "repository": repo["slug"],
                    "release": repo["release_tag"],
                    "updates": missing,
                }
            )
        graph.done(*ready)
        if stage:
            steps.append(stage)
    return {"version": 1, "verified_pull_heads": live, "stages": steps}


def cell(value):
    if not re.fullmatch(r"[A-Za-z0-9_.+-]+", value):
        raise ValueError("invalid version or package name for Markdown")
    return f"`{value}`"


def markdown(report):
    updates = [
        row for stage in report["stages"] for repo in stage for row in repo["updates"]
    ]
    print("## Toolchain release plan\n")
    if not updates:
        print("All released internal pins match the latest releases.")
        return
    print(f"{len(updates)} released pins need attention.")
    if report["verified_pull_heads"]:
        covered = sum(row["state"] == "in review" for row in updates)
        merged = sum(row["state"] == "awaiting release" for row in updates)
        print(
            f"Open PRs cover {covered}. Main already has {merged}. "
            f"{len(updates) - covered - merged} have no matching update."
        )
    print(
        "\nRecheck the plan after each release. Upstream tags may change during the cascade."
    )
    for index, stage in enumerate(report["stages"], 1):
        print(f"\n### Stage {index}\n")
        print("| Consumer | Dependency | Released pin | Target | Next action |")
        print("| --- | --- | --- | --- | --- |")
        for repo in stage:
            slug = repo["repository"]
            for row in repo["updates"]:
                links = [
                    f"[#{p['number']}](https://github.com/{slug}/pull/{p['number']})"
                    + (" (draft)" if p["draft"] else "")
                    for p in row["pulls"]
                ]
                status = ", ".join(links) if links else row["state"]
                requirement = row["requires_release"]
                if requirement:
                    bridge = cell(requirement["name"])
                    version = cell(requirement["release"])
                    pin = cell(requirement["pin"])
                    status = (
                        f"Wait for {bridge} to update its shared types "
                        f"({version} pins {pin}). {status}"
                    )
                print(
                    f"| `{slug}` | {cell(row['dependency'])} | {cell(row['from'])} | "
                    f"{cell(row['to'])} | {status} |"
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bom", type=Path, help="JSON output from compat-bom.sh --json")
    parser.add_argument(
        "--pulls", action="store_true", help="verify open GitHub PR head manifests"
    )
    parser.add_argument(
        "--json", action="store_true", help="print machine-readable stages"
    )
    args = parser.parse_args()
    report = plan(json.loads(args.bom.read_bytes()), live=args.pulls)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        markdown(report)


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        subprocess.CalledProcessError,
    ) as error:
        sys.exit(f"Could not determine the release plan ({error})")
