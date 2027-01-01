# Automatic release update PRs

Plugin maintainers do **not** need a registry token, webhook, or GitHub App. A scheduled GitHub Actions workflow inside this repository (`.github/workflows/poll-plugin-releases.yml`) checks listed plugins every hour for new published GitHub Releases and opens draft update PRs automatically.

Maintainers can also trigger a poll manually from the **Actions** tab using `workflow_dispatch`.

## Default behavior and opting out

- **Default (`auto_update` omitted or `true`):** the poller checks the plugin's latest non-draft, non-prerelease GitHub Release automatically.
- **Opt out (`"auto_update": false` in `registry/<plugin-id>/plugin.json`):** the poller skips the plugin completely. Updates for opted-out plugins are submitted manually using the **Plugin release update** pull request template.
- To change `auto_update` for an already-listed plugin, open an issue to request the change.

## Event flow

1. Each hour, `.github/workflows/poll-plugin-releases.yml` runs `scripts/poll_plugin_releases.py` over every `registry/<plugin-id>/plugin.json`.
2. For each plugin where `auto_update` is not `false`, the poller checks `GET /repos/<source_repository>/releases/latest` on GitHub's API.
3. If the latest release is published (not draft or prerelease) and includes `release-statement.json` plus its detached signature (`release-statement.json.sig` or `release-statement.sig`), the poller:
   - fetches `release-statement.json` (bounded to 64 KiB, HTTPS only, GitHub asset hosts only),
   - validates the statement matches the listed plugin id, source repository, and release tag,
   - skips versions already present in `plugin.json` or that already have a PR on branch `automation/plugin-release-<plugin_id>-<version>` (open or closed),
   - checks the package asset URL and provenance URL,
   - resolves the upstream tag (dereferencing annotated tags) and confirms it equals `source_commit`,
   - keeps `provenance.signer_workflow` pinned to the existing registry entry.
4. For each ready update, the workflow runs `scripts/create_release_update.py`, copies the upstream release notes (sanitized and blockquoted) into both `registry/<plugin_id>/CHANGELOG.md` and the PR's `#### Copied upstream release notes` section, commits only `registry/<plugin_id>/plugin.json` and `registry/<plugin_id>/CHANGELOG.md` on a dedicated branch, and opens a **draft** pull request using the **Plugin release update** template.
5. In the same trusted run on `main`, the poller immediately runs `scripts/verify_pr.py` against the new PR and posts a `Verified` or `Failed` result comment containing the static dependency diff (`Cargo.lock` and JS/TS lockfiles), `osv-scanner` advisory summary, and WebAssembly import check. That way, even if GitHub holds a bot PR's `pull_request` workflows for first-time contributor approval, verification still runs right away.
6. Update PRs stay drafts for 72 hours from filing as a supply-chain observation period. `.github/workflows/pr-policy.yml` reverts early conversions to ready and marks the PR ready after the hold expires (it also runs on a 15-minute schedule).
7. Maintainers review the copied upstream release notes and checklist before merging. Automation never approves or merges updates.

## Workflow approval settings

GitHub's **Settings → Actions → General → Fork pull request workflows** policy controls whether `pull_request` workflows run automatically or pause with `action_required`. This repository keeps `first_time_contributors` enabled, which paused the very first PR opened by `github-actions[bot]` until a maintainer approved it. Keep approval enabled for unknown external forks; once `github-actions[bot]` has an approved/merged PR (and because `poll-plugin-releases.yml` now verifies its own PRs directly), bot-opened update PRs do not block on manual approval.

## Repository settings

Enable **Allow GitHub Actions to create and approve pull requests** in this repository's Actions settings so `.github/workflows/poll-plugin-releases.yml` can open draft update PRs.

Submissions and release updates are pull requests only. Issues are for change requests and discussion, not plugin intake.
