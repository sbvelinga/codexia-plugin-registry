# Automatic release update PRs

An upstream plugin maintainer can configure a release workflow to send a `repository_dispatch` webhook to this repository. The registry action validates the plugin id and release evidence, prepares an update using the **Plugin release update** template, and opens a pull request. CI then verifies the release. The action never approves or merges the update.

## Recommended event flow

1. The plugin repo publishes a GitHub Release with package, signed statement, detached signature, and GitHub artifact attestation.
2. Its release workflow reads the published release metadata and sends `event_type: plugin_release` with plugin id, source repository, tag, version, commit, asset names/URLs, SHA-256, statement/signature URLs, provenance URL, and notes URL.
3. The plugin maintainer configures a fine-grained token as `CODEXIA_REGISTRY_TOKEN`, restricted to this registry with Contents: read/write and Pull requests: read/write. The workflow sends the dispatch to `sbvelinga/codexia-plugin-registry`.
4. The registry action confirms the source repository matches the listed plugin, validates the tag and release evidence fields, appends one release record and changelog summary on a bot branch, and files an update PR with the exact update-template fields.
5. Registry CI verifies the PR. Update PRs remain open for a 72-hour observation period before maintainer approval. The hold begins at PR creation and exists to allow time for supply-chain incident reports; it is not an automated approval.
6. A maintainer reviews the upstream notes and checklist. The action cannot merge, mark evidence verified, grant capabilities, or bypass CI.

## Why use a GitHub App

The upstream repository's default `GITHUB_TOKEN` cannot write to this registry. For this example setup, the plugin maintainer supplies a fine-grained token restricted to this registry with only the permissions above and stores it as an Actions secret. Never put the token in the dispatch payload or logs. A registry-owned GitHub App service can replace these per-plugin tokens later; it would receive upstream `release: published` webhooks and dispatch the same validated event. A GitHub Actions workflow alone cannot receive arbitrary external webhooks without a caller or webhook service.

Submissions and release updates are pull requests only. Issues are for change requests and discussion, not plugin intake.
