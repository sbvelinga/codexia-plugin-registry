#!/usr/bin/env python3
"""Regenerate the accepted-plugin table in README from verified registry entries."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
START = "<!-- accepted-plugins:start -->"
END = "<!-- accepted-plugins:end -->"


def cell(value):
    return " ".join(str(value).replace("\\", "\\\\").replace("|", "\\|").replace("[", "\\[").replace("]", "\\]").split())


def accepted_plugins():
    plugins = []
    registry = ROOT / "registry"
    if not registry.exists():
        return plugins
    for path in sorted(registry.glob("*/plugin.json")):
        entry = json.loads(path.read_text(encoding="utf-8"))
        releases = entry.get("releases", [])
        latest = next((release for release in reversed(releases) if release.get("status") == "verified"), None)
        if latest is None:
            continue
        plugin_id = entry["id"]
        plugin_readme = f"registry/{plugin_id}/README.md"
        source = entry["source"]["repository"]
        name = cell(entry["name"])
        plugins.append((
            f"[{name}]({plugin_readme})",
            cell(latest["version"]),
            cell(entry["source"]["license"]),
            cell(entry.get("summary", "")),
            f"[Source]({source})",
        ))
    return plugins


def main():
    text = README.read_text(encoding="utf-8")
    if text.count(START) != 1 or text.count(END) != 1:
        raise SystemExit("README must contain exactly one accepted-plugin marker pair")
    start = text.index(START) + len(START)
    end = text.index(END)
    if end < start:
        raise SystemExit("Accepted-plugin markers are out of order")
    plugins = accepted_plugins()
    if plugins:
        rows = ["", "| Plugin | Version | License | Summary | Source |", "| --- | --- | --- | --- | --- |"]
        rows.extend(f"| {name} | `{version}` | {license_id} | {summary} | {source} |" for name, version, license_id, summary, source in plugins)
        replacement = "\n" + "\n".join(rows) + "\n"
    else:
        replacement = "\nNo plugins have been accepted yet.\n"
    README.write_text(text[:start] + replacement + text[end:], encoding="utf-8")


if __name__ == "__main__":
    main()
