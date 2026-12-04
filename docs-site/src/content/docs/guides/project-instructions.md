---
title: "Project instructions"
description: "Keep a KUNJI.md or AGENTS.md in your repo so kunji chat and kunji ask already know your language, style rules and what the project is."
sidebar:
  order: 6
---

When you use kunji inside a repo you no longer have to repeat the same context. Put it in a file called `KUNJI.md` (or `AGENTS.md`) and kunji adds it to the system prompt.

```bash
echo "Answer in British English. This is a Python 3.12 project that uses pytest." > KUNJI.md
kunji chat
```

## What gets loaded

- kunji looks in the current folder, then in each parent folder, and stops at the git root (the folder that contains `.git`). The nearest file wins.
- In one folder `KUNJI.md` is used before `AGENTS.md`.
- Outside a git repo only the current folder is checked.
- kunji never reads a file outside the git root, and ignores a link that points outside it.
- A file longer than 32 KB is cut at 32 KB, with a warning.

The text goes in front of your own system prompt (`-s`, `--system-file` or `chat.system_prompt`). A chat you continue with `--resume` or `--continue` keeps the system prompt it was saved with.

The file's contents are sent to the provider with every request, like any other system prompt. Don't put secrets in it.

## See it

`kunji chat` shows it under the header:

```
using KUNJI.md (1.2k tokens)
```

`/context` in a chat prints which file was loaded and its size. `kunji ask` prints the same line when it writes to a terminal.

## Turn it off

```bash
kunji chat --no-project          # this chat only
kunji ask --no-project "..."     # this question only
kunji config set chat.project_file false
```

Note that `/system ...` and `/system off` in a chat replace the whole system prompt, including the project instructions.
