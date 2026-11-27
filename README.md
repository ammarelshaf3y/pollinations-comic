# pollinations-comic

[![Made with pollinations.ai](https://raw.githubusercontent.com/pollinations/pollinations/main/packages/ui/src/brand/badge-made-with.svg)](https://pollinations.ai/?ref=badge)

An agent skill that turns one line of premise into a finished, lettered comic page.

![A six-panel comic titled Cartography of Clouds, drawn with flux.2-klein-4b and lettered in HTML](examples/clouds/preview.png)

```bash
python3 scripts/comic.py "a cartographer who maps clouds" --panels 6
```

```
out/a-cartographer-who-maps-clouds/
  script.json      title, logline, style bible, cast, seed, panels
  panels/1.jpg …   square art, no text
  comic.html       lettered page, print-ready
```

Open `comic.html`. That is the whole workflow.

## The two problems it actually solves

Any image model can draw a panel. Two things stop it from making a comic:

**1. The character changes between panels.** The fix is not a stronger model. A
text model writes a one-sentence **style bible** and a **cast sheet** where each
character gets one canonical description: age, build, hair, face, and the exact
colour of every garment. The style bible is repeated verbatim in every panel
prompt, and a character's description is injected only into the panels they
appear in. The page seed is written into `script.json`, so re-running from the
script redraws the same page instead of a different one.

**2. Image models cannot spell.** Ask for a speech balloon and you get plausible
letter-shaped decoration. So every panel is requested with `no text, no
lettering, no speech bubbles, no captions, no signature, no artist name, no
watermark`, and all captions and dialogue are rendered in HTML/CSS on top of the
art. The words stay selectable, translatable and correctly spelled, and
re-lettering a finished comic costs nothing because the art is cached.

There is a third, quieter problem: **names**. Naming a character in an image
prompt makes the model paint the name onto the picture — the first draft of the
example did exactly that, and the art came back with the character's name
lettered across the sky. Names are therefore never sent. Characters are described
by role; the name is only used for dialogue attribution in the HTML.

## Install

Nothing to install but Python 3 — standard library only.

```bash
python3 scripts/comic.py "a cartographer who maps clouds" --panels 6
```

The first run prints a `https://enter.pollinations.ai/device?user_code=…` link.
Open it, approve once, and the key is cached in
`~/.config/pollinations/agent-key` for seven days. That is the same consent screen
the `polli` CLI uses: the user's own budget and expiry, spent from their own
balance. No key to create, paste, or commit.

For CI, or if you already have a key, `POLLINATIONS_API_KEY` is used first.

## Commands

```bash
# See every prompt and the exact call count before spending anything
python3 scripts/comic.py "a lighthouse keeper's last night" --dry-run

# Keep the art, rewrite only the words
python3 scripts/comic.py --from out/lighthouse/script.json --skip-script

# Redraw one panel, keep the rest
python3 scripts/comic.py --from out/lighthouse/script.json --skip-script --only 3 --force

# A richer art model, portrait panels, narration audio per panel
python3 scripts/comic.py "the last video shop" \
  --model black-forest-labs/flux.2-pro --width 832 --height 1216 --narrate
```

| Flag | Default | Meaning |
|---|---|---|
| `--panels` | `6` | Panel count the script model writes |
| `--style` | — | Force an art direction instead of letting the model pick |
| `--model` | `black-forest-labs/flux.2-klein-4b` | Image model |
| `--text-model` | `openai/gpt-5.4-nano` | Script model |
| `--width` / `--height` | `1024` / `1024` | Panel size |
| `--narrate` | off | Read each caption with `/audio` |
| `--dry-run` | off | Print prompts, call nothing |
| `--login` | off | Sign in again and cache a fresh key |
| `--force` | off | Redraw panels that already exist |
| `--only N` | — | Limit art generation to one panel |
| `--seed` | `0` | `0` derives one from the premise |

## How it works

1. **Script** — one `/v1/chat/completions` call returns strict JSON: title,
   logline, a one-sentence style bible, a cast sheet, and per-panel beats with
   `art`, `cast`, `camera`, `caption` and `dialogue`. A malformed answer is
   retried once with the parse error attached.
2. **Art** — for each panel:
   `style bible + cast looks for this panel + art + camera + negative`.
   The seed is `seed + panel number`, and `seed` lives in `script.json`.
   Panels are cached; an existing file is not regenerated unless `--force`.
3. **Lettering** — `comic.html` is a CSS grid. Captions sit in a cream box at the
   top-left of a panel, dialogue balloons at the bottom, alternating sides so they
   do not stack, and narration is a small note button at the top-right. Print
   styles hide the buttons and fit A4.

## Cost

One text call plus one image call per panel. The six-panel example in
`examples/clouds/` is 7 requests, plus 6 more if `--narrate` is used.
`--dry-run` prints that number first. Re-lettering is free; redrawing one panel
is one image call.

## Auth

Sign-in happens inside the script. It requests a device code from
`enter.pollinations.ai`, prints one link, and polls until the user approves it in
their browser — the same consent screen as the `polli` CLI, with the user's own
budget and expiry, spent from their own balance. The key is cached in
`~/.config/pollinations/agent-key` (mode `600`) and reused until it expires;
`--login` forces a fresh authorization.

`POLLINATIONS_API_KEY` is honoured first for CI. Either way the key is only ever
sent as an `Authorization` header — never in a prompt, a URL, a log line, or the
output HTML.

## Files

```
SKILL.md                 the skill contract (frontmatter + instructions)
scripts/comic.py         the whole pipeline
examples/clouds/         a finished 6-panel comic, generated end to end
  script.json            the script the text model wrote
  panels/1.jpg … 6.jpg   the six image generations
  panels/1.mp3 … 6.mp3   narration from /audio
  comic.html             the lettered page
  preview.png            a screenshot of comic.html
```
