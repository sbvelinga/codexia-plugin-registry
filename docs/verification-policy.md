# Release verification policy

A release is listed only when both controls pass:

- **Ed25519 maintainer signature:** signature over canonical JSON containing plugin id, semantic version, source repository, tagged commit, package filename, SHA-256 package digest, and provenance reference. The public-key fingerprint is pinned in the reviewed catalog entry. Key rotation is a separate review; never accept a key supplied only by the release itself.
- **GitHub artifact provenance:** verify the attestation subject digest equals the catalog digest, and verify repository, source ref/tag, commit, and approved workflow identity. Reject missing, mismatched, or unverifiable attestations.
- **Static WASM import check:** inspect `*.wasm` binaries inside the release archive and fail if any import is outside the allowed Codexia WIT host interfaces (`codexia:plugin/host` or `codexia:transcription/media-host`), blocking WASI or ambient host imports regardless of whether the plugin was compiled from Rust or TypeScript/JavaScript.

In addition, verification runs a **static, non-executing dependency review** (`scripts/check_dependencies.py`) across both Rust and TypeScript/JavaScript lockfiles at the exact release commit (`Cargo.lock`, `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `bun.lock`, `deno.lock`). It posts added, removed, changed, and non-registry/git dependencies relative to the previous verified release, together with known advisories reported by pinned `osv-scanner` (`v2.8.1`), inside the verification result comment for review during the 72-hour hold.

Require public source and an open-source license that allows redistribution of the submitted package. Review dependencies, capabilities, and source-to-package reproducibility. The registry does not certify that a plugin is harmless; it certifies the recorded source, identity, and release evidence passed the stated checks.

Catalog release records are append-only. A withdrawn release remains visible as revoked with reason, time, and maintainer. A compromised key triggers revocation of affected versions and a reviewed rotation. Institutional deployments pin the registry commit and exact hashes.

The registry's `Verify registry release evidence` Action enforces the cryptographic checks on a new or appended release record using the contract in [`registry-format.md`](registry-format.md). It also checks the upstream tag-to-commit binding and leaves review and merge to maintainers. Codexia itself currently verifies Ed25519 package signatures against locally trusted keys; registry discovery, GitHub provenance checks, and institutional enforcement in the app are not yet implemented.
