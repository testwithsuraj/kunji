# Security policy

Kunji handles API keys, so security reports get top priority.

## Reporting a vulnerability

**Please do not open a public issue.** Use GitHub's private reporting instead:
**Security → Report a vulnerability** on
[github.com/testwithsuraj/kunji](https://github.com/testwithsuraj/kunji/security/advisories/new).

Include what you found, how to reproduce it, and the impact you expect. You'll get an
acknowledgement within 3 days and a status update within 7 days. Please give us a reasonable
time to release a fix before disclosing publicly; we're happy to credit you.

## Supported versions

Only the latest minor release receives security fixes.

## Dependency updates and rebuilds

The release binaries bundle their dependencies, so a fixed dependency only reaches binary users
in a new release. CI runs `pip-audit` on every change and fails on known vulnerabilities that
have a fixed version, and Dependabot proposes dependency updates weekly. When a vulnerability
in a bundled dependency has a fix, we publish a patch release with rebuilt binaries within 7
days (within 3 days if it is critical or reachable from kunji's code). Each release includes
a CycloneDX SBOM (`kunji-<version>.cdx.json`) listing kunji's runtime dependencies as resolved
on Linux x64; binaries for other platforms resolve their own dependencies, so versions or
platform-specific packages can differ. Installs from PyPI pick up fixes with
`pip install --upgrade --upgrade-strategy eager kunji`, because a plain `--upgrade` keeps an
installed dependency that still satisfies kunji's requirements. The fixed version must be
allowed by those requirements.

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
