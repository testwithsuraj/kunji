---
title: "Attach files"
description: "Send code, logs, text files and screenshots to an AI model from the terminal with kunji's /file command and the -f option."
sidebar:
  order: 5
---

Attach text files so the model can read them: code, logs, notes, configs. Models with vision can also look at images (PNG, JPEG, WebP and GIF).

```bash
kunji ask -f app.py "What does this do?"
```

## In a chat

```
› /file src/app.py
✓ Attached src/app.py  3.2 KB, sent with your next message
› what does the login function do?
```

- Press **Tab** after `/file ` to complete paths.
- Attach several: `/file app.py utils.py` or repeat `/file`.
- `/file` on its own lists what's attached; `/file clear` removes them.
- Files are sent with your next message only, then cleared.

## From the command line

```bash
kunji ask -f app.py "What does this do?"
kunji ask -f app.py -f test_app.py "Why does this test fail?"
kunji @review -f app.py
```

## Images

```
› /file error-screenshot.png
✓ Attached error-screenshot.png  PNG image, 84.2 KB, sent with your next message
› what's wrong here?
```

```bash
kunji ask -f error-screenshot.png "what's wrong here?"
```

- The type comes from the file's contents, so a renamed file still works and a text file named
  `.png` is read as text. BMP, TIFF, SVG, HEIC and PDF are refused with a message.
- The toolbar shows `📎 1 file (1 image)` while an image is waiting to be sent.
- Pick a model that can see images (for example `kunji ask -m openai:gpt-4o` or a Claude or
  Gemini model). If kunji knows the model is text-only it stops before sending, and if the
  provider refuses the image you get a short explanation instead of a raw error.
- Images are not resized. One over the limit is refused with its size; shrink it and try again.
- Providers charge for image tokens and report them, so the cost line after each answer
  includes the image.
- Saved chats keep only the image's name, type, size and checksum, not the picture. If you
  resume the chat, old images are not sent again; attach one again if the model needs it.

## Limits

| Limit | Value |
| --- | --- |
| Text per file | 200 KB |
| All text files in one message | 500 KB |
| Per image | 5 MB |
| Images in one message | 10, up to 15 MB together |
| File types | Text (code, logs, Markdown, JSON, CSV…) and PNG, JPEG, WebP or GIF images. Other binary files, such as PDFs, are refused. |

Large files cost more tokens. For long logs, consider sending just the relevant part:

```bash
tail -n 200 server.log | kunji ask "What went wrong?"
```

## Privacy

Files and images are read on your computer and sent only to the AI provider you're chatting with.
