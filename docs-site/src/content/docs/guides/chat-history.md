---
title: "Chat history"
description: "kunji saves your AI chats on your computer. Continue, search, export and delete past conversations."
sidebar:
  order: 4
---

Every chat is saved automatically on your computer, after each answer. Nothing is uploaded.

```bash
kunji history              # list your saved chats
kunji chat -c              # continue the most recent one
```

## Continue a chat

```bash
kunji chat -c                  # continue your most recent chat
kunji chat --resume 3fa2c1     # continue a specific one
```

From the menu: **Continue last chat**, or **Open a saved chat** to pick one. When a chat
reopens, kunji shows its title and the last answer so you know where you were, and uses the
same model as before (pass `-m` to switch).

When you leave a chat, kunji prints its id:

```
Saved as chat 3fa2c1. Continue later: kunji chat --resume 3fa2c1
```

You only need the first few characters of an id.

## List and search

```bash
kunji history                  # newest first
kunji history search docker    # find chats by words in titles or messages
kunji history reindex          # rebuild the search index (normally automatic)
```

Inside a chat: `/history` shows recent chats and `/history docker` searches.

Search shows the best matches first and highlights the words it found. It uses a small search
index kept in kunji's cache folder, built the first time you search and updated as chats are
saved or deleted. The chat files stay the source of truth, so the index can be deleted at any
time. If your Python's SQLite can't do full-text search, or the search is shorter than 3
characters, kunji reads every chat instead and shows the newest matches first.

## Show, export and delete

```bash
kunji history show 3fa2c1
kunji history export 3fa2c1            # writes kunji-chat-3fa2c1.md
kunji history export 3fa2c1 -o notes.md
kunji history export 3fa2c1 --format json   # writes kunji-chat-3fa2c1.json
kunji history delete 3fa2c1
kunji history delete --all             # asks before deleting everything
```

## Undo and branch

Inside a chat, `/undo` removes your last question and its answer and updates the saved chat. Run
it again to go back further. Tokens and cost already spent are not refunded: `/cost` and your usage
history stay as they were.

`/branch` saves the conversation so far as a new chat and continues in it, so you can try a
different direction and keep the original. `kunji history show <id>` on the new chat says which
chat it branched from and after which message. Private chats (`--no-history`) and chats with
`chat.history` off cannot branch, because nothing is saved to keep the original.

## Turn history off

```bash
kunji config set chat.history false
```

Or **Settings → Save chat history** in the menu. Existing chats are kept until you delete
them.

## Where chats are stored

One JSON file per chat in the `chats` folder of kunji's data folder; run `kunji config path`
to see where. A chat made with `/branch` also stores `parent_id` (the chat it was copied from)
and `branch_at` (how many messages it started with); older files without them load as before.
See [Files and folders](/docs/reference/files/).
