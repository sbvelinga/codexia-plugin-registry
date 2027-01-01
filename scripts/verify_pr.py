#!/usr/bin/env python3
"""Verify release evidence from registry PRs without executing PR code."""

import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

from check_dependencies import check_release_dependencies


API = "https://api.github.com"
MAX_ASSET_BYTES = 128 * 1024 * 1024
HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX40 = re.compile(r"^[0-9a-f]{40}$")


def fail(message):
    raise SystemExit(message)


def request(url, token=None, limit=2 * 1024 * 1024):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "codexia-registry-verifier/1"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        fail(f"Response exceeded size limit: {url}")
    return data


def api_json(path, token):
    return json.loads(request(f"{API}/{path}", token))


def content_at(repo, path, ref, token):
    encoded = "/".join(urllib.parse.quote(part, safe="") for part in path.split("/"))
    data = api_json(f"repos/{repo}/contents/{encoded}?ref={ref}", token)
    if data.get("type") != "file":
        fail(f"Expected a file at {path}")
    return base64.b64decode(data["content"])


def release_identity(plugin_id, release, source_repo):
    package = release["package"]
    signature = release["signature"]
    provenance = release["provenance"]
    fields = {
        "format": "codexia-plugin-release-statement",
        "version": 1,
        "plugin_id": plugin_id,
        "plugin_version": release["version"],
        "source_repository": source_repo,
        "source_tag": release["source_tag"],
        "source_commit": release["source_commit"],
        "package_filename": package["filename"],
        "package_sha256": package["sha256"],
        "provenance_url": provenance["url"],
    }
    return fields, package, signature, provenance


def checked_url(url, expected_prefix):
    if not isinstance(url, str) or not url.startswith(expected_prefix) or "\n" in url:
        fail(f"Release evidence URL is outside the expected GitHub release: {url}")


def run():
    token = os.environ["GH_TOKEN"]
    repo = os.environ["GITHUB_REPOSITORY"]
    number = os.environ["PR_NUMBER"]
    base = os.environ["BASE_SHA"]
    head = os.environ["HEAD_SHA"]
    head_repo = os.environ["HEAD_REPOSITORY"]
    if not head_repo:
        fail("The PR head repository is unavailable; the contributor must reopen the submission from an accessible repository")
    pr_files = api_json(f"repos/{repo}/pulls/{number}/files?per_page=100", token)
    paths = [item["filename"] for item in pr_files]
    ids = sorted({PurePosixPath(path).parts[1] for path in paths if path.startswith("registry/") and len(PurePosixPath(path).parts) > 2})
    if len(ids) != 1:
        fail("A verification PR must change exactly one registry/<plugin-id>/ directory")

    plugin_id = ids[0]
    entry_path = f"registry/{plugin_id}/plugin.json"
    head_entry = json.loads(content_at(head_repo, entry_path, head, token))
    try:
        base_entry = json.loads(content_at(repo, entry_path, base, token))
        old_releases = base_entry["releases"]
        if head_entry["releases"][:len(old_releases)] != old_releases:
            fail("Existing release records must remain byte-for-byte unchanged")
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        old_releases = []

    if head_entry.get("id") != plugin_id:
        fail("plugin.json id does not match its registry directory")
    new_releases = head_entry.get("releases", [])[len(old_releases):]
    if len(new_releases) != 1:
        fail("A registry PR must append exactly one release record")
    release = new_releases[0]
    if release.get("status") != "verified":
        fail("Release status must be verified only alongside the evidence being checked")
    source_url = head_entry["source"]["repository"].rstrip("/")
    match = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)", source_url)
    if not match:
        fail("Source repository must be a public canonical github.com owner/repository URL")
    source_repo = match.group(1)
    tag = release["source_tag"]
    if not tag or tag.startswith("-") or ".." in tag or "/" in tag:
        fail("Invalid release tag")
    package = release["package"]
    filename = package["filename"]
    if PurePosixPath(filename).name != filename or not HEX64.fullmatch(package["sha256"]):
        fail("Invalid package filename or SHA-256 digest")
    release_prefix = f"https://github.com/{source_repo}/releases/download/{urllib.parse.quote(tag, safe='')}/"
    checked_url(package["url"], release_prefix)
    if not package["url"].endswith("/" + urllib.parse.quote(filename, safe="")):
        fail("Package URL must end with the declared package filename")
    fields, package, signature, provenance = release_identity(plugin_id, release, source_repo)
    checked_url(signature["statement_url"], release_prefix)
    checked_url(signature["url"], release_prefix)
    if signature["statement_url"] == signature["url"]:
        fail("Statement and detached signature must be separate release assets")
    if provenance.get("subject_sha256", "").lower() != package["sha256"].lower():
        fail("Provenance subject digest does not match the package digest")
    if not HEX40.fullmatch(release["source_commit"].lower()):
        fail("Source commit must be a full 40-character Git commit SHA")

    ref = api_json(f"repos/{source_repo}/git/ref/tags/{urllib.parse.quote(tag, safe='')}", token)
    obj = ref["object"]
    if obj["type"] == "tag":
        obj = api_json(f"repos/{source_repo}/git/tags/{obj['sha']}", token)["object"]
    if obj.get("sha", "").lower() != release["source_commit"].lower():
        fail("Declared source commit does not match the upstream release tag")

    statement_bytes = request(signature["statement_url"])
    try:
        statement = json.loads(statement_bytes)
    except json.JSONDecodeError as error:
        fail(f"Signed statement is not valid JSON: {error}")
    canonical = json.dumps(statement, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if canonical != statement_bytes:
        fail("Signed statement must be UTF-8 canonical JSON, sorted keys, compact separators, and no trailing newline")
    if statement != fields:
        fail("Signed statement fields do not match the registry release record")
    signature_bytes = request(signature["url"])
    key_path = f"registry/{plugin_id}/keys/ed25519.pub"
    public_key = content_at(head_repo, key_path, head, token)
    fingerprint = hashlib.sha256(subprocess.check_output(["openssl", "pkey", "-pubin", "-in", "/dev/stdin", "-outform", "DER"], input=public_key)).hexdigest()
    expected_fingerprint = head_entry["signing"]["fingerprint_sha256"].lower()
    if fingerprint != expected_fingerprint:
        fail("Pinned public-key fingerprint does not match keys/ed25519.pub")

    package_bytes = request(package["url"], limit=MAX_ASSET_BYTES)
    digest = hashlib.sha256(package_bytes).hexdigest()
    if digest != package["sha256"].lower():
        fail("Downloaded release package SHA-256 does not match plugin.json")
    with tempfile.TemporaryDirectory(prefix="codexia-registry-verify-") as temp_dir:
        key_file = os.path.join(temp_dir, "ed25519.pub")
        statement_file = os.path.join(temp_dir, "release-statement.json")
        signature_file = os.path.join(temp_dir, "release-statement.sig")
        package_file = os.path.join(temp_dir, filename)
        for path, data in ((key_file, public_key), (statement_file, statement_bytes), (signature_file, signature_bytes), (package_file, package_bytes)):
            with open(path, "wb") as stream:
                stream.write(data)
        subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", key_file, "-rawin", "-in", statement_file, "-sigfile", signature_file], check=True)
        workflow = provenance.get("signer_workflow")
        if not workflow:
            fail("provenance.signer_workflow must pin the expected GitHub Actions workflow identity")
        subprocess.run([
            "gh", "attestation", "verify", package_file,
            "--repo", source_repo,
            "--source-ref", f"refs/tags/{tag}",
            "--source-digest", release["source_commit"].lower(),
            "--signer-workflow", workflow,
        ], check=True)

    previous_verified = [
        item for item in old_releases
        if isinstance(item, dict) and item.get("status") == "verified" and isinstance(item.get("source_commit"), str)
    ]
    old_commit = previous_verified[-1]["source_commit"] if previous_verified else None
    dep_summary, dep_report = check_release_dependencies(
        source_repo=source_repo,
        new_commit=release["source_commit"].lower(),
        old_commit=old_commit.lower() if old_commit else None,
        package_bytes=package_bytes,
        api_get_json=lambda path: api_json(path, token),
    )
    report_path = os.environ.get("DEPENDENCY_REPORT_PATH")
    if report_path:
        Path(report_path).write_text(dep_report, encoding="utf-8")
    print(dep_report)
    if dep_summary["unexpected_wasm_imports"]:
        fail(
            "Unexpected or invalid WebAssembly imports: "
            + ", ".join(dep_summary["unexpected_wasm_imports"])
        )
    print(
        f"Verified {plugin_id} {release['version']}: tag, package digest, Ed25519 statement, "
        f"GitHub artifact provenance, {dep_summary['lockfiles_checked']} lockfile(s), "
        f"{dep_summary['vulnerabilities_found']} OSV advisory(ies), "
        f"{dep_summary['wasm_binaries']} WASM binary(ies)."
    )


if __name__ == "__main__":
    run()
