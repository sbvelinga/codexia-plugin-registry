# Automatic release intake (recommended)

An action can file a **pull request** when an upstream plugin repository publishes a GitHub Release. It must not approve or add the release automatically.

## Recommended event flow

1. Each listed plugin's upstream workflow publishes a GitHub Release and package, signature statement, detached Ed25519 signature, and GitHub artifact attestation.
2. A GitHub App installed on the registry repository receives the upstream `release: published` webhook.
3. The app maps the source repository to `registry/<plugin-id>/plugin.json`, verifies the repository is listed, and opens an Update plugin PR containing plugin id, tag/version, release URL, source commit, package digest, signature URLs, provenance URL, and release-notes URL.
4. Registry automation downloads bounded metadata and checks both proofs. It reports machine-readable failures in the PR check and a comment. It must not merge, alter an existing verified record, grant capabilities, or publish a listing by itself.
5. A maintainer checks the upstream release notes and completes the Update plugin PR checklist. A second maintainer is required for escalated cases in that checklist.

## Why use a GitHub App

`repository_dispatch` can trigger a workflow in this registry, but a plugin repository's default `GITHUB_TOKEN` cannot write issues to a different repository. A cross-repository PAT would work but grants broader long-lived access. Prefer a narrowly scoped GitHub App with permission to read release metadata and create/update issues on this registry only. Store its private key as an Actions secret, rotate it, and never place credentials in plugin repositories or issue payloads.

For an initial small registry, a manual workflow dispatch or maintainer-created issue is safer and simpler. Add webhook automation once there are enough listed plugins to justify operating the App. In either setup, a release event is only an intake signal; both cryptographic checks and human review remain mandatory.
