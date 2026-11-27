---
name: pollinations-comic
description: Turn a one-line premise into a finished comic page — a locked art style, a recurring cast, and lettering that image models cannot get wrong. Use when the user wants a comic, zine, manga page, picture story, storyboard, or any visual narrative from text. Triggers on "make a comic about X", "turn this into a comic", "draw a short story", "make a zine", "illustrate this scene". Generates art with Pollinations image models, writes the script with a Pollinations text model, and letters the page in HTML.
---

# pollinations-comic

One premise in, one shareable comic page out: `comic.html` plus the panel art.

![A six-panel comic titled Cartography of Clouds, drawn with flux.2-klein-4b and lettered in HTML](examples/clouds/preview.png)

The hard part of making a comic with an image model is not the pictures. It is
**consistency** (the same character in every panel) and **lettering** (models
cannot spell). This skill solves both:

- A **style bible** is written once and repeated verbatim in every panel prompt.
- A **cast sheet** gives each character one canonical description with age, build,
  hair, face and garment colours. The text model also records, per panel, who is
  actually in frame, and only those descriptions are sent.
- **Names are never sent to the image model.** Naming a person in an image prompt
  is what makes the model paint the name onto the picture — the first draft of the
  example script named a character in `art` and the art came back with that name
  lettered across the sky. Characters are described by role; the name exists only
  for dialogue attribution in the HTML.
- The page **seed is stored in `script.json`**, so a re-run from the script
  reproduces the same panels instead of quietly drawing different ones.
- Dialogue and captions are **rendered in HTML**, not asked of the image model.
  Every panel carries the negative `no text, no lettering, no speech bubbles, no
  captions, no signature, no artist name, no watermark`. Draft models sign their
  work, and a stray signature is as wrong as a misspelled balloon.

## When to use it

Use it when the user wants something to *look at* and *share*, not a single
image: a comic, a zine spread, a picture story, a storyboard for a scene, a
wordless sequence with captions.

Do not use it for one illustration — call `/image/{prompt}` directly.

## Quickstart

```bash
python3 scripts/comic.py "a cartographer who maps clouds" --panels 6
```

The first run prints a `https://enter.pollinations.ai/device?user_code=…` link.
The user opens it once and approves; the key that comes back is cached in
`~/.config/pollinations/agent-key` and requests spend from their own balance.
There is no key to create, paste, or check into anything.

That writes:

```
out/a-cartographer-who-maps-clouds/
  script.json      # title, logline, style bible, cast, seed, panels
  panels/1.jpg …   # square art, no text
  comic.html       # lettered page, print-ready
```

Then open `comic.html`.

## Commands

```bash
# See the prompts and the cost before spending anything
python3 scripts/comic.py "a lighthouse keeper's last night" --dry-run

# Keep the art, rewrite only the words
python3 scripts/comic.py --from out/lighthouse/script.json --skip-script

# Redraw one panel, keep the rest
python3 scripts/comic.py --from out/lighthouse/script.json --skip-script --only 3 --force

# A richer art model, portrait panels, narration
python3 scripts/comic.py "the last video shop" \
  --model black-forest-labs/flux.2-pro --width 832 --height 1216 --narrate
```

| Flag | Default | Meaning |
|---|---|---|
| `--panels` | `6` | Panel count the script model writes |
| `--style` | — | Force an art direction instead of letting the model pick |
| `--model` | `black-forest-labs/flux.2-klein-4b` | Image model |
| `--text-model` | `openai/gpt-5.4-nano` | Script model |
| `--width/--height` | `1024/1024` | Panel size |
| `--narrate` | off | Also read each caption with `/audio` |
| `--dry-run` | off | Print prompts, call nothing |
| `--login` | off | Sign in again and cache a fresh key |
| `--force` | off | Redraw panels that already exist |
| `--only N` | — | Limit art generation to one panel |
| `--seed` | `0` | Base seed; each panel uses `seed + n` |

## How the page is built

1. **Script** — one `/v1/chat/completions` call returns strict JSON: title,
   logline, a one-sentence style bible, a cast sheet, and per-panel beats with
   `art`, `cast`, `camera`, `caption` and `dialogue`. A malformed answer is retried
   once with the parse error attached.
2. **Art** — for each panel:
   `style bible + cast looks for this panel + art + camera + negative`.
   The seed is `seed + panel number`, and `seed` lives in `script.json`, so the
   page is reproducible. Panels are cached: an existing file is not regenerated
   unless `--force`.
3. **Lettering** — `comic.html` is a CSS grid. Captions sit in a cream box at the
   top-left of the panel, dialogue balloons at the bottom, alternating sides so
   they do not stack, and the optional narration is a small note button at the
   top-right. Print styles hide the buttons and fit A4.

## Why letter in HTML

Image models render text as decoration: plausible shapes, wrong letters. Asking
for a speech balloon guarantees a misspelled one. Keeping the art text-free and
lettering in CSS means the words are selectable, translatable, editable, and
always spelled correctly — and re-lettering costs nothing, because the art is
cached and only the HTML is rewritten.

The same failure has a second face. Give the model a character's name and it may
sign the picture with it, or draw it as a label floating in the sky. That is why
names stay out of the prompt entirely and the negative list names signatures.

## Agent workflow

When the user asks for a comic, do this in order and stop at step 2:

1. Turn their request into a one-line premise. Ask only if the premise is
   genuinely ambiguous.
2. Run `--dry-run` and show them the call count and the panel prompts. This is
   the approval step — it costs nothing and prevents surprise spend.
3. On approval, run the real command. Panels stream to `out/`.
4. Open `comic.html` and tell them what is in it, not what the script does.

Never invent a style when the user named one, and never re-letter by regenerating
art — the art is cached, so `--skip-script` re-lettering is free.

## Auth

Sign-in is the first thing the script does, not a prerequisite you send the user
away to satisfy. It calls `POST /api/device/code`, prints
`verification_uri_complete`, and polls `/api/device/token` until the user approves
in their browser — the same consent screen as the `polli` CLI, with the user's own
budget and expiry, spendable from their own balance. The key is written to
`~/.config/pollinations/agent-key` with mode `600` and reused until it expires
(7 days by default). `--login` forces a fresh authorization.

`POLLINATIONS_API_KEY` is still honoured first, for CI and for a user who already
has a key. It is only ever sent as an `Authorization` header — never in a prompt,
a URL, a log line, or the output HTML.

## Cost

Every panel is one image generation. A 6-panel page is 6 images plus one text
call. `--dry-run` prints the exact request count first. Panel art is cached, so
re-lettering a finished comic is free; redrawing one panel is one image call.

## Files

```
SKILL.md                 this file
scripts/comic.py         the whole pipeline, Python 3 standard library only
examples/clouds/         a finished 6-panel comic, generated end to end
  script.json            the script the text model wrote, seed included
  panels/1.jpg … 6.jpg   the six image generations
  panels/1.mp3 … 6.mp3   narration from /audio
  comic.html             the lettered page
  preview.png            a screenshot of comic.html
```
