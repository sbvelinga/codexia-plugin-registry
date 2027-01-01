# Plugin registry entry and pull request structure

## Directory layout

Each accepted plugin owns exactly one directory named by its stable reverse-domain id:

```text
registry/
└── org.example.keyword-coder/
    ├── plugin.json             # current metadata and append-only release records
    ├── README.md               # short user-facing description and install notes
    ├── CHANGELOG.md            # upstream release history link or mirrored notes
    └── keys/
        └── ed25519.pub         # public key only; never commit private key material
```

Do not check package binaries into this repository. `plugin.json` records upstream release URLs and hashes. One PR may add one plugin. A release-update PR changes only that plugin's metadata and changelog, except for a separately reviewed key rotation or correction.

## `plugin.json` fields

The initial format is intentionally human-readable and not yet a compatibility promise. Required fields:

```json
{
  "format": "codexia-plugin-registry-entry",
  "format_version": 1,
  "id": "org.example.keyword-coder",
  "name": "Keyword Coder",
  "summary": "Suggests coding passages that contain a chosen term.",
  "homepage": "https://example.org/keyword-coder",
  "source": {
    "repository": "https://github.com/example/keyword-coder",
    "license": "MIT",
    "default_branch": "main"
  },
  "maintainers": [{
    "name": "Example Maintainer",
    "contact": "https://github.com/example"
  }],
  "codexia_api": ">=2.0, <3.0",
  "contribution_types": ["analysis"],
  "capabilities": [
    { "type": "read", "entities": "segments", "reason": "Find matching passages." },
    { "type": "propose", "kind": "codings", "reason": "Return suggested coding for review." }
  ],
  "signing": {
    "algorithm": "Ed25519",
    "public_key_file": "keys/ed25519.pub",
    "fingerprint_sha256": "REPLACE_WITH_LOWERCASE_HEX_FINGERPRINT"
  },
  "auto_update": true,
  "releases": [{
    "version": "1.0.0",
    "source_tag": "v1.0.0",
    "source_commit": "REPLACE_WITH_FULL_COMMIT_SHA",
    "published_at": "2026-01-01T00:00:00Z",
    "package": {
      "filename": "org.example.keyword-coder-1.0.0.zip",
      "url": "https://github.com/example/keyword-coder/releases/download/v1.0.0/org.example.keyword-coder-1.0.0.zip",
      "sha256": "REPLACE_WITH_64_HEX_DIGEST"
    },
    "signature": {
      "url": "https://github.com/example/keyword-coder/releases/download/v1.0.0/release-statement.json.sig",
      "statement_url": "https://github.com/example/keyword-coder/releases/download/v1.0.0/release-statement.json"
    },
    "provenance": {
      "url": "REPLACE_WITH_GITHUB_ATTESTATION_URL",
      "subject_sha256": "REPLACE_WITH_SAME_PACKAGE_DIGEST",
      "signer_workflow": "example/keyword-coder/.github/workflows/release.yml"
    },
    "status": "verified"
  }]
}
```

The example values are placeholders, not valid verification evidence. The exact signed bytes and statement schema are specified in [`registry-format.md`](registry-format.md). The release signature must bind all identity and artifact fields above; its provenance subject digest must equal `package.sha256`. The trusted workflow identity is required so the automated verifier can reject attestations from a different workflow.

`auto_update` is optional and defaults to `true` when omitted. When enabled, the registry's scheduled workflow checks GitHub for new published releases and opens draft update PRs automatically. Set `"auto_update": false` to opt out and submit release updates manually using the **Plugin release update** template. To change this setting on an existing listing, open an issue in this repository.

## New plugin PR files

```text
registry/<plugin-id>/plugin.json
registry/<plugin-id>/README.md
registry/<plugin-id>/CHANGELOG.md
registry/<plugin-id>/keys/ed25519.pub
```

The README gives users a plain-language description, supported Codexia versions, installation notes, and known limitations. The changelog links to upstream release history and records what was reviewed for the initial version.

The plugin maintainer must authorize this registry to display the submitted listing metadata and description, link to source/releases, and keep verification records. This does not change the plugin's own license or grant reuse rights to another registry. A separate registry needs permission from the plugin maintainer and must have rights to its own catalog materials. The repository-level boundaries are in [`LICENSE`](../LICENSE).

## Release update PR files

```text
registry/<plugin-id>/plugin.json   # append one release; retain prior records
registry/<plugin-id>/CHANGELOG.md  # add the upstream notes link and review summary
```

Never rewrite a previously verified release record to point at new bytes. Mark a release revoked with a reason only through a dedicated corrective PR; preserve the old digest, signature, and provenance evidence.
