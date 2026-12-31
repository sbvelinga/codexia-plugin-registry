# Codexia Plugin Registry

Public catalog proposal for open-source Codexia plugins and data packs. Closed-source plugins are not accepted. A registry listing is not a capability grant and does not mean Codexia already enforces registry membership; app integration is a separate follow-up.

## Submission

Open a Plugin submission issue with the public source repository, open-source license, stable plugin id, version, Codexia API range, package format, maintainer contact, Ed25519 public-key fingerprint, and requested capabilities with reasons. After initial review, maintainers will ask for a catalog pull request under `plugins/<plugin-id>/`.

## Verify every release with both checks

1. The maintainer signs a canonical release statement with Ed25519. It binds plugin id, version, source commit, package filename and SHA-256 digest, plus the provenance reference.
2. GitHub artifact provenance must attest the exact digest from the declared repository, tag, commit, and approved workflow.

Both must verify. Release entries are immutable; updates add a new version. Key rotation and revocation require explicit reviewed records. Institutions should pin a registry commit and allow-list exact package digests.

See `docs/verification-policy.md` and `docs/registry-format.md` for the draft details. Codexia's existing host supports content-hash grants and Ed25519 signatures against locally trusted keys; registry discovery, provenance checks, and strict institutional enforcement are not implemented yet.
