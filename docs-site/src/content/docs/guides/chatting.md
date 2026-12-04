---
title: "Chatting"
description: "How to chat with AI models in kunji, write multi-line messages, stop answers, use slash commands and set a system prompt."
sidebar:
  order: 1
---

Start a chat from the menu (**Start a new chat**) or with:

```bash
kunji chat
```

Type your message and press **Enter**. The answer streams in as it's written, then a grey line
shows the model, tokens, cost and time:

```
› what is the difference between a process and a thread?
  A process is a running program with its own memory. A thread is a path of
  execution inside a process; threads of the same process share memory…
  claude-sonnet · 21 in · 148 out · $0.0023 · 2.1s
```

## Writing messages

| Key | Action |
| --- | --- |
| Enter | Send |
| Alt+Enter or Ctrl+J | New line (for longer messages or pasted code) |
| ↑ / ↓ | Bring back a message you typed earlier |
| Ctrl+R | Search earlier messages: type part of one, press Enter to put it back in the input (Enter again to send, Esc or Ctrl+C to cancel) |
| Tab | Complete commands, model names, prompt names and file paths |
| Ctrl+C | Stop the answer that's being written (what's written so far is kept) |
| Ctrl+D | Leave the chat |

## Slash commands

Type `/` to see them all. The most useful ones:

| Command | What it does |
| --- | --- |
| `/model provider:model` | Switch model, keep the conversation ([more](/docs/guides/models/)) |
| `/file app.py` | Attach a file to your next message ([more](/docs/guides/attach-files/)) |
| `@explain …` | Use a saved prompt ([more](/docs/guides/saved-prompts/)) |
| `/cost` | What this chat and today have cost |
| `/tokens` | Roughly how many tokens the next message sends, and what that input costs |
| `/retry` | Get a new answer to your last message |
| `/retry openai:gpt-4o` | Get a second opinion from another model for this one answer (Tab completes) |
| `/edit` | Edit your last message in `$VISUAL` or `$EDITOR` and resend it |
| `/undo` | Remove your last question and its answer (repeat to go further back). Cost already spent is not refunded |
| `/branch` | Save this chat and continue in a new copy, keeping the original. Needs saved chats (not `--no-history`) |
| `/new` | Start a fresh conversation |
| `/save notes.md` | Export the chat as Markdown |

Full list: [Chat commands](/docs/reference/chat-commands/).

## System prompts

A system prompt sets how the model should behave for the whole chat.

```bash
kunji chat -s "You are a senior Python developer. Be concise."
```

For a long prompt, keep it in a text file and read it with `--system-file`. It works with
`kunji ask` too, and can't be combined with `-s`.

```bash
kunji chat --system-file reviewer.md
kunji ask --system-file persona.txt "hello"
```

Inside a chat: `/system Answer in Hindi.` and `/system off` to clear it. `/system @reviewer` (or
`kunji chat -s @reviewer`, `kunji ask -s @reviewer`) uses a saved prompt as the system prompt; Tab
completes the names, and `/system` on its own shows which `@name` is active. Prompts that contain
`{input}` or `{git_diff}` are refused. To use one for every
new chat, set it in **Settings → Default system prompt** or:

```bash
kunji config set chat.system_prompt "Be concise."
```

## Starting a chat with a specific model

```bash
kunji chat -m openai:gpt-4o-mini
```

Models are written as `provider:model`. See [Switch and pick models](/docs/guides/models/).

## Continuing later

Chats are saved automatically. Continue the last one with `kunji chat -c`, or pick any saved
chat; see [Chat history](/docs/guides/chat-history/).

## One-off questions

For a single question without opening a chat, use `kunji ask`:

```bash
kunji ask "How do I undo the last git commit?"
```

See [Pipes and scripts](/docs/guides/pipes-and-scripts/).
