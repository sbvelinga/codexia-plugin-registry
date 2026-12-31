# Codexia Plugin Registry

Public catalog proposal for open-source Codexia plugins and data packs. Closed-source plugins are not accepted. A registry listing is not a capability grant and does not mean Codexia already enforces registry membership; app integration is a separate follow-up.

## Submission

Open a Plugin submission issue with the public source repository, open-source license, stable plugin id, version, Codexia API range, package format, maintainer contact, Ed25519 public-key fingerprint, and requested capabilities with reasons. After initial review, submit a pull request using the **New plugin** template. Each plugin gets one directory under `registry/<plugin-id>/`; the PR template and [`docs/plugin-entry.md`](docs/plugin-entry.md) specify its files.

## Verify every release with both checks

1. The maintainer signs a canonical release statement with Ed25519. It binds plugin id, version, source commit, package filename and SHA-256 digest, plus the provenance reference.
2. GitHub artifact provenance must attest the exact digest from the declared repository, tag, commit, and approved workflow.

Both must verify. Release entries are immutable; updates add a new version. Key rotation and revocation require explicit reviewed records. Institutions should pin a registry commit and allow-list exact package digests.

For a new release, use the **Update plugin** pull request template and include the plugin repository's release-history link and exact release notes. Maintainers use [`docs/review-checklist.md`](docs/review-checklist.md) for admission and release reviews.

See `docs/verification-policy.md`, `docs/registry-format.md`, and [`docs/plugin-entry.md`](docs/plugin-entry.md) for the draft details. The main Codexia repository is currently private: [codexia/codexia-rs](https://github.com/codexia/codexia-rs). Codexia's existing host supports content-hash grants and Ed25519 signatures against locally trusted keys; registry discovery, provenance checks, and strict institutional enforcement are not implemented yet.

Release-event automation is described in [`docs/release-intake-automation.md`](docs/release-intake-automation.md). It can open an intake issue automatically, but a maintainer must still verify both proofs and approve the registry update.
