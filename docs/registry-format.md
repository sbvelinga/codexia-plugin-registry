# Registry format (draft)

One directory per plugin id: `registry/<reverse-domain-id>/plugin.json`. Each entry records name, summary, homepage, public source URL, SPDX license id, maintainer, plugin API range, contribution kinds, requested capabilities, and an ordered array of immutable releases.

Each release records version, source tag and commit, package URL, filename, SHA-256 digest, Ed25519 key fingerprint and signature URL, GitHub provenance URL and attested subject digest, publication time, and status (`verified` or `revoked`). The provenance subject digest must equal the package digest. Unknown fields and duplicate ids or versions are rejected by validators.

The recommended directory contents and PR shape are detailed in [`plugin-entry.md`](plugin-entry.md). The initial schema and canonical signing bytes must be finalized before a Codexia client consumes this repository. Do not treat this draft file layout as a published compatibility contract yet.
