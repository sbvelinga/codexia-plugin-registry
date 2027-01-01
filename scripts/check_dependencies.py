#!/usr/bin/env python3
"""Static dependency and WebAssembly import checks for Codexia plugin releases.

This module never executes plugin code or build scripts. It:
1. Fetches supported lockfiles (Rust and JS/TS) via the GitHub API at exact commits.
2. Computes added, removed, upgraded, and non-registry dependency diffs against
   the previous verified release.
3. Runs `osv-scanner` when available on PATH to report known advisories.
4. Inspects `*.wasm` entries inside the release ZIP for unexpected host imports
   (Codexia permits no WASI or ambient imports).
"""

import base64
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import urllib.error
import urllib.parse
import zipfile
from pathlib import Path, PurePosixPath

try:
    import tomllib
except ImportError:  # pragma: no cover - Python < 3.11 fallback
    tomllib = None


API = "https://api.github.com"
MAX_LOCKFILE_BYTES = 5 * 1024 * 1024
MAX_COMPONENT_BYTES = 64 * 1024 * 1024
MAX_ZIP_ENTRIES = 2048
MAX_DIFF_ITEMS = 25
MAX_VULN_ITEMS = 25
MAX_WASM_IMPORTS = 256
MAX_REPORT_CHARS = 32_000

LOCKFILES = (
    "Cargo.lock",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lock",
    "deno.lock",
)
UNSUPPORTED_LOCKFILES = ("bun.lockb",)

ALLOWED_COMPONENT_IMPORT_BASES = frozenset(
    {
        "codexia:plugin/host",
        "codexia:transcription/media-host",
    }
)
ALLOWED_RUST_REGISTRY_PREFIXES = (
    "registry+https://github.com/rust-lang/crates.io-index",
    "sparse+https://index.crates.io/",
)
ALLOWED_JS_REGISTRY_HOSTS = frozenset(
    {
        "registry.npmjs.org",
        "registry.yarnpkg.com",
        "npm.jsr.io",
        "jsr.io",
    }
)

WASM_MAGIC = b"\x00asm"
WASM_CORE_VERSION = b"\x01\x00\x00\x00"
WASM_COMPONENT_VERSION = b"\x0d\x00\x01\x00"

CRATE_OR_PKG_RE = re.compile(r"^(@[^/@]+/)?([^@]+)@(.+)$")


def _sanitize_text(value, limit=240):
    text = "" if value is None else str(value)
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    text = text.replace("<!--", "< !--").replace("-->", "-- >")
    text = text.replace("`", "'")
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    return text.strip()


def _is_non_registry_source(filename, source):
    if not source:
        return False
    src = source.strip()
    if filename == "Cargo.lock":
        return not any(src.startswith(prefix) for prefix in ALLOWED_RUST_REGISTRY_PREFIXES)
    # JS/TS ecosystems
    lowered = src.lower()
    if lowered.startswith(("git+", "git://", "file:", "link:", "portal:", "patch:", "http://")):
        return True
    if lowered.startswith("https://"):
        parsed = urllib.parse.urlparse(src)
        host = (parsed.hostname or "").lower()
        return host not in ALLOWED_JS_REGISTRY_HOSTS
    if lowered.startswith(("github:", "gitlab:", "bitbucket:", "workspace:")):
        return True
    return False


def _strip_jsonc(text):
    """Strip // and /* */ comments and trailing commas outside JSON strings."""
    out = []
    i = 0
    n = len(text)
    in_string = False
    escape = False
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    cleaned = "".join(out)
    # Remove trailing commas before } or ]
    result = []
    in_string = False
    escape = False
    length = len(cleaned)
    for idx, ch in enumerate(cleaned):
        if in_string:
            result.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            result.append(ch)
            continue
        if ch == ",":
            j = idx + 1
            while j < length and cleaned[j] in " \t\r\n":
                j += 1
            if j < length and cleaned[j] in "}]":
                continue
        result.append(ch)
    return "".join(result)


def _split_name_version(spec):
    cleaned = spec.strip().strip("'\"")
    if cleaned.startswith("/"):
        cleaned = cleaned[1:]
    # Strip pnpm peer dependency suffix: foo@1.2.3(react@18.0.0)
    paren = cleaned.find("(")
    if paren != -1:
        cleaned = cleaned[:paren]
    match = CRATE_OR_PKG_RE.match(cleaned)
    if not match:
        return None, None
    scope = match.group(1) or ""
    name = scope + match.group(2)
    version = match.group(3)
    return name, version


def _parse_cargo_lock(raw_bytes):
    if tomllib is None:
        raise ValueError("tomllib is unavailable in this Python version")
    data = tomllib.loads(raw_bytes.decode("utf-8"))
    deps = {}
    for pkg in data.get("package", []):
        if not isinstance(pkg, dict):
            continue
        name = pkg.get("name")
        version = pkg.get("version")
        if isinstance(name, str) and isinstance(version, str):
            source = pkg.get("source")
            deps[(name, version)] = source if isinstance(source, str) else ""
    return deps


def _parse_package_lock(raw_bytes):
    data = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("package-lock.json root must be an object")
    deps = {}
    packages = data.get("packages")
    if isinstance(packages, dict):
        for key, meta in packages.items():
            if not key or not isinstance(meta, dict):
                continue
            version = meta.get("version")
            if not isinstance(version, str):
                continue
            parts = key.split("node_modules/")
            name = meta.get("name") if isinstance(meta.get("name"), str) else parts[-1]
            if not name:
                continue
            resolved = meta.get("resolved")
            deps[(name, version)] = resolved if isinstance(resolved, str) else ""
        return deps

    def walk_v1(entries):
        if not isinstance(entries, dict):
            return
        for name, meta in entries.items():
            if not isinstance(meta, dict):
                continue
            version = meta.get("version")
            if isinstance(name, str) and isinstance(version, str):
                resolved = meta.get("resolved")
                deps[(name, version)] = resolved if isinstance(resolved, str) else ""
            if "dependencies" in meta:
                walk_v1(meta["dependencies"])

    walk_v1(data.get("dependencies"))
    return deps


def _parse_pnpm_lock(raw_bytes):
    text = raw_bytes.decode("utf-8")
    deps = {}
    in_packages = False
    packages_indent = None
    entry_indent = None
    current_key = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if not in_packages:
            if stripped == "packages:":
                in_packages = True
                packages_indent = indent
                entry_indent = None
            continue
        if packages_indent is not None and indent <= packages_indent:
            break
        if entry_indent is None and stripped.endswith(":"):
            entry_indent = indent
        if entry_indent is not None and indent == entry_indent and stripped.endswith(":"):
            key = stripped[:-1].strip().strip("'\"")
            name, version = _split_name_version(key)
            if name and version:
                current_key = (name, version)
                deps.setdefault(current_key, "")
            else:
                current_key = None
            continue
        if current_key is not None and entry_indent is not None and indent > entry_indent:
            if stripped.startswith("resolution:"):
                tarball_match = re.search(r"tarball:\s*['\"]?([^,'\"}\s]+)", stripped)
                if tarball_match:
                    deps[current_key] = tarball_match.group(1)
    return deps


def _parse_yarn_lock(raw_bytes):
    text = raw_bytes.decode("utf-8")
    deps = {}
    current_names = []
    current_version = None
    current_resolved = ""

    def flush():
        nonlocal current_names, current_version, current_resolved
        if current_version:
            for name in current_names:
                deps[(name, current_version)] = current_resolved
        current_names = []
        current_version = None
        current_resolved = ""

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped == "__metadata:":
            flush()
            current_names = []
            continue
        if not line[0].isspace() and stripped.endswith(":"):
            flush()
            header = stripped[:-1].strip().strip("'\"")
            names = set()
            for selector in header.split(","):
                sel = selector.strip().strip("'\"")
                # Berry format: pkg@npm:^1.0.0
                if sel.startswith("@"):
                    at = sel.find("@", 1)
                else:
                    at = sel.find("@")
                if at > 0:
                    names.add(sel[:at])
            current_names = sorted(names)
            continue
        if current_names:
            version_match = re.match(r'^version[:\s]+"?([^"\s]+)"?$', stripped)
            if version_match:
                current_version = version_match.group(1)
                continue
            resolved_match = re.match(r'^resolved[:\s]+"?([^"\s]+)"?$', stripped)
            if resolved_match:
                current_resolved = resolved_match.group(1)
                continue
    flush()
    return deps


def _parse_bun_lock(raw_bytes):
    data = json.loads(_strip_jsonc(raw_bytes.decode("utf-8")))
    if not isinstance(data, dict):
        raise ValueError("bun.lock root must be an object")
    deps = {}
    packages = data.get("packages")
    if isinstance(packages, dict):
        for pkg_name, entry in packages.items():
            if not isinstance(entry, list) or not entry:
                continue
            ident = entry[0]
            if not isinstance(ident, str):
                continue
            name, version = _split_name_version(ident)
            if not name or not version:
                continue
            source = entry[1] if len(entry) > 1 and isinstance(entry[1], str) else ""
            deps[(name or pkg_name, version)] = source
    return deps


def _parse_deno_lock(raw_bytes):
    data = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("deno.lock root must be an object")
    deps = {}
    packages = data.get("packages")
    if isinstance(packages, dict):
        npm = packages.get("npm")
        if isinstance(npm, dict):
            for key in npm:
                name, version = _split_name_version(str(key))
                if name and version:
                    deps[(name, version)] = "https://registry.npmjs.org/"
        jsr = packages.get("jsr")
        if isinstance(jsr, dict):
            for key in jsr:
                name, version = _split_name_version(str(key))
                if name and version:
                    deps[(name, version)] = "https://jsr.io/"
    remote = data.get("remote")
    if isinstance(remote, dict):
        for url in remote:
            if isinstance(url, str):
                deps[(url, "remote")] = url
    return deps


def parse_lockfile(filename, raw_bytes):
    if len(raw_bytes) > MAX_LOCKFILE_BYTES:
        raise ValueError(f"{filename} exceeded {MAX_LOCKFILE_BYTES} bytes")
    if filename == "Cargo.lock":
        return _parse_cargo_lock(raw_bytes)
    if filename == "package-lock.json":
        return _parse_package_lock(raw_bytes)
    if filename == "pnpm-lock.yaml":
        return _parse_pnpm_lock(raw_bytes)
    if filename == "yarn.lock":
        return _parse_yarn_lock(raw_bytes)
    if filename == "bun.lock":
        return _parse_bun_lock(raw_bytes)
    if filename == "deno.lock":
        return _parse_deno_lock(raw_bytes)
    raise ValueError(f"Unsupported lockfile: {filename}")


def diff_lockfiles(old_deps, new_deps, filename):
    """Compare dependency dicts keyed by (name, version) -> source."""
    old_by_name = {}
    for (name, ver), src in old_deps.items():
        old_by_name.setdefault(name, {})[ver] = src
    new_by_name = {}
    for (name, ver), src in new_deps.items():
        new_by_name.setdefault(name, {})[ver] = src

    added = []
    removed = []
    changed = []
    non_registry_added = []

    for (name, ver), src in sorted(new_deps.items()):
        if (name, ver) not in old_deps and _is_non_registry_source(filename, src):
            non_registry_added.append((name, ver, src))

    all_names = sorted(set(old_by_name) | set(new_by_name))
    for name in all_names:
        old_vers = sorted(old_by_name.get(name, {}))
        new_vers = sorted(new_by_name.get(name, {}))
        if old_vers == new_vers:
            continue
        if not old_vers:
            for ver in new_vers:
                added.append((name, ver))
        elif not new_vers:
            for ver in old_vers:
                removed.append((name, ver))
        else:
            changed.append((name, old_vers, new_vers))

    return {
        "filename": filename,
        "total_packages": len(new_deps),
        "added": added,
        "removed": removed,
        "changed": changed,
        "non_registry_added": non_registry_added,
    }


def _read_uleb128(buf, pos, end):
    value = 0
    shift = 0
    while True:
        if pos >= end or shift > 35:
            raise ValueError("Truncated or oversized LEB128 integer")
        byte = buf[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if (byte & 0x80) == 0:
            return value, pos
        shift += 7


def _read_name(buf, pos, end):
    length, pos = _read_uleb128(buf, pos, end)
    if length > 4096 or pos + length > end:
        raise ValueError("Invalid or oversized WASM name string")
    raw = buf[pos : pos + length]
    return raw.decode("utf-8"), pos + length


def _skip_component_externdesc(buf, pos, end):
    if pos >= end:
        raise ValueError("Truncated component extern descriptor")
    tag = buf[pos]
    pos += 1
    if tag == 0x00:
        if pos >= end or buf[pos] != 0x11:
            raise ValueError(f"Unsupported component extern tag 0x00 followed by 0x{buf[pos]:02x}" if pos < end else "Truncated core module extern descriptor")
        _, pos = _read_uleb128(buf, pos + 1, end)
        return pos
    if tag in (0x01, 0x04, 0x05):
        _, pos = _read_uleb128(buf, pos, end)
        return pos
    if tag == 0x02:
        if pos >= end:
            raise ValueError("Truncated component value extern descriptor")
        val_tag = buf[pos]
        pos += 1
        if val_tag == 0x00:
            _, pos = _read_uleb128(buf, pos, end)
        return pos
    if tag == 0x03:
        if pos >= end:
            raise ValueError("Truncated component type bound descriptor")
        bound = buf[pos]
        pos += 1
        if bound == 0x00:
            _, pos = _read_uleb128(buf, pos, end)
        elif bound != 0x01:
            raise ValueError(f"Unsupported component type bound 0x{bound:02x}")
        return pos
    raise ValueError(f"Unsupported component extern descriptor tag 0x{tag:02x}")


def _skip_core_importdesc(buf, pos, end):
    if pos >= end:
        raise ValueError("Truncated core import descriptor")
    tag = buf[pos]
    pos += 1
    if tag == 0x00:  # func typeidx
        _, pos = _read_uleb128(buf, pos, end)
        return pos
    if tag == 0x01:  # table: reftype + limits
        if pos >= end:
            raise ValueError("Truncated core table import")
        pos += 1
        flags, pos = _read_uleb128(buf, pos, end)
        _, pos = _read_uleb128(buf, pos, end)
        if flags & 0x01:
            _, pos = _read_uleb128(buf, pos, end)
        return pos
    if tag == 0x02:  # memory: limits
        flags, pos = _read_uleb128(buf, pos, end)
        _, pos = _read_uleb128(buf, pos, end)
        if flags & 0x01:
            _, pos = _read_uleb128(buf, pos, end)
        return pos
    if tag == 0x03:  # global: valtype + mut
        if pos + 2 > end:
            raise ValueError("Truncated core global import")
        return pos + 2
    raise ValueError(f"Unsupported core import descriptor tag 0x{tag:02x}")


def inspect_wasm_imports(wasm_bytes):
    """Parse top-level imports of a WebAssembly component or core module."""
    if len(wasm_bytes) < 8 or wasm_bytes[:4] != WASM_MAGIC:
        return {"kind": "unknown", "imports": [], "unexpected_imports": [], "parse_error": "Not a valid WebAssembly binary"}
    version = wasm_bytes[4:8]
    if version == WASM_COMPONENT_VERSION:
        kind = "component"
    elif version == WASM_CORE_VERSION:
        kind = "core"
    else:
        return {
            "kind": "unknown",
            "imports": [],
            "unexpected_imports": [],
            "parse_error": f"Unrecognized WebAssembly version header: {version.hex()}",
        }

    imports = []
    parse_error = None
    pos = 8
    total = len(wasm_bytes)
    try:
        while pos < total:
            sid = wasm_bytes[pos]
            pos += 1
            slen, pos = _read_uleb128(wasm_bytes, pos, total)
            section_end = pos + slen
            if section_end > total:
                raise ValueError("Section extends past end of WebAssembly binary")
            if kind == "component" and sid == 10:
                sec_pos = pos
                count, sec_pos = _read_uleb128(wasm_bytes, sec_pos, section_end)
                if count > MAX_WASM_IMPORTS:
                    raise ValueError(f"Too many component imports ({count} > {MAX_WASM_IMPORTS})")
                for _ in range(count):
                    if sec_pos >= section_end:
                        raise ValueError("Truncated component import name")
                    name_kind = wasm_bytes[sec_pos]
                    sec_pos += 1
                    if name_kind not in (0x00, 0x01):
                        raise ValueError(f"Unsupported component import name tag 0x{name_kind:02x}")
                    name, sec_pos = _read_name(wasm_bytes, sec_pos, section_end)
                    imports.append(name)
                    sec_pos = _skip_component_externdesc(wasm_bytes, sec_pos, section_end)
            elif kind == "core" and sid == 2:
                sec_pos = pos
                count, sec_pos = _read_uleb128(wasm_bytes, sec_pos, section_end)
                if count > MAX_WASM_IMPORTS:
                    raise ValueError(f"Too many core imports ({count} > {MAX_WASM_IMPORTS})")
                for _ in range(count):
                    module, sec_pos = _read_name(wasm_bytes, sec_pos, section_end)
                    field, sec_pos = _read_name(wasm_bytes, sec_pos, section_end)
                    imports.append(f"{module}::{field}")
                    sec_pos = _skip_core_importdesc(wasm_bytes, sec_pos, section_end)
            pos = section_end
    except ValueError as error:
        parse_error = str(error)

    if kind == "component":
        unexpected = [name for name in imports if name.split("@", 1)[0] not in ALLOWED_COMPONENT_IMPORT_BASES]
    elif kind == "core":
        # Codexia expects WebAssembly components, not bare core modules.
        unexpected = list(imports) if imports else ["<core-module>"]
    else:
        unexpected = []

    return {
        "kind": kind,
        "imports": imports,
        "unexpected_imports": unexpected,
        "parse_error": parse_error,
    }


def inspect_package_wasm(package_bytes):
    """Safely inspect all `*.wasm` entries inside a plugin release ZIP."""
    if not package_bytes:
        return []
    reports = []
    with zipfile.ZipFile(io.BytesIO(package_bytes)) as archive:
        infos = archive.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise ValueError(f"Package ZIP has too many entries ({len(infos)} > {MAX_ZIP_ENTRIES})")
        for info in infos:
            name = info.filename
            if info.is_dir() or name.startswith("__MACOSX/"):
                continue
            # Skip symlinks (Unix mode 0o120000)
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == stat.S_IFLNK:
                continue
            if not name.lower().endswith(".wasm"):
                continue
            with archive.open(info, "r") as stream:
                data = stream.read(MAX_COMPONENT_BYTES + 1)
            if len(data) > MAX_COMPONENT_BYTES:
                raise ValueError(f"WASM entry {name} exceeded {MAX_COMPONENT_BYTES} bytes")
            result = inspect_wasm_imports(data)
            result["path"] = name
            result["size_bytes"] = len(data)
            reports.append(result)
    return reports


def parse_osv_output(stdout_text):
    """Extract normalized vulnerability rows from osv-scanner JSON output."""
    if not stdout_text.strip():
        return []
    data = json.loads(stdout_text)
    findings = []
    for result in data.get("results", []):
        for pkg in result.get("packages", []):
            pkg_meta = pkg.get("package", {})
            pkg_name = pkg_meta.get("name", "unknown")
            pkg_version = pkg_meta.get("version", "?")
            ecosystem = pkg_meta.get("ecosystem", "")
            for vuln in pkg.get("vulnerabilities", []):
                vuln_id = vuln.get("id", "UNKNOWN")
                summary = vuln.get("summary") or vuln.get("details") or ""
                severity = ""
                db_specific = vuln.get("database_specific")
                if isinstance(db_specific, dict) and isinstance(db_specific.get("severity"), str):
                    severity = db_specific["severity"]
                findings.append(
                    {
                        "id": vuln_id,
                        "package": pkg_name,
                        "version": pkg_version,
                        "ecosystem": ecosystem,
                        "severity": severity,
                        "summary": _sanitize_text(summary, limit=140),
                    }
                )
    return findings


def scan_with_osv(filename, raw_bytes, runner=subprocess.run):
    """Scan lockfile bytes with osv-scanner when installed on PATH."""
    binary = shutil.which("osv-scanner")
    if not binary:
        return {"status": "skipped", "reason": "osv-scanner not installed", "findings": []}
    with tempfile.TemporaryDirectory(prefix="codexia-osv-") as temp_dir:
        lock_path = Path(temp_dir) / PurePosixPath(filename).name
        lock_path.write_bytes(raw_bytes)
        try:
            proc = runner(
                [binary, "scan", "-L", str(lock_path), "--format", "json"],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            return {"status": "error", "reason": _sanitize_text(error), "findings": []}
        # osv-scanner exits 0 (no vulns), 1 (vulns found), 128 (no packages found / error).
        if proc.returncode not in (0, 1):
            detail = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
            return {"status": "error", "reason": _sanitize_text(detail), "findings": []}
        try:
            findings = parse_osv_output(proc.stdout)
        except (json.JSONDecodeError, ValueError) as error:
            return {"status": "error", "reason": _sanitize_text(error), "findings": []}
        return {"status": "ok", "reason": "", "findings": findings}


def _list_repo_root(source_repo, commit_sha, api_get_json):
    entries = api_get_json(f"repos/{source_repo}/contents?ref={commit_sha}")
    if not isinstance(entries, list):
        return set()
    return {
        item["name"]
        for item in entries
        if isinstance(item, dict) and item.get("type") == "file" and isinstance(item.get("name"), str)
    }


def _fetch_file_at(source_repo, path, commit_sha, api_get_json):
    encoded = "/".join(urllib.parse.quote(part, safe="") for part in path.split("/"))
    data = api_get_json(f"repos/{source_repo}/contents/{encoded}?ref={commit_sha}")
    if not isinstance(data, dict) or data.get("type") != "file":
        return None
    if isinstance(data.get("size"), int) and data["size"] > MAX_LOCKFILE_BYTES:
        raise ValueError(f"{path} exceeded {MAX_LOCKFILE_BYTES} bytes")
    content = data.get("content")
    if isinstance(content, str) and content and data.get("encoding") == "base64":
        decoded = base64.b64decode(content)
    elif isinstance(data.get("sha"), str) and re.fullmatch(r"[0-9a-f]{40}", data["sha"].lower()):
        # GitHub omits inline content for files larger than 1 MiB; fetch the blob by SHA.
        blob = api_get_json(f"repos/{source_repo}/git/blobs/{data['sha']}")
        if not isinstance(blob, dict) or blob.get("encoding") != "base64" or not isinstance(blob.get("content"), str):
            return None
        decoded = base64.b64decode(blob["content"])
    else:
        return None
    if len(decoded) > MAX_LOCKFILE_BYTES:
        raise ValueError(f"{path} exceeded {MAX_LOCKFILE_BYTES} bytes")
    return decoded


def _format_list(items, formatter, limit=MAX_DIFF_ITEMS):
    lines = [formatter(item) for item in items[:limit]]
    if len(items) > limit:
        lines.append(f"- … and {len(items) - limit} more")
    return lines


def build_dependency_report(lockfile_reports, unsupported_lockfiles, wasm_reports, old_commit=None, new_commit=None):
    """Build a bounded Markdown summary safe to post on a PR comment."""
    lines = ["### Dependency & WASM check"]

    if not lockfile_reports and not unsupported_lockfiles:
        lines.append("- **Lockfiles:** None found at repository root.")
    for name in unsupported_lockfiles:
        lines.append(f"- **`{_sanitize_text(name)}`:** Binary lockfile present; static text diff skipped.")

    for report in lockfile_reports:
        fname = _sanitize_text(report["filename"])
        if report.get("error"):
            lines.append(f"- **`{fname}`:** Could not analyze ({_sanitize_text(report['error'])}).")
            continue
        diff = report.get("diff")
        osv = report.get("osv", {})
        header_parts = [f"{report['total_packages']} packages"]
        if diff is not None:
            header_parts.append(
                f"+{len(diff['added'])} added, -{len(diff['removed'])} removed, ~{len(diff['changed'])} changed"
            )
            if diff["non_registry_added"]:
                header_parts.append(f"**{len(diff['non_registry_added'])} non-registry source(s) added**")
        elif old_commit:
            header_parts.append("new lockfile (not present in previous verified release)")
        else:
            header_parts.append("initial release (no previous lockfile to diff)")

        osv_status = osv.get("status")
        if osv_status == "ok":
            findings = osv.get("findings", [])
            if findings:
                header_parts.append(f"**{len(findings)} OSV advisory(ies)**")
            else:
                header_parts.append("0 OSV advisories")
        elif osv_status == "skipped":
            header_parts.append("OSV scan skipped (scanner not installed)")
        elif osv_status == "error":
            header_parts.append(f"OSV scan error ({_sanitize_text(osv.get('reason', 'unknown'))})")

        lines.append(f"- **`{fname}`:** " + " · ".join(header_parts))

        if diff and diff["non_registry_added"]:
            lines.append("  - Non-registry / git sources added:")
            lines.extend(
                "  " + entry
                for entry in _format_list(
                    diff["non_registry_added"],
                    lambda row: f"- `{_sanitize_text(row[0])}@{_sanitize_text(row[1])}` (`{_sanitize_text(row[2])}`)",
                )
            )
        if diff and diff["added"]:
            lines.append("  - Added:")
            lines.extend(
                "  " + entry
                for entry in _format_list(
                    diff["added"],
                    lambda row: f"- `{_sanitize_text(row[0])}@{_sanitize_text(row[1])}`",
                )
            )
        if diff and diff["changed"]:
            lines.append("  - Changed:")
            lines.extend(
                "  " + entry
                for entry in _format_list(
                    diff["changed"],
                    lambda row: f"- `{_sanitize_text(row[0])}`: `{_sanitize_text(', '.join(row[1]))}` → `{_sanitize_text(', '.join(row[2]))}`",
                )
            )
        if diff and diff["removed"]:
            lines.append("  - Removed:")
            lines.extend(
                "  " + entry
                for entry in _format_list(
                    diff["removed"],
                    lambda row: f"- `{_sanitize_text(row[0])}@{_sanitize_text(row[1])}`",
                )
            )
        if osv_status == "ok" and osv.get("findings"):
            lines.append("  - Known advisories (OSV):")
            lines.extend(
                "  " + entry
                for entry in _format_list(
                    osv["findings"],
                    lambda f: (
                        f"- `{_sanitize_text(f['id'])}`"
                        + (f" ({_sanitize_text(f['severity'])})" if f.get("severity") else "")
                        + f" in `{_sanitize_text(f['package'])}@{_sanitize_text(f['version'])}`"
                        + (f": {_sanitize_text(f['summary'])}" if f.get("summary") else "")
                    ),
                    limit=MAX_VULN_ITEMS,
                )
            )

    if not wasm_reports:
        lines.append("- **WASM imports:** No `.wasm` binary found in package.")
    for wasm in wasm_reports:
        path = _sanitize_text(wasm.get("path", "payload.wasm"))
        kind = wasm.get("kind", "unknown")
        imports = wasm.get("imports", [])
        unexpected = wasm.get("unexpected_imports", [])
        err = wasm.get("parse_error")
        shown = ", ".join(f"`{_sanitize_text(item)}`" for item in imports[:10]) if imports else "none"
        if len(imports) > 10:
            shown += f", … (+{len(imports) - 10} more)"
        status_note = ""
        if unexpected:
            bad = ", ".join(f"`{_sanitize_text(item)}`" for item in unexpected[:10])
            status_note = f" · **Unexpected imports:** {bad}"
        elif err:
            status_note = f" · **Parse error:** {_sanitize_text(err)}"
        else:
            status_note = " · OK (no WASI or ambient imports)"
        lines.append(f"- **WASM `{path}` ({kind}):** imports {shown}{status_note}")

    if old_commit and new_commit:
        lines.append(f"\n_Compared `{old_commit[:12]}` → `{new_commit[:12]}` statically (no plugin code executed)._")
    else:
        lines.append("\n_Checked statically (no plugin code executed)._")

    text = "\n".join(lines)
    if len(text) > MAX_REPORT_CHARS:
        text = text[: MAX_REPORT_CHARS - 20] + "\n… (truncated)"
    return text


def check_release_dependencies(
    source_repo,
    new_commit,
    old_commit,
    package_bytes,
    api_get_json,
    osv_runner=subprocess.run,
):
    """Run static lockfile diff, OSV advisory scan, and WASM import checks."""
    new_root = _list_repo_root(source_repo, new_commit, api_get_json)
    old_root = set()
    if old_commit and old_commit.lower() != new_commit.lower():
        try:
            old_root = _list_repo_root(source_repo, old_commit, api_get_json)
        except urllib.error.HTTPError:
            old_root = set()

    unsupported = [name for name in UNSUPPORTED_LOCKFILES if name in new_root]
    lockfile_reports = []
    total_vulns = 0
    for filename in LOCKFILES:
        if filename not in new_root:
            continue
        try:
            new_bytes = _fetch_file_at(source_repo, filename, new_commit, api_get_json)
            if new_bytes is None:
                continue
            new_deps = parse_lockfile(filename, new_bytes)
            diff = None
            if filename in old_root:
                old_bytes = _fetch_file_at(source_repo, filename, old_commit, api_get_json)
                if old_bytes is not None:
                    old_deps = parse_lockfile(filename, old_bytes)
                    diff = diff_lockfiles(old_deps, new_deps, filename)
            osv = scan_with_osv(filename, new_bytes, runner=osv_runner)
            if osv.get("status") == "ok":
                total_vulns += len(osv.get("findings", []))
            lockfile_reports.append(
                {
                    "filename": filename,
                    "total_packages": len(new_deps),
                    "diff": diff,
                    "osv": osv,
                }
            )
        except (ValueError, urllib.error.HTTPError, json.JSONDecodeError) as error:
            lockfile_reports.append({"filename": filename, "error": str(error)})

    wasm_error = None
    try:
        wasm_reports = inspect_package_wasm(package_bytes)
    except (zipfile.BadZipFile, ValueError) as error:
        wasm_reports = []
        wasm_error = str(error)

    unexpected_wasm = []
    for wasm in wasm_reports:
        unexpected_wasm.extend(wasm.get("unexpected_imports", []))
        if wasm.get("parse_error"):
            unexpected_wasm.append(f"{wasm.get('path', 'payload.wasm')}: {wasm['parse_error']}")
    if wasm_error:
        unexpected_wasm.append(wasm_error)

    markdown = build_dependency_report(
        lockfile_reports,
        unsupported,
        wasm_reports,
        old_commit=old_commit,
        new_commit=new_commit,
    )
    if wasm_error:
        markdown += f"\n- **WASM inspection error:** {_sanitize_text(wasm_error)}"

    summary = {
        "lockfiles_checked": len(lockfile_reports),
        "unsupported_lockfiles": unsupported,
        "vulnerabilities_found": total_vulns,
        "wasm_binaries": len(wasm_reports),
        "unexpected_wasm_imports": unexpected_wasm,
    }
    return summary, markdown
