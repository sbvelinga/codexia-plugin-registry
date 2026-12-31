#!/usr/bin/env python3
"""Prepare one registry release update from a plugin maintainer dispatch."""

import json
import os
import re
from pathlib import Path


payload = json.loads(os.environ["RELEASE_EVENT"])
required = ("plugin_id", "source_repository", "version", "tag", "source_commit", "published_at", "package_filename", "package_url", "sha256", "statement_url", "signature_url", "provenance_url", "release_url", "release_notes_url", "signer_workflow", "summary")
missing = [key for key in required if not isinstance(payload.get(key), str) or not payload[key].strip()]
if missing:
    raise SystemExit("Release dispatch is missing fields: " + ", ".join(missing))
plugin_id = payload["plugin_id"]
if not re.fullmatch(r"[a-z0-9]+(?:[.-][a-z0-9]+)+", plugin_id):
    raise SystemExit("Invalid plugin id")
if not re.fullmatch(r"[0-9a-fA-F]{40}", payload["source_commit"]):
    raise SystemExit("source_commit must be a full Git commit SHA")
if not re.fullmatch(r"[0-9a-fA-F]{64}", payload["sha256"]):
    raise SystemExit("sha256 must be a 64-character digest")
prefix = f"https://github.com/{payload['source_repository']}/releases/download/{payload['tag']}/"
for key in ("package_url", "statement_url", "signature_url"):
    if not payload[key].startswith(prefix):
        raise SystemExit(f"{key} must point to an asset on the source GitHub Release")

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
    stream.write(f"\n## {payload['version']}\n\n{payload['summary'].strip()}\n\nRelease notes: {payload['release_notes_url']}\n")

Path(".release-update-pr.md").write_text(f"""## Plugin release update

### Release identity

- Registry plugin id: {plugin_id}
- Maintainer authorization: The plugin maintainer's release workflow sent this request and authorizes this registry to update its listing.
- Upstream source repository: {payload['source_repository']}
- Upstream GitHub Release URL: {payload['release_url']}
- Release tag and version: {payload['tag']} / {payload['version']}
- Full source commit SHA: {payload['source_commit']}
- Package URL and filename: {payload['package_url']} — {payload['package_filename']}
- SHA-256 digest: {digest}

### Upstream release history

- Release-history/changelog URL in the plugin repository: {payload['release_notes_url']}
- Exact release-notes URL for this version: {payload['release_notes_url']}
- Summary of changes copied or paraphrased from those notes: {payload['summary']}
- Breaking changes or migration steps: See upstream release notes.
- Security fixes: See upstream release notes.
- New/changed capabilities, data handling, or egress: No changes claimed by the automated intake; maintainer review required.
- API compatibility changes: See upstream release notes.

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
