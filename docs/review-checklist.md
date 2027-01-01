# Maintainer review checklist

## New plugin admission

- [ ] PR uses the New plugin template and adds one `registry/<plugin-id>/` directory.
- [ ] Stable reverse-domain id is unique and agrees with upstream `plugin.json`.
- [ ] Source repository is public; license is open source and covers the submitted code and redistribution.
- [ ] Maintainer identities and contact links are present; signing key is published in the source repo and registry entry.
- [ ] Submitter is authorized by the plugin maintainer and the listing permission in the PR covers this registry's metadata, descriptions, links, and verification records.
- [ ] Plugin API range and contribution types match the package manifest and current Codexia contracts.
- [ ] Every requested capability is disclosed and justified; no unexplained or broader request is accepted.
- [ ] Source at the recorded tag and commit was reviewed; package can be reproduced or its build path is documented.
- [ ] Automated release verification passed for the exact PR head; the verification result comment is present.
- [ ] Privacy, network egress, data handling, dependencies, and known limitations are described.
- [ ] No secrets, private keys, binaries, or unrelated files were committed.
- [ ] Registry entry validates; README and upstream release-history link are useful to users.

## Release update

- [ ] PR uses the Update plugin template and names the existing plugin id.
- [ ] Upstream release-history URL, exact notes link, and copied release notes in the PR body are included; reviewer compared them with the source repository's release page.
- [ ] Version is new and matches the upstream tag, release artifact, and source commit.
- [ ] Existing release records remain unchanged; new record is appended.
- [ ] Automated release verification passed for the exact PR head; the verification result comment is present.
- [ ] API compatibility and capability changes are called out explicitly; capability increases receive focused review.
- [ ] Key changes use the separate key-rotation process and are not inferred from the new artifact.
- [ ] Any breaking changes, security fixes, migrations, and user-visible changes are summarized in the registry changelog.
- [ ] If evidence fails, release is not marked verified; if withdrawn, the reason and revocation date are recorded.

Approval requires a second maintainer for first admission, key rotation, new egress capabilities, and releases following a security incident.

The verification workflow checks that the release tag resolves to the declared full commit, the downloaded package matches its SHA-256, the canonical release statement matches the registry entry and verifies with the pinned Ed25519 key, GitHub artifact provenance matches the repository, tag, commit, workflow identity, and package, and any packaged `.wasm` binary imports only allowed Codexia host interfaces. It also posts a static dependency diff and `osv-scanner` advisory summary for Rust (`Cargo.lock`) and JS/TS lockfiles. Its result comment updates the automated item in the PR checklist: checked on success, unchecked on failure. Maintainers still complete the remaining review items.
