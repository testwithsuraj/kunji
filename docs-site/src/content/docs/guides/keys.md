---
title: "API keys"
description: "Add, check, list and remove the API keys kunji uses for each AI provider. Keys are stored in your OS keychain and always shown masked."
sidebar:
  label: "Keys"
  order: 20
---

A key is the secret that lets kunji talk to an AI provider on your behalf. You add it once, kunji checks that it works, and then keeps it in your operating system's keychain.

```bash
kunji keys add groq
```

## Add a key

```bash
kunji keys add            # pick a provider from a list
kunji keys add openai     # or name it
```

Paste the key when asked (nothing is shown as you type). kunji makes one small request to the provider to check the key. A key the provider rejects (HTTP 401 or 403) is never saved. If the check cannot finish for another reason, such as a network error, kunji warns and saves the key unverified. Use `--no-verify` to skip that check, for example when you are offline.

Providers that run on your own computer, such as Ollama, need no key. See
[Providers](/docs/providers/) for where to create a key for each company.

## See and check your keys

```bash
kunji keys list           # providers that have a key, masked: sk-ant••••••••3f9a
kunji keys list --all     # include providers without one
kunji keys test           # check every key against its provider
kunji keys test groq      # check just one
```

## Remove a key

```bash
kunji keys remove groq          # asks before deleting
kunji keys remove groq --yes    # no question, for scripts
```

This also removes the provider's settings, and clears the default model if it came from that provider. With `--yes` this happens without a question, so note your settings first if you may want them back.

## Use keys in scripts and CI

Pipe the key in instead of typing it:

```bash
echo "$GROQ_API_KEY" | kunji keys add groq --key-stdin
```

Or skip the keychain and set an [environment variable](/docs/reference/environment-variables/), which takes priority over a stored key. This suits servers without a desktop keychain.

## Where keys are kept

Windows Credential Manager, macOS Keychain, or the Linux Secret Service (GNOME Keyring or KWallet). Keys are never written to `config.toml` or any other kunji file, and they are sent only to their own provider. More in [Privacy and security](/docs/concepts/privacy-and-security/).
