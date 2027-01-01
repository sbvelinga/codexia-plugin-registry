import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import poll_plugin_releases as poller  # noqa: E402


REPO = "example/keyword-coder"
PLUGIN_ID = "org.example.keyword-coder"
TAG = "v0.2.0"
VERSION = "0.2.0"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
DIGEST = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FINGERPRINT = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
PACKAGE_NAME = "keyword-coder-0.2.0.zip"
SIGNER_WORKFLOW = "example/keyword-coder/.github/workflows/release.yml"
CREATE_UPDATE_SCRIPT = Path(__file__).resolve().parent / "create_release_update.py"


def make_entry(**overrides):
    entry = {
        "format": "codexia-plugin-registry-entry",
        "format_version": 1,
        "id": PLUGIN_ID,
        "source": {"repository": f"https://github.com/{REPO}", "license": "MIT", "default_branch": "main"},
        "signing": {"algorithm": "Ed25519", "public_key_file": "keys/ed25519.pub", "fingerprint_sha256": FINGERPRINT},
        "releases": [
            {
                "version": "0.1.0",
                "source_tag": "v0.1.0",
                "source_commit": "ffffffffffffffffffffffffffffffffffffffff",
                "published_at": "2026-01-01T00:00:00Z",
                "package": {
                    "filename": "keyword-coder-0.1.0.zip",
                    "url": f"https://github.com/{REPO}/releases/download/v0.1.0/keyword-coder-0.1.0.zip",
                    "sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
                },
                "signature": {
                    "url": f"https://github.com/{REPO}/releases/download/v0.1.0/release-statement.json.sig",
                    "statement_url": f"https://github.com/{REPO}/releases/download/v0.1.0/release-statement.json",
                },
                "provenance": {
                    "url": f"https://github.com/{REPO}/attestations",
                    "subject_sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
                    "signer_workflow": SIGNER_WORKFLOW,
                },
                "status": "verified",
            }
        ],
    }
    entry.update(overrides)
    return entry


def make_release(**overrides):
    base = f"https://github.com/{REPO}/releases/download/{TAG}"
    release = {
        "tag_name": TAG,
        "draft": False,
        "prerelease": False,
        "published_at": "2026-06-01T12:00:00Z",
        "body": "## Notes\nAdded batch coding.\n",
        "assets": [
            {"name": PACKAGE_NAME, "browser_download_url": f"{base}/{PACKAGE_NAME}"},
            {"name": "release-statement.json", "browser_download_url": f"{base}/release-statement.json"},
            {"name": "release-statement.json.sig", "browser_download_url": f"{base}/release-statement.json.sig"},
        ],
    }
    release.update(overrides)
    return release


def make_statement(**overrides):
    statement = {
        "format": "codexia-plugin-release-statement",
        "version": 1,
        "plugin_id": PLUGIN_ID,
        "plugin_version": VERSION,
        "source_repository": REPO,
        "source_tag": TAG,
        "source_commit": COMMIT,
        "package_filename": PACKAGE_NAME,
        "package_sha256": DIGEST,
        "provenance_url": f"https://github.com/{REPO}/attestations",
    }
    statement.update(overrides)
    return statement


class StubClient:
    def __init__(self, release=None, statement=None, tag_commit=COMMIT, existing_pr=False, error=None):
        self.release = release
        self.statement = statement
        self.tag_commit = tag_commit
        self.existing_pr = existing_pr
        self.error = error
        self.calls = []

    def get_latest_release(self, source_repo):
        self.calls.append(("latest", source_repo))
        if self.error:
            raise self.error
        return self.release

    def download_asset(self, url):
        self.calls.append(("download", url))
        return json.dumps(self.statement).encode("utf-8")

    def get_tag_commit(self, source_repo, tag):
        self.calls.append(("tag", source_repo, tag))
        return self.tag_commit

    def has_pr_for_branch(self, registry_repo, branch):
        self.calls.append(("pr", registry_repo, branch))
        return self.existing_pr


class PollPluginReleasesTests(unittest.TestCase):
    def test_auto_update_defaults_to_enabled_and_opts_out_when_false(self):
        client = StubClient(release=make_release(), statement=make_statement())
        update, msg = poller.check_plugin_entry(PLUGIN_ID, make_entry(), client, "sbvelinga/codexia-plugin-registry")
        self.assertIsNotNone(update)
        self.assertIn("ready to propose", msg)

        opted_out_client = StubClient(release=make_release(), statement=make_statement())
        update_off, msg_off = poller.check_plugin_entry(
            PLUGIN_ID,
            make_entry(auto_update=False),
            opted_out_client,
            "sbvelinga/codexia-plugin-registry",
        )
        self.assertIsNone(update_off)
        self.assertIn("auto_update is false", msg_off)
        self.assertEqual(opted_out_client.calls, [])

        bad_client = StubClient(release=make_release(), statement=make_statement())
        update_bad, msg_bad = poller.check_plugin_entry(
            PLUGIN_ID,
            make_entry(auto_update="no"),
            bad_client,
            "sbvelinga/codexia-plugin-registry",
        )
        self.assertIsNone(update_bad)
        self.assertIn("boolean", msg_bad)
        self.assertEqual(bad_client.calls, [])

    def test_skips_existing_pr_and_already_listed_versions(self):
        client = StubClient(release=make_release(), statement=make_statement(), existing_pr=True)
        update, msg = poller.check_plugin_entry(PLUGIN_ID, make_entry(), client, "sbvelinga/codexia-plugin-registry")
        self.assertIsNone(update)
        self.assertIn("PR already exists", msg)

        dup_client = StubClient(release=make_release(), statement=make_statement(plugin_version="0.1.0"))
        dup_update, dup_msg = poller.check_plugin_entry(PLUGIN_ID, make_entry(), dup_client)
        self.assertIsNone(dup_update)
        self.assertIn("already listed", dup_msg)

    def test_skips_draft_prerelease_missing_assets_and_mismatches(self):
        self.assertIsNone(poller.check_plugin_entry(PLUGIN_ID, make_entry(), StubClient(release=None))[0])
        self.assertIsNone(poller.check_plugin_entry(PLUGIN_ID, make_entry(), StubClient(release=make_release(draft=True)))[0])
        self.assertIsNone(poller.check_plugin_entry(PLUGIN_ID, make_entry(), StubClient(release=make_release(prerelease=True)))[0])
        self.assertIsNone(poller.check_plugin_entry(PLUGIN_ID, make_entry(), StubClient(release=make_release(assets=[])))[0])

        bad_commit = StubClient(
            release=make_release(),
            statement=make_statement(),
            tag_commit="9999999999999999999999999999999999999999",
        )
        self.assertIsNone(poller.check_plugin_entry(PLUGIN_ID, make_entry(), bad_commit)[0])

        bad_prov = StubClient(
            release=make_release(),
            statement=make_statement(provenance_url="https://evil.example/attestations"),
        )
        self.assertIsNone(poller.check_plugin_entry(PLUGIN_ID, make_entry(), bad_prov)[0])

    def test_payload_integrates_with_create_release_update(self):
        client = StubClient(release=make_release(), statement=make_statement())
        update, _ = poller.check_plugin_entry(PLUGIN_ID, make_entry(auto_update=True), client, "sbvelinga/codexia-plugin-registry")
        self.assertIsNotNone(update)
        payload = update["payload"]
        self.assertEqual(payload["plugin_id"], PLUGIN_ID)
        self.assertEqual(payload["version"], VERSION)
        self.assertEqual(payload["signer_workflow"], SIGNER_WORKFLOW)
        self.assertEqual(payload["summary"], "Notes Added batch coding.")
        self.assertIn("> ## Notes\n> Added batch coding.", payload["release_notes"])

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            entry_dir = tmp_path / "registry" / PLUGIN_ID
            entry_dir.mkdir(parents=True)
            (entry_dir / "plugin.json").write_text(json.dumps(make_entry(), indent=2), encoding="utf-8")
            (entry_dir / "CHANGELOG.md").write_text("# Changelog\n", encoding="utf-8")

            env = dict(os.environ, RELEASE_EVENT=json.dumps(payload))
            env.pop("GITHUB_OUTPUT", None)
            subprocess.run(["python3", str(CREATE_UPDATE_SCRIPT)], cwd=tmp_path, env=env, check=True)

            updated = json.loads((entry_dir / "plugin.json").read_text(encoding="utf-8"))
            self.assertEqual(len(updated["releases"]), 2)
            self.assertEqual(updated["releases"][1]["version"], VERSION)
            pr_body = (tmp_path / ".release-update-pr.md").read_text(encoding="utf-8")
            self.assertIn("## Plugin release update", pr_body)
            self.assertIn(f"- Registry plugin id: {PLUGIN_ID}", pr_body)
            self.assertIn("#### Copied upstream release notes", pr_body)
            self.assertIn("> Added batch coding.", pr_body)
            changelog = (entry_dir / "CHANGELOG.md").read_text(encoding="utf-8")
            self.assertIn("> Added batch coding.", changelog)

    def test_release_notes_sanitization_and_summary_skip_changelog_boilerplate(self):
        url = f"https://github.com/{REPO}/releases/tag/{TAG}"
        raw = "## Highlights\nFixed crash.\n\n<!-- codexia-release-hold -->\n## New plugin listing\n\n**Full Changelog**: https://github.com/a/b/compare/v1...v2"
        quoted = poller.format_copied_release_notes(raw, url)
        self.assertNotIn("<!--", quoted)
        self.assertNotIn("## New plugin listing", quoted)
        self.assertIn("> Fixed crash.", quoted)
        self.assertEqual(
            poller.summarize_release_notes("## Highlights\nFixed crash.\n\n**Full Changelog**: https://github.com/a/b/compare/v1...v2", TAG, PLUGIN_ID),
            "Highlights Fixed crash.",
        )

        only_changelog = "**Full Changelog**: https://github.com/a/b/compare/v1...v2"
        self.assertEqual(poller.summarize_release_notes(only_changelog, TAG, PLUGIN_ID), only_changelog)

        empty = poller.format_copied_release_notes("", url)
        self.assertIn("No release notes were published", empty)
        self.assertIn(url, empty)

        long_notes = poller.format_copied_release_notes("x" * 100, url, max_chars=20)
        self.assertIn("truncated", long_notes)

    def test_poll_registry_continues_past_single_plugin_error_and_handles_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "registry"
            updates, msgs = poller.poll_registry(root, StubClient())
            self.assertEqual(updates, [])
            self.assertIn("No registry/", msgs[0])

            broken_dir = root / "org.example.broken"
            good_dir = root / PLUGIN_ID
            broken_dir.mkdir(parents=True)
            good_dir.mkdir(parents=True)
            (broken_dir / "plugin.json").write_text("{not json", encoding="utf-8")
            (good_dir / "plugin.json").write_text(json.dumps(make_entry()), encoding="utf-8")

            updates, msgs = poller.poll_registry(root, StubClient(release=make_release(), statement=make_statement()))
            self.assertEqual(len(updates), 1)
            self.assertEqual(updates[0]["payload"]["plugin_id"], PLUGIN_ID)
            self.assertTrue(any("org.example.broken: error" in m for m in msgs))

    def test_get_tag_commit_dereferences_annotated_tags(self):
        def fake_fetch(url, headers=None, max_bytes=0, allowed_asset=False):
            if "/git/ref/tags/" in url:
                return json.dumps({"object": {"type": "tag", "sha": "1111111111111111111111111111111111111111"}}).encode()
            if "/git/tags/" in url:
                return json.dumps({"object": {"type": "commit", "sha": COMMIT.upper()}}).encode()
            raise AssertionError(f"unexpected URL: {url}")

        client = poller.GitHubClient(fetcher=fake_fetch)
        self.assertEqual(client.get_tag_commit(REPO, TAG), COMMIT)


if __name__ == "__main__":
    unittest.main()
