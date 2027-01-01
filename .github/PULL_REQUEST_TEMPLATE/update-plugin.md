## Plugin release update

Use this template to append one immutable release to an existing registry entry. Never replace or edit the bytes/evidence of an earlier release.

### Release identity

- Registry plugin id:
- Maintainer authorization: I am authorized by the plugin maintainer to submit this release update and maintain its listing in the Codexia Plugin Registry.
- Upstream source repository:
- Upstream GitHub Release URL:
- Release tag and version:
- Full source commit SHA:
- Package URL and filename:
- SHA-256 digest:

### Upstream release history

- Release-history/changelog URL in the plugin repository:
- Exact release-notes URL for this version:
- Summary of changes copied or paraphrased from those notes:
- Breaking changes or migration steps:
- Security fixes:
- New/changed capabilities, data handling, or egress:
- API compatibility changes:

#### Copied upstream release notes

<!-- Copy the upstream release notes for this version below, or state why none were published. -->

### Verification evidence

- Ed25519 public-key fingerprint:
- Signed statement URL:
- Detached signature URL:
- GitHub provenance URL:
- Provenance repository/tag/commit/workflow verified: [ ]
- Attested subject digest equals package SHA-256: [ ]
- Signature verifies over the canonical statement: [ ]

### Checklist

- [ ] Appended a release record to `registry/<plugin-id>/plugin.json`.
- [ ] Preserved all earlier verified release records unchanged.
- [ ] Updated `registry/<plugin-id>/CHANGELOG.md` with the upstream notes link and review summary.
- [ ] Completed the release-update section of `docs/review-checklist.md`.
- [ ] This PR does not mark the release verified before both proofs pass.
