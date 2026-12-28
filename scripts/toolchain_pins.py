"""Read release pins as data, including targets, workspace dependencies and M1-CI."""

import re
import tomllib


def cargo_pins(cargo, sources=None):
    manifest = tomllib.loads(cargo)
    out = {}
    tables = [manifest, manifest.get("workspace", {})]
    tables.extend(manifest.get("target", {}).values())
    for table in tables:
        for section in ("dependencies", "dev-dependencies", "build-dependencies"):
            # Cargo prefers the hyphenated table, even when it is empty.
            dependencies = table.get(section, table.get(section.replace("-", "_"), {}))
            for alias, dep in dependencies.items():
                if not isinstance(dep, dict):
                    continue
                name = dep.get("package", alias)
                if not (name.startswith("m1-") or name == "tree-sitter-m1"):
                    continue
                url = dep.get("git", "")
                if "github.com" not in url or "tag" not in dep:
                    continue
                if sources is not None and (
                    name not in sources
                    or url.removesuffix(".git").lower()
                    != f"https://github.com/{sources[name]}".lower()
                ):
                    continue
                tag = dep["tag"]
                if name in out and out[name] != tag:
                    raise ValueError(
                        f"conflicting git tags for {name}: {out[name]} and {tag}"
                    )
                out[name] = tag
    return dict(sorted(out.items()))


def pins(name, text, sources=None):
    if name != "m1-ci":
        return cargo_pins(text, sources)
    result = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        match = re.fullmatch(
            r"M1_([A-Z0-9_]+)_VERSION=(v[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9_.+-]+)?)",
            line,
        )
        if not match:
            raise ValueError("unrecognised m1-ci pin in tools.env")
        key = "m1-" + match[1].lower().replace("_", "-")
        if key in result:
            raise ValueError("duplicate m1-ci tool pin")
        result[key] = match[2]
    if not result:
        raise ValueError("missing m1-ci pins in tools.env")
    return dict(sorted(result.items()))
