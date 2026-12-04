# Security policy

Kunji handles API keys, so security reports get top priority.

## Reporting a vulnerability

**Please do not open a public issue.** Use GitHub's private reporting instead:
**Security → Report a vulnerability** on
[github.com/testwithsuraj/kunji](https://github.com/testwithsuraj/kunji/security/advisories/new).

Include what you found, how to reproduce it, and the impact you expect. You'll get an
acknowledgement within 3 days and a status update within 7 days. Please give us a reasonable
time to release a fix before disclosing publicly; we're happy to credit you.

## Verifying a release

Every file on a [GitHub release](https://github.com/testwithsuraj/kunji/releases) (the
single-file binaries, the sdist and wheel, the installers and `SHA256SUMS.txt`) has a signed
build provenance attestation made by the release workflow. `SHA256SUMS.txt` alone only catches
a corrupted download, because it comes from the same place as the file. An attestation proves the
file was built by the `release.yml` workflow of this repository.

With the [GitHub CLI](https://cli.github.com/):

```bash
gh attestation verify kunji-linux-x64 --repo testwithsuraj/kunji \
  --signer-workflow testwithsuraj/kunji/.github/workflows/release.yml
```

`SHA256SUMS.txt` is also signed with [cosign](https://github.com/sigstore/cosign) (keyless).
Download `SHA256SUMS.txt` and `SHA256SUMS.txt.sigstore.json`, then run:

```bash
cosign verify-blob SHA256SUMS.txt --bundle SHA256SUMS.txt.sigstore.json \
  --certificate-identity-regexp '^https://github.com/testwithsuraj/kunji/\.github/workflows/release\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
shasum -a 256 -c SHA256SUMS.txt --ignore-missing
```

Releases on PyPI are published with Trusted Publishing and
[PEP 740](https://peps.python.org/pep-0740/) attestations; the attestation is shown on each
file's page on pypi.org. The `install.sh` and `install.ps1` installers install from PyPI and do
not check attestations themselves, so they never need `gh` or `cosign`.

## Supported versions

Only the latest minor release receives security fixes.

## Scope

In scope:

- API keys leaking (to disk, logs, terminal output, crash reports, or any server other than
  the key's own provider).
- Bypassing the OS keychain or writing secrets in plain text.
- Accepting forged or tampered responses from the kunji cloud check-in.
- Remote code execution or path traversal through config, cache, model names or responses.
- Supply-chain issues in our build and release workflows.

Out of scope: vulnerabilities in AI providers themselves, and issues that require an attacker
who already controls your user account.

## Encrypted chats

`chat.encrypt` (off by default) saves chats as AES-256-GCM files under a random key in the OS
keychain (or `KUNJI_CHAT_KEY`). It protects chats against someone reading or copying the data
folder. It does not protect against malware running as you or a session where your keychain is
unlocked. The chat id, last-used time and size stay visible, input history and exports are
plain text, and old plain copies can remain in free disk space or backups. Lose the key and the
chats are gone; kunji never deletes a chat it can't open. Details: [docs/PRIVACY.md](docs/PRIVACY.md).

## How kunji protects your keys

- Stored with [`keyring`](https://pypi.org/project/keyring/) in the OS credential store;
  environment variables are supported for CI.
- Never written to `config.toml`; error messages are scrubbed with `keystore.redact()`.
- Tracebacks never print local variables (Typer pretty exceptions are disabled).
- Keys are only sent over HTTPS to their own provider (plain HTTP is allowed only for local
  servers you add yourself, with a warning).
- Signed cloud responses (Ed25519) are verified before use; the private key never ships.
