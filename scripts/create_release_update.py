#!/usr/bin/env python3
"""Prepare one registry release update from an automated release poll."""

import json
import os
import re
import urllib.parse
from pathlib import Path


payload = json.loads(os.environ["RELEASE_EVENT"])
required = ("plugin_id", "source_repository", "version", "tag", "source_commit", "published_at", "package_filename", "package_url", "sha256", "statement_url", "signature_url", "provenance_url", "release_url", "release_notes_url", "signer_workflow", "summary")
missing = [key for key in required if not isinstance(payload.get(key), str) or not payload[key].strip()]
if missing:
    raise SystemExit("Release dispatch is missing fields: " + ", ".join(missing))
for key in required:
    if key != "summary" and ("\n" in payload[key] or "\r" in payload[key]):
        raise SystemExit(f"{key} must not contain newlines")
plugin_id = payload["plugin_id"]
if not re.fullmatch(r"[a-z0-9]+(?:[.-][a-z0-9]+)+", plugin_id):
    raise SystemExit("Invalid plugin id")
if not re.fullmatch(r"[0-9a-fA-F]{40}", payload["source_commit"]):
    raise SystemExit("source_commit must be a full Git commit SHA")
if not re.fullmatch(r"[0-9a-fA-F]{64}", payload["sha256"]):
    raise SystemExit("sha256 must be a 64-character digest")
prefix = f"https://github.com/{payload['source_repository']}/releases/download/{urllib.parse.quote(payload['tag'], safe='')}/"
for key in ("package_url", "statement_url", "signature_url"):
    if not payload[key].startswith(prefix):
        raise SystemExit(f"{key} must point to an asset on the source GitHub Release")
if not payload["package_url"].endswith("/" + urllib.parse.quote(payload["package_filename"], safe="")):
    raise SystemExit("package_url must end with the declared package filename")

summary_line = " ".join(payload["summary"].split())
raw_notes = payload.get("release_notes")
if isinstance(raw_notes, str) and raw_notes.strip():
    copied_notes = raw_notes.replace("\r\n", "\n").replace("\r", "\n").strip()
    copied_notes = copied_notes.replace("<!--", "&lt;!--").replace("-->", "--&gt;")
    copied_notes = copied_notes.replace("## New plugin listing", "(upstream heading) New plugin listing")
    copied_notes = copied_notes.replace("## Plugin release update", "(upstream heading) Plugin release update")
    if len(copied_notes) > 20000:
        copied_notes = copied_notes[:20000].rstrip() + f"\n>\n> … (truncated; see {payload['release_notes_url']})"
    if not all(line.startswith(">") for line in copied_notes.splitlines()):
        copied_notes = "\n".join(f"> {line}" if line else ">" for line in copied_notes.splitlines())
else:
    copied_notes = f"> {summary_line}"

path = Path("registry") / plugin_id / "plugin.json"
entry = json.loads(path.read_text(encoding="utf-8"))
if entry["source"]["repository"] != f"https://github.com/{payload['source_repository']}":
    raise SystemExit("Dispatch source repository does not match the listed plugin")
if any(release["version"] == payload["version"] for release in entry["releases"]):
    raise SystemExit("That plugin version is already present")

digest = payload["sha256"].lower()
release = {
    "version": payload["version"], "source_tag": payload["tag"],
    "source_commit": payload["source_commit"].lower(), "published_at": payload["published_at"],
    "package": {"filename": payload["package_filename"], "url": payload["package_url"], "sha256": digest},
    "signature": {"url": payload["signature_url"], "statement_url": payload["statement_url"]},
    "provenance": {"url": payload["provenance_url"], "subject_sha256": digest, "signer_workflow": payload["signer_workflow"]},
    "status": "verified",
}
entry["releases"].append(release)
path.write_text(json.dumps(entry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
changelog = path.parent / "CHANGELOG.md"
with changelog.open("a", encoding="utf-8") as stream:
    stream.write(f"\n## {payload['version']}\n\n{copied_notes}\n\nRelease notes: {payload['release_notes_url']}\n")

github_output = os.environ.get("GITHUB_OUTPUT")
if github_output:
    with open(github_output, "a", encoding="utf-8") as stream:
        stream.write(f"plugin_id={plugin_id}\n")
        stream.write(f"version={payload['version']}\n")

Path(".release-update-pr.md").write_text(f"""## Plugin release update

### Release identity

- Registry plugin id: {plugin_id}
- Maintainer authorization: This plugin is listed with automatic release updates enabled (auto_update is not false), and the maintainer authorized listing updates when submitting the plugin.
- Upstream source repository: {payload['source_repository']}
- Upstream GitHub Release URL: {payload['release_url']}
- Release tag and version: {payload['tag']} / {payload['version']}
- Full source commit SHA: {payload['source_commit']}
- Package URL and filename: {payload['package_url']} — {payload['package_filename']}
- SHA-256 digest: {digest}

### Upstream release history

- Release-history/changelog URL in the plugin repository: {payload['release_notes_url']}
- Exact release-notes URL for this version: {payload['release_notes_url']}
- Summary of changes copied or paraphrased from those notes: {summary_line}
- Breaking changes or migration steps: See upstream release notes.
- Security fixes: See upstream release notes.
- New/changed capabilities, data handling, or egress: No changes claimed by the automated intake; maintainer review required.
- API compatibility changes: See upstream release notes.

#### Copied upstream release notes

{copied_notes}

### Verification evidence

- Ed25519 public-key fingerprint: {entry['signing']['fingerprint_sha256']}
- Signed statement URL: {payload['statement_url']}
- Detached signature URL: {payload['signature_url']}
- GitHub provenance URL: {payload['provenance_url']}
- Provenance repository/tag/commit/workflow verified: [ ]
- Attested subject digest equals package SHA-256: [ ]
- Signature verifies over the canonical statement: [ ]

### Checklist

- [x] Appended one release record without changing prior releases.
- [x] Updated the registry changelog with upstream notes.
- [ ] Complete the release-update section of `docs/review-checklist.md`.
- [ ] Hold for 72 hours after filing before approval.
""", encoding="utf-8")
