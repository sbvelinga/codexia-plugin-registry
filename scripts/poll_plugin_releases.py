#!/usr/bin/env python3
"""Poll listed GitHub repositories for new plugin releases and prepare updates.

By default, every listed plugin is checked for new releases (`auto_update` defaults
to True). A plugin maintainer can opt out by setting `"auto_update": false` in
`registry/<plugin-id>/plugin.json`.
"""

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath


API_BASE = "https://api.github.com"
USER_AGENT = "codexia-registry-poller/1"
MAX_API_BYTES = 2 * 1024 * 1024
MAX_STATEMENT_BYTES = 64 * 1024
MAX_REDIRECTS = 5
TIMEOUT_SECONDS = 20

PLUGIN_ID_RE = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)+$")
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
HEX40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+-]*$")

STATEMENT_FILENAME = "release-statement.json"
SIGNATURE_FILENAMES = ("release-statement.json.sig", "release-statement.sig")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _is_allowed_asset_host(hostname, is_initial):
    host = (hostname or "").lower()
    if is_initial:
        return host == "github.com"
    return host == "github.com" or host.endswith(".githubusercontent.com")


def fetch_bounded(url, *, headers=None, max_bytes=MAX_API_BYTES, allowed_asset=False, opener=None):
    """Fetch a URL with size cap, timeout, and optional asset-host redirect checks."""
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    if opener is None:
        opener = urllib.request.build_opener(_NoRedirect())

    current_url = url
    for hop in range(MAX_REDIRECTS + 1):
        parsed = urllib.parse.urlparse(current_url)
        if parsed.scheme != "https":
            raise ValueError(f"Blocked non-HTTPS URL: {current_url}")
        if allowed_asset and not _is_allowed_asset_host(parsed.hostname, hop == 0):
            raise ValueError(f"Blocked release asset host: {parsed.hostname}")

        req = urllib.request.Request(current_url, headers=req_headers)
        try:
            with opener.open(req, timeout=TIMEOUT_SECONDS) as response:
                data = response.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise ValueError(f"Response exceeded {max_bytes} byte limit")
                return data
        except urllib.error.HTTPError as err:
            if err.code in (301, 302, 303, 307, 308):
                location = err.headers.get("Location") if err.headers else None
                if not location or hop == MAX_REDIRECTS:
                    raise ValueError(f"Unsafe or excessive redirect from {parsed.netloc}") from err
                current_url = urllib.parse.urljoin(current_url, location)
                continue
            raise
    raise ValueError("Too many redirects")


class GitHubClient:
    def __init__(self, token=None, api_base=API_BASE, fetcher=fetch_bounded):
        self.token = token
        self.api_base = api_base.rstrip("/")
        self.fetcher = fetcher

    def _headers(self):
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def api_json(self, path):
        data = self.fetcher(f"{self.api_base}/{path.lstrip('/')}", headers=self._headers(), max_bytes=MAX_API_BYTES)
        return json.loads(data.decode("utf-8"))

    def get_latest_release(self, source_repo):
        try:
            return self.api_json(f"repos/{source_repo}/releases/latest")
        except urllib.error.HTTPError as err:
            if err.code == 404:
                return None
            raise

    def get_tag_commit(self, source_repo, tag):
        encoded_tag = urllib.parse.quote(tag, safe="")
        try:
            ref = self.api_json(f"repos/{source_repo}/git/ref/tags/{encoded_tag}")
        except urllib.error.HTTPError as err:
            if err.code == 404:
                return None
            raise
        obj = ref.get("object")
        for _ in range(5):
            if not isinstance(obj, dict) or obj.get("type") != "tag":
                break
            sha = obj.get("sha")
            if not isinstance(sha, str) or not HEX40_RE.fullmatch(sha):
                raise ValueError("Invalid annotated tag object SHA")
            obj = self.api_json(f"repos/{source_repo}/git/tags/{sha}").get("object")
        if not isinstance(obj, dict) or obj.get("type") != "commit":
            raise ValueError("Upstream tag does not resolve to a commit object")
        sha = obj.get("sha")
        if not isinstance(sha, str) or not HEX40_RE.fullmatch(sha):
            raise ValueError("Invalid commit SHA on upstream tag")
        return sha.lower()

    def download_asset(self, url):
        return self.fetcher(
            url,
            headers={"Accept": "application/octet-stream"},
            max_bytes=MAX_STATEMENT_BYTES,
            allowed_asset=True,
        )

    def has_pr_for_branch(self, registry_repo, branch):
        owner = registry_repo.split("/", 1)[0]
        query = urllib.parse.urlencode({"state": "all", "head": f"{owner}:{branch}", "per_page": 1})
        pulls = self.api_json(f"repos/{registry_repo}/pulls?{query}")
        return isinstance(pulls, list) and len(pulls) > 0


def is_valid_tag(tag):
    if not isinstance(tag, str) or not tag or tag.startswith("-") or ".." in tag or "/" in tag:
        return False
    return not any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in tag)


def is_safe_filename(filename):
    if not isinstance(filename, str) or not filename or "\\" in filename:
        return False
    if PurePosixPath(filename).name != filename or filename in (".", ".."):
        return False
    return not any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in filename)


def is_expected_asset_url(url, source_repo, tag, filename):
    if not isinstance(url, str):
        return False
    if any(ch in url for ch in ("?", "#")) or any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in url):
        return False
    expected = (
        f"https://github.com/{source_repo}/releases/download/"
        f"{urllib.parse.quote(tag, safe='')}/{urllib.parse.quote(filename, safe='')}"
    )
    return url == expected


def is_allowed_provenance_url(url, source_repo):
    if not isinstance(url, str) or any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in url):
        return False
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() != "github.com":
        return False
    prefix = f"/{source_repo}/attestations"
    return parsed.path == prefix or parsed.path.startswith(f"{prefix}/")


def summarize_release_notes(body, tag, plugin_id, max_length=400):
    fallback = f"Release {tag} of {plugin_id}. See upstream release notes for details."
    if not isinstance(body, str):
        return fallback
    lines = []
    changelog_lines = []
    for raw in body.splitlines():
        line = re.sub(r"^#{1,6}\s+", "", raw.strip())
        if not line or line.startswith("<!--"):
            continue
        if line.startswith("**Full Changelog**:"):
            changelog_lines.append(line)
        else:
            lines.append(line)
    chosen = lines if lines else changelog_lines
    cleaned = re.sub(r"\s+", " ", " ".join(chosen)).strip()
    if not cleaned:
        return fallback
    if len(cleaned) <= max_length:
        return cleaned
    return cleaned[: max_length - 1].rstrip() + "…"


def format_copied_release_notes(body, release_url, max_chars=16000):
    """Sanitize and blockquote upstream release notes for safe inclusion in a PR."""
    if not isinstance(body, str) or not body.strip():
        return f"> No release notes were published on the upstream GitHub Release. See: {release_url}"
    text = body.replace("\r\n", "\n").replace("\r", "\n").strip()
    truncated = False
    if len(text) > max_chars:
        text = text[:max_chars].rstrip()
        truncated = True
    text = text.replace("<!--", "&lt;!--").replace("-->", "--&gt;")
    text = text.replace("## New plugin listing", "(upstream heading) New plugin listing")
    text = text.replace("## Plugin release update", "(upstream heading) Plugin release update")
    quoted = "\n".join(f"> {line}" if line else ">" for line in text.splitlines())
    if truncated:
        quoted += f"\n>\n> … (truncated; see full notes at {release_url})"
    return quoted


def update_branch_name(plugin_id, version):
    safe_id = re.sub(r"[^a-zA-Z0-9._-]", "-", plugin_id)
    safe_version = re.sub(r"[^a-zA-Z0-9._-]", "-", version)
    return f"automation/plugin-release-{safe_id}-{safe_version}"


def _find_asset(assets, name):
    for asset in assets:
        if isinstance(asset, dict) and asset.get("name") == name:
            return asset
    return None


def _validate_statement(statement, plugin_id, canonical_repo, tag):
    if not isinstance(statement, dict):
        return "release-statement.json must be a JSON object"
    if statement.get("format") != "codexia-plugin-release-statement" or statement.get("version") != 1:
        return "unsupported release statement format or version"
    required = (
        "plugin_id",
        "plugin_version",
        "source_repository",
        "source_tag",
        "source_commit",
        "package_filename",
        "package_sha256",
        "provenance_url",
    )
    for field in required:
        val = statement.get(field)
        if not isinstance(val, str) or not val.strip():
            return f"release statement missing field: {field}"
    if statement["plugin_id"] != plugin_id:
        return "release statement plugin_id does not match registry entry"
    if not VERSION_RE.fullmatch(statement["plugin_version"]):
        return "invalid plugin_version in release statement"
    if statement["source_repository"] != canonical_repo:
        return "release statement source_repository does not match registry entry"
    if statement["source_tag"] != tag:
        return "release statement source_tag does not match latest release tag"
    if not HEX40_RE.fullmatch(statement["source_commit"]):
        return "release statement source_commit must be a 40-character commit SHA"
    if not is_safe_filename(statement["package_filename"]):
        return "release statement package_filename is invalid"
    if not HEX64_RE.fullmatch(statement["package_sha256"]):
        return "release statement package_sha256 must be a 64-character hex digest"
    return None


def check_plugin_entry(plugin_dir_name, entry, client, registry_repo=None):
    """Return (update_dict_or_None, status_message) for one registry entry."""
    if not isinstance(entry, dict):
        return None, f"{plugin_dir_name}: skipped (plugin.json is not an object)"
    if not PLUGIN_ID_RE.fullmatch(plugin_dir_name) or entry.get("id") != plugin_dir_name:
        return None, f"{plugin_dir_name}: skipped (id mismatch)"

    auto_update = entry.get("auto_update", True)
    if not isinstance(auto_update, bool):
        return None, f"{plugin_dir_name}: skipped (auto_update must be a boolean)"
    if not auto_update:
        return None, f"{plugin_dir_name}: skipped (auto_update is false)"

    source_url = entry.get("source", {}).get("repository", "")
    if not isinstance(source_url, str):
        return None, f"{plugin_dir_name}: skipped (invalid source repository)"
    match = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)", source_url.rstrip("/"))
    if not match or not REPO_NAME_RE.fullmatch(match.group(1)):
        return None, f"{plugin_dir_name}: skipped (non-GitHub source repository)"
    canonical_repo = match.group(1)

    releases = entry.get("releases")
    if not isinstance(releases, list) or not releases:
        return None, f"{plugin_dir_name}: skipped (no existing releases)"
    signer_workflow = releases[-1].get("provenance", {}).get("signer_workflow")
    if not isinstance(signer_workflow, str) or not signer_workflow.strip():
        return None, f"{plugin_dir_name}: skipped (missing pinned provenance.signer_workflow)"

    latest = client.get_latest_release(canonical_repo)
    if not isinstance(latest, dict):
        return None, f"{plugin_dir_name}: no published release found"
    if latest.get("draft") or latest.get("prerelease"):
        return None, f"{plugin_dir_name}: latest release is draft or prerelease"

    tag = latest.get("tag_name")
    published_at = latest.get("published_at")
    if not is_valid_tag(tag) or not isinstance(published_at, str) or not published_at.strip():
        return None, f"{plugin_dir_name}: latest release is missing valid tag_name or published_at"

    assets = latest.get("assets") if isinstance(latest.get("assets"), list) else []
    statement_asset = _find_asset(assets, STATEMENT_FILENAME)
    if not statement_asset:
        return None, f"{plugin_dir_name}: {tag} is missing {STATEMENT_FILENAME}"
    signature_asset = next((_find_asset(assets, name) for name in SIGNATURE_FILENAMES if _find_asset(assets, name)), None)
    if not signature_asset:
        return None, f"{plugin_dir_name}: {tag} is missing detached signature asset"

    statement_url = statement_asset.get("browser_download_url")
    signature_url = signature_asset.get("browser_download_url")
    if not is_expected_asset_url(statement_url, canonical_repo, tag, statement_asset["name"]):
        return None, f"{plugin_dir_name}: {tag} statement URL does not match release"
    if not is_expected_asset_url(signature_url, canonical_repo, tag, signature_asset["name"]):
        return None, f"{plugin_dir_name}: {tag} signature URL does not match release"
    if statement_url == signature_url:
        return None, f"{plugin_dir_name}: {tag} statement and signature must be separate assets"

    statement = json.loads(client.download_asset(statement_url).decode("utf-8"))
    error = _validate_statement(statement, plugin_dir_name, canonical_repo, tag)
    if error:
        return None, f"{plugin_dir_name}: {tag} rejected ({error})"

    version = statement["plugin_version"]
    if any(isinstance(r, dict) and r.get("version") == version for r in releases):
        return None, f"{plugin_dir_name}: {version} already listed"

    branch = update_branch_name(plugin_dir_name, version)
    if registry_repo and client.has_pr_for_branch(registry_repo, branch):
        return None, f"{plugin_dir_name}: PR already exists for {version} ({branch})"

    package_filename = statement["package_filename"]
    package_asset = _find_asset(assets, package_filename)
    if not package_asset:
        return None, f"{plugin_dir_name}: {tag} is missing package asset {package_filename}"
    package_url = package_asset.get("browser_download_url")
    if not is_expected_asset_url(package_url, canonical_repo, tag, package_filename):
        return None, f"{plugin_dir_name}: {tag} package URL does not match release"
    if not is_allowed_provenance_url(statement["provenance_url"], canonical_repo):
        return None, f"{plugin_dir_name}: {tag} invalid provenance_url"

    declared_commit = statement["source_commit"].lower()
    resolved_commit = client.get_tag_commit(canonical_repo, tag)
    if not resolved_commit or resolved_commit != declared_commit:
        return None, f"{plugin_dir_name}: {tag} does not resolve to declared source_commit"

    release_url = f"https://github.com/{canonical_repo}/releases/tag/{urllib.parse.quote(tag, safe='')}"
    payload = {
        "plugin_id": plugin_dir_name,
        "source_repository": canonical_repo,
        "version": version,
        "tag": tag,
        "source_commit": declared_commit,
        "published_at": published_at,
        "package_filename": package_filename,
        "package_url": package_url,
        "sha256": statement["package_sha256"].lower(),
        "statement_url": statement_url,
        "signature_url": signature_url,
        "provenance_url": statement["provenance_url"],
        "release_url": release_url,
        "release_notes_url": release_url,
        "signer_workflow": signer_workflow,
        "summary": summarize_release_notes(latest.get("body"), tag, plugin_dir_name),
        "release_notes": format_copied_release_notes(latest.get("body"), release_url),
    }
    return {"branch": branch, "payload": payload}, f"{plugin_dir_name}: ready to propose {version}"


def poll_registry(registry_root, client, registry_repo=None):
    """Scan registry/<plugin-id>/plugin.json and return (updates, messages)."""
    root = Path(registry_root)
    if not root.is_dir():
        return [], ["No registry/ directory found; nothing to poll."]
    updates = []
    messages = []
    for entry_path in sorted(root.glob("*/plugin.json")):
        plugin_dir_name = entry_path.parent.name
        try:
            entry = json.loads(entry_path.read_text(encoding="utf-8"))
            update, message = check_plugin_entry(plugin_dir_name, entry, client, registry_repo=registry_repo)
            messages.append(message)
            if update is not None:
                updates.append(update)
        except Exception as err:  # Keep polling other plugins if one fails
            messages.append(f"{plugin_dir_name}: error ({err})")
    if not messages:
        messages.append("No plugins listed in registry/; nothing to poll.")
    return updates, messages


def main():
    token = os.environ.get("GH_TOKEN") or None
    registry_repo = os.environ.get("GITHUB_REPOSITORY") or None
    output_file = os.environ.get("UPDATES_OUTPUT", ".release-updates.json")

    client = GitHubClient(token=token)
    updates, messages = poll_registry("registry", client, registry_repo=registry_repo)
    for message in messages:
        print(message)
    Path(output_file).write_text(json.dumps(updates, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
