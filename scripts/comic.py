#!/usr/bin/env python3
"""Turn a premise into a lettered comic page with Pollinations.

Python 3 standard library only. No install step.

    python3 scripts/comic.py "a cartographer who maps clouds" --panels 6

The pipeline is three steps: a text model writes a strict-JSON script, an image
model draws each panel from a locked style bible, and this file letters the page
in HTML so the words are always spelled correctly.

The first run signs in through the Pollinations device authorization: the user
opens one link in their browser and approves, and the resulting key is cached in
~/.config/pollinations/agent-key. Nothing is created or pasted. Requests spend
from that user's own Pollinations balance.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://gen.pollinations.ai"
DEFAULT_IMAGE_MODEL = "black-forest-labs/flux.2-klein-4b"
DEFAULT_TEXT_MODEL = "openai/gpt-5.4-nano"
DEFAULT_VOICE = "nova"
KEY_FILE = Path.home() / ".config" / "pollinations" / "agent-key"
USER_AGENT = "pollinations-comic/1.0"
NEGATIVE = (
    "no text, no lettering, no speech bubbles, no captions, no signature, "
    "no artist name, no watermark"
)

SCRIPT_PROMPT = """You are writing a {n}-panel comic. Reply with JSON only: no prose, no code fence, no comments.

Schema:
{{
  "title": string,
  "logline": string,
  "style": string,
  "cast": [{{"name": string, "look": string}}],
  "panels": [
    {{
      "n": integer,
      "art": string,
      "cast": [string],
      "camera": "wide" | "medium" | "close",
      "caption": string,
      "dialogue": [{{"who": string, "text": string}}]
    }}
  ]
}}

Rules:
- Exactly {n} panels. The story must be complete: setup, turn, ending.
- "style": one sentence naming medium, palette and line quality. No artist names, no studio names.
- "cast": one dense sentence per character with age, build, hair colour and length, face, and the exact colours of each garment. This string is reused verbatim in every panel the character appears in, so it must identify them on its own. No mood words, no personality, no proper name inside "look".
- "art": what the drawing shows - setting and action. Refer to people by ROLE ("the cartographer", "the child"), never by name: the image model draws any name you write as a label on the picture. Never mention text, signs, lettering, speech bubbles, signatures or watermarks.
- "cast" per panel: the names from the cast sheet that are actually visible in that panel, and nobody else.
- "caption": one narration line, present tense, 90 characters or fewer.
- "dialogue": 0 to 2 lines, each 70 characters or fewer, spoken by someone in "cast".
- Captions narrate, dialogue speaks. Do not repeat one in the other.

Premise: {premise}"""


# ---------------------------------------------------------------- transport


class ApiError(RuntimeError):
    pass


def load_key(login: bool = True) -> str:
    """The user's own Pollinations key.

    Order: an explicit POLLINATIONS_API_KEY, then a key cached by an earlier
    sign-in, then the device authorization the user approves in their browser.
    Nobody has to create or paste a key.
    """
    key = os.environ.get("POLLINATIONS_API_KEY", "").strip()
    if key:
        return key
    if KEY_FILE.exists():
        cached = KEY_FILE.read_text(encoding="utf-8").strip()
        if cached:
            return cached
    if not login:
        raise SystemExit(
            "Not signed in. Run without --dry-run to sign in, or set "
            "POLLINATIONS_API_KEY."
        )
    return sign_in()


def post_json(url: str, payload: dict, timeout: int = 30) -> dict:
    """A small JSON POST for the sign-in endpoints."""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")
        try:
            return json.loads(body)
        except ValueError:
            return {"error": f"HTTP {error.code}: {body[:200]}"}


def store_key(key: str) -> None:
    KEY_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(key)


def whoami(key: str) -> str:
    """The username behind the new key, for one line of confirmation."""
    request = urllib.request.Request(
        "https://enter.pollinations.ai/api/device/userinfo",
        headers={"User-Agent": USER_AGENT, "Authorization": f"Bearer {key}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read())
        return str(body.get("preferred_username") or "")
    except Exception:
        return ""


def sign_in() -> str:
    """Pollinations device authorization: approve once in a browser, no key."""
    print("Signing in to Pollinations. Nothing to copy: approve once in a browser.")
    code = post_json("https://enter.pollinations.ai/api/device/code", {})
    if not code.get("device_code"):
        raise ApiError(f"Could not start sign-in: {code.get('error', code)}")
    link = code.get("verification_uri_complete") or code.get("verification_uri")
    print(f"  open: {link}")
    if code.get("user_code"):
        print(f"  code: {code['user_code']}")
    print("  waiting for approval...", flush=True)

    interval = float(code.get("interval") or 5)
    deadline = time.monotonic() + float(code.get("expires_in") or 900)
    while time.monotonic() < deadline:
        time.sleep(interval)
        token = post_json(
            "https://enter.pollinations.ai/api/device/token",
            {"device_code": code["device_code"]},
        )
        error = token.get("error")
        if error in ("authorization_pending", "slow_down"):
            if error == "slow_down":
                interval += 5
            continue
        if error:
            raise ApiError(f"Sign-in failed: {error}")
        key = token.get("access_token")
        if key:
            store_key(key)
            name = whoami(key)
            print(
                "  signed in"
                + (f" as {name}" if name else "")
                + f"; key cached in {KEY_FILE}"
            )
            return key
    raise ApiError("Sign-in timed out; run the command again to retry.")



def request(url: str, key: str, payload: dict | None = None, timeout: int = 300) -> bytes:
    """One HTTP call with backoff on 429 and 5xx."""
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"User-Agent": USER_AGENT}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if data is not None:
        headers["Content-Type"] = "application/json"

    delay = 3.0
    for attempt in range(5):
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "replace")
            if error.code == 401:
                raise ApiError(
                    "401 Unauthorized. The key expired or may not use this model. "
                    "Run the command with --login to sign in again."
                ) from error
            if error.code in (429, 500, 502, 503, 504) and attempt < 4:
                wait = error.headers.get("Retry-After")
                time.sleep(float(wait) if wait and wait.isdigit() else delay)
                delay *= 2
                continue
            raise ApiError(f"{error.code} {url}\n{body[:400]}") from error
        except urllib.error.URLError as error:
            if attempt < 4:
                time.sleep(delay)
                delay *= 2
                continue
            raise ApiError(f"Network error for {url}: {error.reason}") from error
    raise ApiError(f"Gave up on {url}")


# ------------------------------------------------------------------- script


def parse_json(text: str) -> dict:
    """Models occasionally wrap JSON in prose or a fence. Take the outer object."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in the answer")
    return json.loads(text[start : end + 1])


def check_script(script: dict, panels: int) -> dict:
    if not isinstance(script.get("panels"), list) or not script["panels"]:
        raise ValueError("script has no panels")
    if not script.get("style"):
        raise ValueError("script has no style bible")
    script.setdefault("title", "Untitled")
    script.setdefault("logline", "")
    script.setdefault("cast", [])
    for index, panel in enumerate(script["panels"], start=1):
        panel["n"] = index
        panel.setdefault("art", "")
        panel.setdefault("caption", "")
        panel.setdefault("camera", "medium")
        panel.setdefault("dialogue", [])
        if panel.get("cast") is None:
            panel.pop("cast", None)
        if not panel["art"]:
            raise ValueError(f"panel {index} has no art description")
    if len(script["panels"]) != panels:
        print(
            f"  note: asked for {panels} panels, the model wrote {len(script['panels'])}",
            file=sys.stderr,
        )
    return script


def write_script(premise: str, panels: int, text_model: str, key: str) -> dict:
    prompt = SCRIPT_PROMPT.format(n=panels, premise=premise)
    payload = {
        "model": text_model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.9,
    }
    raw = request(f"{BASE}/v1/chat/completions", key, payload)
    answer = json.loads(raw)["choices"][0]["message"]["content"]
    try:
        return check_script(parse_json(answer), panels)
    except (ValueError, json.JSONDecodeError) as error:
        print(f"  script was not valid JSON ({error}); asking once more", file=sys.stderr)
        payload["messages"] += [
            {"role": "assistant", "content": answer},
            {
                "role": "user",
                "content": f"That was not valid JSON: {error}. Reply with the JSON object only.",
            },
        ]
        raw = request(f"{BASE}/v1/chat/completions", key, payload)
        answer = json.loads(raw)["choices"][0]["message"]["content"]
        return check_script(parse_json(answer), panels)


# ---------------------------------------------------------------------- art


def cast_lines(panel: dict, cast: list[dict]) -> list[str]:
    """Visual descriptions of the characters in frame, and nobody else.

    The character's *name* is deliberately dropped here. Naming a person in an
    image prompt is what makes the model paint the name onto the picture, so the
    name is only used to decide who is in the panel, never sent.
    """
    names = [str(n).strip().lower() for n in (panel.get("cast") or []) if str(n).strip()]
    people = {str(p.get("name", "")).strip().lower(): p for p in cast}
    if names:
        chosen = [people[name] for name in names if name in people]
    else:
        # Scripts written before per-panel cast existed: fall back to mention.
        seen = f"{panel.get('art', '')} {panel.get('caption', '')}".lower()
        chosen = [
            p
            for key, p in people.items()
            if key and key in seen
        ]
    looks = []
    for person in chosen:
        look = str(person.get("look", "")).strip().rstrip(".")
        if look:
            looks.append(look)
    return looks


def panel_prompt(script: dict, panel: dict) -> str:
    parts = [script["style"].rstrip(".")]
    parts += cast_lines(panel, script.get("cast", []))
    parts.append(panel["art"].rstrip("."))
    parts.append(f"{panel.get('camera', 'medium')} shot")
    parts.append(NEGATIVE)
    return ". ".join(parts) + "."


def panel_seed(base: int, number: int) -> int:
    return base + number


def draw_panel(
    script: dict,
    panel: dict,
    key: str,
    model: str,
    width: int,
    height: int,
    seed: int,
    target: Path,
) -> Path:
    prompt = panel_prompt(script, panel)
    query = urllib.parse.urlencode(
        {
            "model": model,
            "width": width,
            "height": height,
            "seed": panel_seed(seed, panel["n"]),
        }
    )
    url = f"{BASE}/image/{urllib.parse.quote(prompt)}?{query}"
    print(f"  panel {panel['n']}: drawing...", flush=True)
    blob = request(url, key, timeout=600)
    suffix = ".png" if blob[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
    target = target.with_suffix(suffix)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(blob)
    print(f"  panel {panel['n']}: {len(blob) // 1024} KiB -> {target.name}", flush=True)
    return target


def narrate_panel(panel: dict, key: str, voice: str, target: Path) -> Path | None:
    line = panel.get("caption") or " ".join(
        item.get("text", "") for item in panel.get("dialogue", [])
    )
    if not line.strip():
        return None
    query = urllib.parse.urlencode({"voice": voice})
    url = f"{BASE}/audio/{urllib.parse.quote(line)}?{query}"
    blob = request(url, key, timeout=600)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(blob)
    print(f"  panel {panel['n']}: narration -> {target.name}", flush=True)
    return target


# ------------------------------------------------------------------- page


def balloon(entry: dict, side: str) -> str:
    who = html.escape(str(entry.get("who", "")))
    text = html.escape(str(entry.get("text", "")))
    name = f'<span class="who">{who}</span>' if who else ""
    return f'<div class="balloon {side}">{name}{text}</div>'


def build_page(script: dict, art: dict[int, Path], audio: dict[int, Path], models: dict) -> str:
    rows = []
    for panel in script["panels"]:
        number = panel["n"]
        image = art.get(number)
        if image is None:
            continue
        caption = html.escape(panel.get("caption", ""))
        balloons = "".join(
            balloon(entry, "left" if index % 2 == 0 else "right")
            for index, entry in enumerate(panel.get("dialogue", []))
        )
        sound = ""
        if number in audio:
            sound = (
                f'<button class="speak" type="button" '
                f'data-src="{audio[number].as_posix()}" '
                f'aria-label="Play the sound for panel {number}">&#9834;</button>'
            )
        rows.append(
            f"""      <figure class="panel">
        <img src="{image.as_posix()}" alt="{html.escape(panel['art'][:140])}" loading="lazy">
        <span class="number">{number}</span>
        <figcaption class="caption">{caption}</figcaption>
        {balloons}
        {sound}
      </figure>"""
        )

    title = html.escape(script.get("title", "Untitled"))
    logline = html.escape(script.get("logline", ""))
    credit = html.escape(
        f"Art {models['image']} - script {models['text']} - made with Pollinations"
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{
    --paper: #f4efe4;
    --ink: #1b1a17;
    --wash: rgba(244, 239, 228, 0.95);
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 40px 24px 64px;
    background: var(--paper);
    color: var(--ink);
    font-family: Georgia, "Iowan Old Style", "Times New Roman", serif;
    line-height: 1.35;
  }}
  header {{ max-width: 1040px; margin: 0 auto 26px; }}
  h1 {{
    margin: 0 0 6px;
    font-size: clamp(30px, 5vw, 52px);
    font-weight: 400;
    letter-spacing: -0.02em;
  }}
  .logline {{ margin: 0; font-size: clamp(15px, 1.7vw, 19px); font-style: italic; opacity: 0.75; }}
  .grid {{
    max-width: 1040px;
    margin: 0 auto;
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 20px;
  }}
  .panel {{
    position: relative;
    margin: 0;
    border: 2px solid var(--ink);
    background: #fff;
    overflow: hidden;
    break-inside: avoid;
  }}
  .panel img {{ display: block; width: 100%; height: auto; }}
  .number {{
    position: absolute;
    top: 8px;
    right: 10px;
    font-size: 12px;
    letter-spacing: 0.12em;
    background: var(--ink);
    color: var(--paper);
    padding: 1px 7px 2px;
  }}
  .caption {{
    position: absolute;
    top: 12px;
    left: 12px;
    max-width: 74%;
    background: var(--wash);
    border: 1.5px solid var(--ink);
    padding: 6px 9px;
    font-size: clamp(12px, 1.25vw, 15px);
    font-style: italic;
  }}
  .balloon {{
    position: absolute;
    bottom: 14px;
    max-width: 68%;
    background: #fff;
    border: 2px solid var(--ink);
    border-radius: 16px;
    padding: 7px 12px;
    font-size: clamp(12px, 1.3vw, 16px);
  }}
  .balloon.left {{ left: 12px; }}
  .balloon.right {{ right: 12px; }}
  .balloon::after {{
    content: "";
    position: absolute;
    bottom: -13px;
    width: 0;
    height: 0;
    border: 7px solid transparent;
    border-top-color: var(--ink);
  }}
  .balloon.left::after {{ left: 22px; }}
  .balloon.right::after {{ right: 22px; }}
  .who {{ display: block; font-size: 11px; letter-spacing: 0.14em; text-transform: uppercase; opacity: 0.65; }}
  .speak {{
    position: absolute;
    top: 44px;
    right: 10px;
    width: 30px;
    height: 30px;
    padding: 0;
    border: 2px solid var(--ink);
    border-radius: 50%;
    background: var(--wash);
    color: var(--ink);
    font-size: 15px;
    line-height: 1;
    cursor: pointer;
  }}
  .speak:hover {{ background: var(--ink); color: var(--paper); }}
  .speak[data-on] {{ background: var(--ink); color: var(--paper); }}
  footer {{
    max-width: 1040px;
    margin: 26px auto 0;
    font-size: 12px;
    letter-spacing: 0.04em;
    opacity: 0.55;
  }}
  @media (max-width: 700px) {{
    .grid {{ grid-template-columns: 1fr; }}
  }}
  @media print {{
    body {{ background: #fff; padding: 0; }}
    .grid {{ gap: 10px; }}
    footer, .speak {{ display: none; }}
  }}
</style>
</head>
<body>
  <header>
    <h1>{title}</h1>
    <p class="logline">{logline}</p>
  </header>
  <main class="grid">
{chr(10).join(rows)}
  </main>
  <footer>{credit}</footer>
  <script>
    document.querySelectorAll(".speak").forEach(function (button) {{
      var audio = null;
      button.addEventListener("click", function () {{
        if (!audio) audio = new Audio(button.dataset.src);
        if (audio.paused) {{
          audio.play();
          button.dataset.on = "1";
          audio.onended = function () {{ delete button.dataset.on; }};
        }} else {{
          audio.pause();
          delete button.dataset.on;
        }}
      }});
    }});
  </script>
</body>
</html>
"""


# ------------------------------------------------------------------- main


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if slug:
        return slug[:60]
    # Non-Latin premises have no ASCII slug; keep them distinct instead of
    # collapsing every one of them onto "comic".
    return "comic-" + hashlib.sha256(text.encode()).hexdigest()[:8]


def main() -> int:
    parser = argparse.ArgumentParser(description="Make a comic with Pollinations.")
    parser.add_argument("premise", nargs="?", help="one-line premise")
    parser.add_argument("--panels", type=int, default=6)
    parser.add_argument("--style", help="force an art direction")
    parser.add_argument("--model", default=DEFAULT_IMAGE_MODEL)
    parser.add_argument("--text-model", default=DEFAULT_TEXT_MODEL)
    parser.add_argument("--width", type=int, default=1024)
    parser.add_argument("--height", type=int, default=1024)
    parser.add_argument("--voice", default=DEFAULT_VOICE)
    parser.add_argument("--out", help="output directory")
    parser.add_argument("--from", dest="source", help="reuse an existing script.json")
    parser.add_argument("--skip-script", action="store_true", help="do not call the text model")
    parser.add_argument("--only", type=int, help="draw only this panel")
    parser.add_argument("--force", action="store_true", help="redraw existing panels")
    parser.add_argument("--seed", type=int, default=0, help="0 derives one from the slug")
    parser.add_argument("--narrate", action="store_true", help="read captions with /audio")
    parser.add_argument("--dry-run", action="store_true", help="print prompts, call nothing")
    parser.add_argument(
        "--login",
        action="store_true",
        help="sign in to Pollinations again and cache a fresh key",
    )
    args = parser.parse_args()

    if args.login:
        sign_in()

    if args.source:
        script_path = Path(args.source)
        script = json.loads(script_path.read_text(encoding="utf-8"))
        script = check_script(script, len(script.get("panels", [])))
        out = script_path.parent
        premise = script.get("logline") or script.get("title", "")
    else:
        if not args.premise:
            parser.error("give a premise, or --from an existing script.json")
        premise = args.premise
        out = Path(args.out) if args.out else Path("out") / slugify(premise)
        script_path = out / "script.json"
        if script_path.exists():
            print(f"Reusing {script_path} (delete it or pass --from to change)")
            script = check_script(
                json.loads(script_path.read_text(encoding="utf-8")), args.panels
            )
        elif args.skip_script:
            parser.error(f"--skip-script needs an existing {script_path}")
        else:
            script = None

    if script is None:
        if args.dry_run:
            print("DRY RUN - would ask", args.text_model, "for this:")
            print(SCRIPT_PROMPT.format(n=args.panels, premise=premise))
            script = {
                "title": "(dry run)",
                "logline": premise,
                "style": args.style or "(model-chosen style)",
                "cast": [],
                "panels": [
                    {
                        "n": n,
                        "art": "(panel art)",
                        "camera": "medium",
                        "caption": "(caption)",
                        "dialogue": [],
                    }
                    for n in range(1, args.panels + 1)
                ],
            }
        else:
            key = load_key()
            print(f"Writing the script with {args.text_model}...")
            script = write_script(premise, args.panels, args.text_model, key)
            if args.style:
                script["style"] = args.style
            out.mkdir(parents=True, exist_ok=True)
            script_path.write_text(
                json.dumps(script, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            print(f"  script -> {script_path}")

    if args.style:
        script["style"] = args.style
    if not script.get("style"):
        script["style"] = "loose ink linework over muted watercolour, cream paper"

    # The seed belongs to the page, not to the invocation: a re-run from
    # script.json must redraw the same panels, so it is stored in the script.
    seed = args.seed or script.get("seed") or (
        int(hashlib.sha256(slugify(premise).encode()).hexdigest()[:8], 16) % 2_147_483_000
    )
    if script.get("seed") != seed:
        script["seed"] = seed
        if script_path.exists():
            script_path.write_text(
                json.dumps(script, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

    if args.dry_run:
        print(f"\nDRY RUN - {len(script['panels'])} image calls, 0 audio calls")
        print(f"  model {args.model} at {args.width}x{args.height}, seed {seed}+n\n")
        for panel in script["panels"]:
            print(f"  panel {panel['n']}: {panel_prompt(script, panel)}\n")
        return 0

    key = load_key()
    art: dict[int, Path] = {}
    audio: dict[int, Path] = {}
    for panel in script["panels"]:
        number = panel["n"]
        if args.only and number != args.only:
            existing = sorted((out / "panels").glob(f"{number}.*"))
            if existing:
                art[number] = existing[0].relative_to(out)
            continue
        existing = sorted(
            p for p in (out / "panels").glob(f"{number}.*") if p.suffix != ".mp3"
        )
        if existing and not args.force:
            print(f"  panel {number}: cached -> {existing[0].name}")
            art[number] = existing[0].relative_to(out)
        else:
            target = draw_panel(
                script, panel, key, args.model, args.width, args.height, seed,
                out / "panels" / str(number),
            )
            art[number] = target.relative_to(out)
        if args.narrate:
            sound = out / "panels" / f"{number}.mp3"
            if sound.exists() and not args.force:
                audio[number] = sound.relative_to(out)
            else:
                made = narrate_panel(panel, key, args.voice, sound)
                if made:
                    audio[number] = made.relative_to(out)

    page = out / "comic.html"
    page.write_text(
        build_page(script, art, audio, {"image": args.model, "text": args.text_model}),
        encoding="utf-8",
    )
    print(f"\nDone: {page}")
    print(f"  {len(art)} panels, seed {seed}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ApiError as error:
        print(f"\nAPI error: {error}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
