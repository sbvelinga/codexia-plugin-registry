# Registry format (v1 verification contract)

One directory per plugin id: `registry/<reverse-domain-id>/plugin.json`. Each entry records name, summary, homepage, public source URL, SPDX license id, maintainer, plugin API range, contribution kinds, requested capabilities, and an ordered array of immutable releases.

Each release records version, source tag and commit, package URL, filename, SHA-256 digest, Ed25519 key fingerprint and signature URL, GitHub provenance URL and attested subject digest, publication time, and status (`verified` or `revoked`). The provenance subject digest must equal the package digest. Unknown fields and duplicate ids or versions are rejected by validators.

The recommended directory contents and PR shape are detailed in [`plugin-entry.md`](plugin-entry.md). For v1 release verification, `keys/ed25519.pub` is an OpenSSL PEM-encoded Ed25519 public key. Its fingerprint is the lowercase SHA-256 of the DER SubjectPublicKeyInfo bytes.

The detached signature is Ed25519 over the exact bytes of `release-statement.json`. The statement is UTF-8 JSON with lexicographically sorted keys, compact separators (no spaces), no byte-order mark, and no trailing newline. Its complete schema is:

```json
{"format":"codexia-plugin-release-statement","package_filename":"org.example.keyword-coder-1.0.0.zip","package_sha256":"<64 lowercase hex characters>","plugin_id":"org.example.keyword-coder","plugin_version":"1.0.0","provenance_url":"https://github.com/example/keyword-coder/attestations/...","source_commit":"<40 lowercase hex characters>","source_repository":"example/keyword-coder","source_tag":"v1.0.0","version":1}
```

The verifier checks that statement fields exactly match the catalog, resolves the upstream tag to the declared commit, downloads the release asset with a 128 MiB cap, checks its SHA-256, verifies the Ed25519 signature, and runs `gh attestation verify` against the source repository, tag ref, exact commit, and pinned `provenance.signer_workflow`. Evidence files and the package must be assets on the same canonical GitHub Release URL. `signer_workflow` is a workflow identity accepted by the GitHub CLI `--signer-workflow` option. Verification runs on the trusted base branch and reads PR files through the GitHub API; it does not execute contributor code.
