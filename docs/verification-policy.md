# Release verification policy

A release is listed only when both controls pass:

- **Ed25519 maintainer signature:** signature over canonical JSON containing plugin id, semantic version, source repository, tagged commit, package filename, SHA-256 package digest, and provenance reference. The public-key fingerprint is pinned in the reviewed catalog entry. Key rotation is a separate review; never accept a key supplied only by the release itself.
- **GitHub artifact provenance:** verify the attestation subject digest equals the catalog digest, and verify repository, source ref/tag, commit, and approved workflow identity. Reject missing, mismatched, or unverifiable attestations.

Require public source and an open-source license that allows redistribution of the submitted package. Review dependencies, capabilities, and source-to-package reproducibility. The registry does not certify that a plugin is harmless; it certifies the recorded source, identity, and release evidence passed the stated checks.

Catalog release records are append-only. A withdrawn release remains visible as revoked with reason, time, and maintainer. A compromised key triggers revocation of affected versions and a reviewed rotation. Institutional deployments pin the registry commit and exact hashes.

The registry's `Verify registry release evidence` Action enforces the cryptographic checks on a new or appended release record using the contract in [`registry-format.md`](registry-format.md). It also checks the upstream tag-to-commit binding and leaves review and merge to maintainers. Codexia itself currently verifies Ed25519 package signatures against locally trusted keys; registry discovery, GitHub provenance checks, and institutional enforcement in the app are not yet implemented.
