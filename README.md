# Codexia Plugin Registry

Public catalog proposal for open-source Codexia plugins and data packs. Closed-source plugins are not accepted. A registry listing is not a capability grant and does not mean Codexia already enforces registry membership; app integration is a separate follow-up.

## License and reuse

Registry materials are all rights reserved: this repository does not grant permission to copy, mirror, republish, or create another registry from its materials. Codexia-owned software code, if present, follows the app's MIT OR Apache-2.0 license. Plugin code, packages, documentation, names, and marks remain under their owners' terms. Listing a plugin here does not grant another registry permission to include it; that registry must obtain permission from the plugin maintainer. See [`LICENSE`](LICENSE).

## Submission

Only pull requests using the **New plugin** or **Plugin release update** template are accepted. Do not open PRs that directly edit other files in this repository; the accepted-plugin list below is generated automatically. Plugin submissions and release updates are never filed as issues.

The PR intake workflow labels valid submissions and posts the maintainer review checklist as the first comment. A second check validates the registry entry and verifies the release tag, bounded package download, digest, Ed25519 statement, and GitHub artifact attestation. PRs that appear to be submissions but do not follow the template get a notice and 48 hours to fix it. Other PRs are automatically closed, except PRs opened by [@sbvelinga](https://github.com/sbvelinga).

If you want a change to the registry rules, website, or repository files, open an issue to discuss it. If a submission needs revisions, use an issue to discuss the requested changes, then update or reopen the submission through the appropriate PR template.

## Accepted plugins

This list is generated from accepted registry entries. It updates after an approved plugin or release update is merged.

<!-- accepted-plugins:start -->

| Plugin | Version | License | Summary | Source |
| --- | --- | --- | --- | --- |
| [Codexia Example Keyword Coder](registry/org.codexia.example.keyword-coder/README.md) | `0.1.0` | MIT | Finds keyword matches in granted segments and proposes codings for analyst review. | [Source](https://github.com/sbvelinga/codexia-example-plugin) |
<!-- accepted-plugins:end -->

## Verify every release with both checks

1. The maintainer signs a canonical release statement with Ed25519. It binds plugin id, version, source commit, package filename and SHA-256 digest, plus the provenance reference.
2. GitHub artifact provenance must attest the exact digest from the declared repository, tag, commit, and approved workflow.

Both must verify. Release entries are immutable; updates add a new version. Key rotation and revocation require explicit reviewed records. Institutions should pin a registry commit and allow-list exact package digests.

For a new release, use the **Plugin release update** pull request template and include the plugin repository's release-history link and exact release notes. Maintainers use [`docs/review-checklist.md`](docs/review-checklist.md) for admission and release reviews.

See `docs/verification-policy.md`, `docs/registry-format.md`, and [`docs/plugin-entry.md`](docs/plugin-entry.md) for the registry contract. The main Codexia repository is currently private: [codexia/codexia-rs](https://github.com/codexia/codexia-rs). Codexia's existing host supports content-hash grants and Ed25519 signatures against locally trusted keys; registry discovery, provenance checks, and strict institutional enforcement in the app are not implemented yet.

Release-event automation is described in [`docs/release-intake-automation.md`](docs/release-intake-automation.md). A scheduled GitHub Actions workflow polls listed plugins hourly for new releases and opens draft update PRs automatically (opt out with `"auto_update": false` in `plugin.json`); submissions remain PR-only, and maintainers still review the evidence and approve the registry change.
