#!/usr/bin/env python3
"""Tests for static dependency and WebAssembly import checks."""

import base64
import io
import json
import pathlib
import subprocess
import unittest
import zipfile
from unittest import mock

import check_dependencies as cd


def _encode_uleb128(value):
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _encode_name(text):
    raw = text.encode("utf-8")
    return _encode_uleb128(len(raw)) + raw


def _make_component_wasm(import_names):
    body = bytearray()
    body.extend(_encode_uleb128(len(import_names)))
    for name in import_names:
        body.append(0x00)  # plain importname
        body.extend(_encode_name(name))
        body.extend(b"\x05\x00")  # instance extern desc, typeidx 0
    section = b"\x0a" + _encode_uleb128(len(body)) + bytes(body)
    return cd.WASM_MAGIC + cd.WASM_COMPONENT_VERSION + section


def _make_core_wasm(module_name, field_name):
    body = bytearray(b"\x01")
    body.extend(_encode_name(module_name))
    body.extend(_encode_name(field_name))
    body.extend(b"\x00\x00")  # func import, typeidx 0
    section = b"\x02" + _encode_uleb128(len(body)) + bytes(body)
    return cd.WASM_MAGIC + cd.WASM_CORE_VERSION + section


def _make_zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


class LockfileParsingAndDiffTests(unittest.TestCase):
    def test_cargo_lock_diff_and_git_source(self):
        old_lock = b"""
version = 3

[[package]]
name = "serde"
version = "1.0.210"
source = "registry+https://github.com/rust-lang/crates.io-index"
"""
        new_lock = b"""
version = 3

[[package]]
name = "serde"
version = "1.0.215"
source = "registry+https://github.com/rust-lang/crates.io-index"

[[package]]
name = "evil"
version = "0.1.0"
source = "git+https://github.com/example/evil?rev=abc"
"""
        old_deps = cd.parse_lockfile("Cargo.lock", old_lock)
        new_deps = cd.parse_lockfile("Cargo.lock", new_lock)
        diff = cd.diff_lockfiles(old_deps, new_deps, "Cargo.lock")
        self.assertEqual(diff["added"], [("evil", "0.1.0")])
        self.assertEqual(diff["removed"], [])
        self.assertEqual(diff["changed"], [("serde", ["1.0.210"], ["1.0.215"])])
        self.assertEqual(
            diff["non_registry_added"],
            [("evil", "0.1.0", "git+https://github.com/example/evil?rev=abc")],
        )

    def test_package_lock_v2_and_non_registry(self):
        old_lock = json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "": {"name": "demo"},
                    "node_modules/lodash": {
                        "version": "4.17.20",
                        "resolved": "https://registry.npmjs.org/lodash/-/lodash-4.17.20.tgz",
                    },
                    "node_modules/old-pkg": {
                        "version": "1.0.0",
                        "resolved": "https://registry.npmjs.org/old-pkg/-/old-pkg-1.0.0.tgz",
                    },
                },
            }
        ).encode("utf-8")
        new_lock = json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "": {"name": "demo"},
                    "node_modules/lodash": {
                        "version": "4.17.21",
                        "resolved": "https://registry.npmjs.org/lodash/-/lodash-4.17.21.tgz",
                    },
                    "node_modules/@scope/custom": {
                        "version": "0.2.0",
                        "resolved": "git+https://example.invalid/custom.git",
                    },
                },
            }
        ).encode("utf-8")
        diff = cd.diff_lockfiles(
            cd.parse_lockfile("package-lock.json", old_lock),
            cd.parse_lockfile("package-lock.json", new_lock),
            "package-lock.json",
        )
        self.assertEqual(diff["added"], [("@scope/custom", "0.2.0")])
        self.assertEqual(diff["removed"], [("old-pkg", "1.0.0")])
        self.assertEqual(diff["changed"], [("lodash", ["4.17.20"], ["4.17.21"])])
        self.assertEqual(len(diff["non_registry_added"]), 1)

    def test_package_lock_v1(self):
        raw = json.dumps(
            {
                "lockfileVersion": 1,
                "dependencies": {
                    "a": {
                        "version": "1.0.0",
                        "resolved": "https://registry.npmjs.org/a/-/a-1.0.0.tgz",
                        "dependencies": {
                            "b": {"version": "2.0.0", "resolved": "https://registry.npmjs.org/b/-/b-2.0.0.tgz"}
                        },
                    }
                },
            }
        ).encode("utf-8")
        deps = cd.parse_lockfile("package-lock.json", raw)
        self.assertIn(("a", "1.0.0"), deps)
        self.assertIn(("b", "2.0.0"), deps)

    def test_pnpm_yarn_bun_deno_parsers(self):
        pnpm = b"""
lockfileVersion: '9.0'
packages:
  '@scope/alpha@1.2.3':
    resolution: {integrity: sha512-abc, tarball: https://registry.npmjs.org/@scope/alpha/-/alpha-1.2.3.tgz}
  beta@2.0.0(react@18.0.0):
    resolution: {integrity: sha512-def}
settings:
  autoInstallPeers: true
"""
        pnpm_deps = cd.parse_lockfile("pnpm-lock.yaml", pnpm)
        self.assertIn(("@scope/alpha", "1.2.3"), pnpm_deps)
        self.assertIn(("beta", "2.0.0"), pnpm_deps)

        yarn_classic = b"""
# yarn lockfile v1
"foo@^1.0.0", "foo@~1.2.0":
  version "1.2.3"
  resolved "https://registry.yarnpkg.com/foo/-/foo-1.2.3.tgz"
"""
        yarn_deps = cd.parse_lockfile("yarn.lock", yarn_classic)
        self.assertEqual(yarn_deps[("foo", "1.2.3")], "https://registry.yarnpkg.com/foo/-/foo-1.2.3.tgz")

        yarn_berry = b"""
__metadata:
  version: 8
"@scope/bar@npm:^2.0.0":
  version: 2.1.0
  resolution: "@scope/bar@npm:2.1.0"
"""
        self.assertIn(("@scope/bar", "2.1.0"), cd.parse_lockfile("yarn.lock", yarn_berry))

        bun = b"""
{
  // comment allowed in bun.lock
  "lockfileVersion": 1,
  "packages": {
    "zod": ["zod@3.24.0", "", {}, "sha512-xyz",],
    "weird": ["weird@1.0.0", "git+https://example.invalid/weird.git"],
  },
}
"""
        bun_deps = cd.parse_lockfile("bun.lock", bun)
        self.assertIn(("zod", "3.24.0"), bun_deps)
        self.assertEqual(bun_deps[("weird", "1.0.0")], "git+https://example.invalid/weird.git")

        deno = json.dumps(
            {
                "version": "4",
                "packages": {
                    "npm": {"chalk@5.3.0": {"integrity": "sha512-x"}},
                    "jsr": {"@std/path@1.0.0": {"integrity": "abc"}},
                },
            }
        ).encode("utf-8")
        deno_deps = cd.parse_lockfile("deno.lock", deno)
        self.assertIn(("chalk", "5.3.0"), deno_deps)
        self.assertIn(("@std/path", "1.0.0"), deno_deps)

    def test_oversized_and_malformed_lockfiles_fail_cleanly(self):
        with self.assertRaises(ValueError):
            cd.parse_lockfile("package-lock.json", b" " * (cd.MAX_LOCKFILE_BYTES + 1))
        with self.assertRaises(ValueError):
            cd.parse_lockfile("package-lock.json", b"[]")


class WasmInspectionTests(unittest.TestCase):
    def test_allowed_and_unexpected_component_imports(self):
        ok_wasm = _make_component_wasm(["codexia:plugin/host@1.0.0"])
        res = cd.inspect_wasm_imports(ok_wasm)
        self.assertEqual(res["kind"], "component")
        self.assertEqual(res["imports"], ["codexia:plugin/host@1.0.0"])
        self.assertEqual(res["unexpected_imports"], [])
        self.assertIsNone(res["parse_error"])

        media_wasm = _make_component_wasm(["codexia:transcription/media-host@2.0.0"])
        self.assertEqual(cd.inspect_wasm_imports(media_wasm)["unexpected_imports"], [])

        bad_wasm = _make_component_wasm(
            ["codexia:plugin/host@1.0.0", "wasi:io/error@0.2.0", "codexia:plugin/host-evil@1.0.0"]
        )
        bad_res = cd.inspect_wasm_imports(bad_wasm)
        self.assertEqual(bad_res["unexpected_imports"], ["wasi:io/error@0.2.0", "codexia:plugin/host-evil@1.0.0"])

    def test_core_module_and_truncated_wasm_rejected(self):
        core = _make_core_wasm("wasi_snapshot_preview1", "fd_write")
        core_res = cd.inspect_wasm_imports(core)
        self.assertEqual(core_res["kind"], "core")
        self.assertEqual(core_res["unexpected_imports"], ["wasi_snapshot_preview1::fd_write"])

        trunc = cd.WASM_MAGIC + cd.WASM_COMPONENT_VERSION + b"\x0a\x50\x01\x00"
        trunc_res = cd.inspect_wasm_imports(trunc)
        self.assertIsNotNone(trunc_res["parse_error"])

    def test_real_codexia_fixture_components_if_present(self):
        fixtures = pathlib.Path("/d3/Codexia/crates/plugin-host/tests/fixtures")
        if not fixtures.exists():
            self.skipTest("Codexia fixtures directory not present")
        paths = sorted(fixtures.glob("*-package/payload.wasm"))
        self.assertGreaterEqual(len(paths), 1)
        for path in paths:
            res = cd.inspect_wasm_imports(path.read_bytes())
            self.assertEqual(res["kind"], "component", str(path))
            self.assertEqual(res["unexpected_imports"], [], str(path))
            self.assertIsNone(res["parse_error"], str(path))

    def test_inspect_package_wasm_skips_macos_metadata(self):
        pkg = _make_zip(
            {
                "plugin.json": b"{}",
                "__MACOSX/._payload.wasm": b"junk",
                "payload.wasm": _make_component_wasm(["codexia:plugin/host@1.0.0"]),
            }
        )
        reports = cd.inspect_package_wasm(pkg)
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["path"], "payload.wasm")
        self.assertEqual(reports[0]["unexpected_imports"], [])


class EndToEndDependencyReportTests(unittest.TestCase):
    def test_check_release_dependencies_blob_fallback_osv_and_sanitization(self):
        old_sha = "1" * 40
        new_sha = "2" * 40
        blob_sha = "3" * 40
        old_lock = json.dumps({"lockfileVersion": 3, "packages": {"": {}, "node_modules/a": {"version": "1.0.0"}}}).encode()
        new_lock = json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "": {},
                    "node_modules/a": {"version": "2.0.0"},
                    "node_modules/b": {"version": "0.1.0", "resolved": "git+https://evil.invalid/b.git"},
                },
            }
        ).encode()

        def fake_api(path):
            if path == f"repos/owner/repo/contents?ref={new_sha}":
                return [{"name": "package-lock.json", "type": "file"}, {"name": "bun.lockb", "type": "file"}]
            if path == f"repos/owner/repo/contents?ref={old_sha}":
                return [{"name": "package-lock.json", "type": "file"}]
            if path == f"repos/owner/repo/contents/package-lock.json?ref={new_sha}":
                # Simulate >1 MiB GitHub response requiring git/blobs fallback
                return {"type": "file", "size": len(new_lock), "encoding": "none", "content": "", "sha": blob_sha}
            if path == f"repos/owner/repo/git/blobs/{blob_sha}":
                return {"encoding": "base64", "content": base64.b64encode(new_lock).decode("ascii")}
            if path == f"repos/owner/repo/contents/package-lock.json?ref={old_sha}":
                return {"type": "file", "size": len(old_lock), "encoding": "base64", "content": base64.b64encode(old_lock).decode("ascii")}
            raise AssertionError(f"Unexpected API path: {path}")

        osv_json = json.dumps(
            {
                "results": [
                    {
                        "packages": [
                            {
                                "package": {"name": "a", "version": "2.0.0", "ecosystem": "npm"},
                                "vulnerabilities": [
                                    {
                                        "id": "GHSA-test-1234",
                                        "summary": "Bad <!-- spoof --> summary",
                                        "database_specific": {"severity": "HIGH"},
                                    }
                                ],
                            }
                        ]
                    }
                ]
            }
        )

        def fake_runner(*args, **kwargs):
            return subprocess.CompletedProcess(args[0], returncode=1, stdout=osv_json, stderr="")

        pkg = _make_zip({"payload.wasm": _make_component_wasm(["codexia:plugin/host@1.0.0"])})
        with mock.patch("shutil.which", return_value="/usr/local/bin/osv-scanner"):
            summary, markdown = cd.check_release_dependencies(
                source_repo="owner/repo",
                new_commit=new_sha,
                old_commit=old_sha,
                package_bytes=pkg,
                api_get_json=fake_api,
                osv_runner=fake_runner,
            )

        self.assertEqual(summary["lockfiles_checked"], 1)
        self.assertEqual(summary["unsupported_lockfiles"], ["bun.lockb"])
        self.assertEqual(summary["vulnerabilities_found"], 1)
        self.assertEqual(summary["unexpected_wasm_imports"], [])
        self.assertIn("package-lock.json", markdown)
        self.assertIn("bun.lockb", markdown)
        self.assertIn("GHSA-test-1234", markdown)
        self.assertIn("non-registry source(s) added", markdown)
        self.assertNotIn("<!--", markdown)
        self.assertNotIn("-->", markdown)


if __name__ == "__main__":
    unittest.main()
