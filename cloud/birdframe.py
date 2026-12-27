"""Draw the bird frame's screen from recent eBird sightings.

Runs on a schedule (GitHub Actions). Each run:
  1. asks eBird for birds reported recently around each area in AREAS,
  2. picks the bird for the current time slot (a new one every
     `change_every_minutes` during the day, rarer birds first),
  3. draws the 800x480 screen in 4 greys and writes three files to --out:
       frame.bin  192,000 bytes, 2 pixels per byte (high nibble = left pixel),
                  each pixel 0 (black) .. 3 (white) - what the frame displays
       frame.png  the same picture, for checking in a browser
       frame.txt  first line is a short id; the frame redraws only when it changes

Environment:
  EBIRD_API_KEY   eBird API key (a repository secret)
  AREAS           "Name:lat,lng;Name:lat,lng" (a repository secret), e.g.
                  "home:51.50,-0.12;work:51.45,0.37" (names appear as "near home")

Local test without eBird:  python birdframe.py --fixture tests/fixture.json --now 2026-12-09T10:05
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
BIRD_ZIPS = sorted(ASSETS.glob("birds-*.zip"))  # the plates, in zips under 25 MB so the website can upload them
FONTS = ASSETS / "fonts"
W, H = 800, 480
LEVELS = [0, 85, 170, 255]  # the panel's 4 greys, black to white

# eBird names that differ from the name the artwork is filed under.
EXTRA_ALIASES = {
    "Nannus troglodytes": "Troglodytes troglodytes",
    "Schoeniclus schoeniclus": "Emberiza schoeniclus",
}

CREDIT_NAMES = {"vonwright": "von Wright", "dekay": "DeKay", "finchdavies": "Finch-Davies",
                "dorbigny": "d'Orbigny", "desmurs": "Des Murs", "ruppell": "Rüppell"}


# ---------------------------------------------------------------- settings

def load_settings() -> dict:
    return json.loads((HERE / "settings.json").read_text())


def parse_areas(text: str) -> list[tuple[str, float, float]]:
    areas = []
    for part in filter(None, (p.strip() for p in text.split(";"))):
        name, coords = part.rsplit(":", 1)
        lat, lng = (float(x) for x in coords.split(","))
        areas.append((name.strip(), lat, lng))
    if not areas:
        raise SystemExit("AREAS is empty")
    return areas


# ---------------------------------------------------------------- eBird

def fetch_area(key: str, lat: float, lng: float, settings: dict) -> list[dict]:
    """Latest sighting of each species nearby, plus eBird's "notable" reports
    (birds that are rare for the area or season), marked with "_notable"."""
    recent = ebird_get(key, "data/obs/geo/recent", lat, lng, settings)
    notable = ebird_get(key, "data/obs/geo/recent/notable", lat, lng, settings)
    return recent + [dict(o, _notable=True) for o in notable]


def ebird_get(key: str, path: str, lat: float, lng: float, settings: dict) -> list[dict]:
    query = urllib.parse.urlencode({
        "lat": f"{lat:.4f}", "lng": f"{lng:.4f}",
        "dist": settings["radius_km"], "back": settings["days_back"],
        "sppLocale": "en_UK",
    })
    req = urllib.request.Request(
        f"https://api.ebird.org/v2/{path}?{query}",
        headers={"X-eBirdApiToken": key, "User-Agent": "bird-frame/1.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:  # network hiccup: wait and retry
            last = e
            time.sleep(5 * (attempt + 1))
    raise SystemExit(f"eBird request failed: {last}")


# ---------------------------------------------------------------- names and art

def slug(name: str) -> str:
    return re.sub(r"[^a-z]+", "-", name.lower()).strip("-")


class Plates:
    def __init__(self):
        self.files: dict[str, tuple[zipfile.ZipFile, str]] = {}
        self.credits: dict[str, str] = {}
        for path in BIRD_ZIPS:
            z = zipfile.ZipFile(path)
            for n in z.namelist():
                if n.endswith(".webp"):
                    self.files[Path(n).stem] = (z, n)
                elif n == "credits.json":
                    self.credits.update(json.loads(z.read(n)))
        for v in load_settings().get("visitors", []):  # e.g. Squirmington the cat
            self.files[v["plate"]] = (None, str(ASSETS / f"{v['plate']}.webp"))
            self.credits[v["plate"]] = v["artist"]
        books = ASSETS / "plate_books.json"  # made by tools/plate_books.py
        self.books: dict[str, str] = json.loads(books.read_text()) if books.exists() else {}
        if not self.files:
            raise SystemExit("No bird plates found (cloud/assets/birds-*.zip)")
        aliases = json.loads((ASSETS / "aliases.json").read_text())
        aliases.update(EXTRA_ALIASES)
        self.alias = aliases
        self.reverse: dict[str, list[str]] = {}
        for old, new in aliases.items():
            self.reverse.setdefault(new, []).append(old)

    def key_for(self, sci: str) -> str | None:
        for name in [sci, self.alias.get(sci, "")] + self.reverse.get(sci, []):
            if name and slug(name) in self.files:
                return slug(name)
        return None

    def variants(self, key: str) -> list[str]:
        out = [key]
        n = 2
        while f"{key}-{n}" in self.files:
            out.append(f"{key}-{n}")
            n += 1
        return out


def tidy_common_name(name: str) -> str:
    """'Eurasian Blue Tit' -> 'Blue Tit'; 'Pied Wagtail/White Wagtail' -> 'Pied Wagtail'."""
    if "/" in name:
        first = name.split("/")[0].strip()
        if " " not in first:  # 'Eurasian/Green-winged Teal'
            first = f"{first} {name.split()[-1]}"
        name = first
    name = re.sub(r"^(Eurasian|European|Common) (?=(Blue Tit|Robin|Blackbird|Wren|Goldfinch|Bullfinch|"
                  r"Jay|Jackdaw|Nuthatch|Treecreeper|Siskin|Coot|Teal|Wigeon|Sparrowhawk|Skylark|"
                  r"Woodcock|Curlew|Oystercatcher|Blackcap|Greenfinch|Linnet|Chaffinch|Starling|"
                  r"Kestrel|Buzzard|Kingfisher|Magpie|Moorhen|Pheasant|Snipe|Redshank|Greenshank|"
                  r"Pochard|Shelduck|Stonechat|Green Woodpecker|Golden Plover|Raven)\b)", "", name)
    name = re.sub(r"^Northern (?=(Shoveler|Pintail|Lapwing|Wheatear|Gannet|Goshawk|Fulmar)\b)", "", name)
    name = re.sub(r"^Great (?=Cormorant\b)", "", name)
    return name


def tidy_place(obs: dict, area: str) -> str:
    if obs.get("locationPrivate"):
        return f"near {area}"  # private spots can be someone's home: never show them
    place = obs.get("locName", "")
    place = re.sub(r"\s*\((Full Area|restricted access)\)", "", place, flags=re.I)
    return place.replace("--", ", ").strip() or f"near {area}"


# ---------------------------------------------------------------- choosing the bird

def collect(results: list[tuple[str, list[dict]]], plates: Plates, settings: dict) -> list[dict]:
    skip = set(settings.get("skip", []))
    notable = {o["speciesCode"] for _, obs in results for o in obs if o.get("_notable")}
    best: dict[str, dict] = {}
    for area, observations in results:
        for o in observations:
            sci = o.get("sciName", "")
            if not sci or " x " in sci or "/" in sci or " sp." in sci or sci in skip:
                continue
            key = plates.key_for(sci)
            if not key:
                continue
            when = parse_obs_time(o["obsDt"], settings["timezone"])
            prev = best.get(o["speciesCode"])
            if prev and prev["when"] >= when:
                continue
            best[o["speciesCode"]] = {
                "code": o["speciesCode"], "sci": sci, "name": tidy_common_name(o["comName"]),
                "place": tidy_place(o, area), "when": when, "has_time": len(o["obsDt"]) > 10,
                "art": key, "notable": o["speciesCode"] in notable, "live": False,
            }
    return list(best.values())


def parse_obs_time(text: str, tz: str) -> dt.datetime:
    fmt = "%Y-%m-%d %H:%M" if len(text) > 10 else "%Y-%m-%d"
    return dt.datetime.strptime(text, fmt).replace(tzinfo=ZoneInfo(tz))


def just_seen(birds: list[dict], now: dt.datetime, settings: dict) -> dict | None:
    """A bird reported in the last few hours that isn't an everyday one, if any.

    eBird's notable (locally rare) reports come first, then favourites, then
    the most recent report. This follows what birders near her are finding
    right now, so it changes whenever something new comes in rather than on a
    timetable."""
    window = dt.timedelta(hours=settings.get("just_seen_hours", 3))
    common = set(settings.get("common", []))
    favourites = set(settings.get("favourites", []))
    live = [b for b in birds
            if b["has_time"] and b["sci"] not in common and dt.timedelta(0) <= now - b["when"] <= window]
    if not live:
        return None
    best = max(live, key=lambda b: (b["notable"], b["sci"] in favourites, b["when"], b["code"]))
    return dict(best, live=True)


def visitor(now: dt.datetime, settings: dict, visited: str, force: bool = False) -> dict | None:
    """Once a day a special guest takes the frame for `visitor_stay_minutes`,
    starting with the first run after a random daytime moment (a new moment each
    day). `visited` is when the last visit began, carried in frame.txt, so a late
    or skipped run can't show him twice or miss him. The stay is longer than the
    frame's own 15-minute check, so the frame can't step over him."""
    start, end = settings["day_starts_hour"] * 60, settings["day_ends_hour"] * 60
    minutes = now.hour * 60 + now.minute
    today = f"{now:%Y-%m-%d}"
    been = visited[:10] == today
    staying = False
    if been and len(visited) > 10:  # runs start a little late or early, hence the 5 minutes
        since = now - dt.datetime.fromisoformat(visited).replace(tzinfo=now.tzinfo)
        staying = dt.timedelta(0) <= since < dt.timedelta(minutes=settings.get("visitor_stay_minutes", 30) - 5)
    for v in settings.get("visitors", []):
        rng = random.Random(f"{v['plate']}-{today}")
        arrive = start + rng.randrange(0, end - start - 30)
        print(f"{v['name']} visits today at {arrive // 60:02d}:{arrive % 60:02d}"
              + (" (here now)" if staying else " (been already)" if been else ""))
        if force or staying or (not been and arrive <= minutes < end):
            return {"code": v["plate"], "sci": v["sci"], "name": v["name"], "place": v["place"],
                    "when": now, "has_time": False, "when_text": v.get("seen", "Unknown"),
                    "art": v["plate"], "book": v.get("book"), "notable": False, "live": False}
    return None


def pick(birds: list[dict], now: dt.datetime, settings: dict, visited: str = "") -> dict:
    """Something just seen if there is one; otherwise a rotation through the
    last few days' birds that gives the same answer for every run in one time
    slot, so the frame isn't redrawn needlessly."""
    until = settings.get("visitor_until")  # optional: keep the visitor up until this UK time
    if until and now < dt.datetime.fromisoformat(until).replace(tzinfo=now.tzinfo):
        guest = visitor(now, settings, visited, force=True)
        if guest:
            return guest
    guest = visitor(now, settings, visited)
    if guest:
        return guest
    live = just_seen(birds, now, settings)
    if live:
        return live

    newest = max(b["when"] for b in birds)
    fresh = [b for b in birds if newest - b["when"] <= dt.timedelta(hours=24)]
    pool = fresh if len(fresh) >= 6 else birds

    common = set(settings.get("common", []))
    favourites = set(settings.get("favourites", []))
    seed = now.strftime("%Y-%m-%d")
    rng = random.Random(seed)
    fav = sorted((b for b in pool if b["sci"] in favourites), key=lambda b: b["code"])
    rest = [b for b in pool if b["sci"] not in favourites]
    notable = sorted((b for b in rest if b["notable"]), key=lambda b: b["code"])
    rare = sorted((b for b in rest if not b["notable"] and b["sci"] not in common), key=lambda b: b["code"])
    usual = sorted((b for b in rest if not b["notable"] and b["sci"] in common), key=lambda b: b["code"])
    rng.shuffle(notable)
    rng.shuffle(rare)
    rng.shuffle(usual)
    order = fav + notable + rare + usual

    start, end = settings["day_starts_hour"], settings["day_ends_hour"]
    minutes = (now.hour - start) * 60 + now.minute
    minutes = max(0, min(minutes, (end - start) * 60 - 1))  # overnight: keep the evening's bird
    slot = minutes // settings["change_every_minutes"]
    return order[slot % len(order)]


# ---------------------------------------------------------------- drawing

def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


def to_levels(img: Image.Image, dither: bool) -> Image.Image:
    pal = Image.new("P", (1, 1))
    pal.putpalette(sum(([v, v, v] for v in LEVELS), []) + [0] * (252 * 3))
    mode = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
    return img.convert("RGB").quantize(palette=pal, dither=mode)  # palette indices 0..3


def when_text(b: dict, now: dt.datetime) -> str:
    days = (now.date() - b["when"].date()).days
    day = "Today" if days == 0 else "Yesterday" if days == 1 else b["when"].strftime("%a %-d %b")
    if not b["has_time"]:
        return day
    return f"{day}, {b['when'].strftime('%-I:%M %p').lower()}"


def fit_title(draw, text, max_w):
    for size in range(80, 43, -4):
        f = font("CormorantGaramond-Italic.ttf", size)
        if draw.textlength(text, font=f) <= max_w:
            return [text], f
    f = font("CormorantGaramond-Italic.ttf", 52)
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = f"{cur} {w}".strip()
        if draw.textlength(t, font=f) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines[:2], f


def wrap(draw, text, f, max_w, max_lines=2):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = f"{cur} {w}".strip()
        if draw.textlength(t, font=f) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(",") + "…"
    return lines


def render(b: dict, now: dt.datetime, settings: dict, plates: Plates) -> Image.Image:
    variants = plates.variants(b["art"])
    art_key = variants[now.toordinal() % len(variants)]  # a different plate on different days
    z, name = plates.files[art_key]
    plate = Image.open(z.open(name) if z else name).convert("L")
    plate.thumbnail((400, 405), Image.LANCZOS)  # stays clear of the credit line
    plate = ImageOps.autocontrast(plate, cutoff=1)
    plate = ImageEnhance.Contrast(plate).enhance(1.1).point(lambda v: 255 if v > 222 else v)
    plate = to_levels(plate, dither=True)

    canvas = Image.new("L", (W, H), 255)
    canvas.paste(plate.convert("RGB").convert("L"), (20 + (410 - plate.width) // 2, 18 + (420 - plate.height) // 2))
    d = ImageDraw.Draw(canvas)
    x, right = 455, 770
    small = font("CrimsonText-SemiBold.ttf", 17)
    body = font("CrimsonText-Regular.ttf", 21)
    latin = font("CrimsonText-Italic.ttf", 22)
    tiny = font("CrimsonText-Regular.ttf", 16)
    tiny_italic = font("CrimsonText-Italic.ttf", 16)
    love = font("EBGaramond-Italic.ttf", 34)

    y = 60
    d.text((x, y), now.strftime("%A %-d %B").upper(), font=small, fill=85)
    lines, tf = fit_title(d, b["name"], right - x)
    y += 22
    for ln in lines:
        d.text((x - 4, y), ln, font=tf, fill=0)
        y += int(tf.size * 1.08)
    y += 4
    d.text((x, y), b["sci"], font=latin, fill=85)
    y += 40
    d.line((x, y, right, y), fill=0, width=1)
    y += 14
    d.text((x, y), "Just seen near you" if b.get("live") else "Latest sighting near you", font=small, fill=0)
    y += 24
    d.text((x, y), b.get("when_text") or when_text(b, now), font=body, fill=85)
    y += 26
    place_lines = [ln for part in b["place"].split("\n") for ln in wrap(d, part, body, right - x)]
    for ln in place_lines:
        d.text((x, y), ln, font=body, fill=85)
        y += 26

    message = settings.get("messages_for", {}).get(b["sci"], settings["message"])
    d.text((right, 440), message, font=love, fill=0, anchor="rs")
    source = plates.credits.get(art_key, "")
    who = CREDIT_NAMES.get(source, source.title()) if source else ""
    if who:
        # "Gould, The Birds of Europe" with the book in italics, as long
        # as it stays clear of the message; otherwise just the artist.
        lead = who
        book = b.get("book") or plates.books.get(art_key)
        room = d.textbbox((right, 440), message, font=love, anchor="rs")[0] - 50
        if book and 30 + d.textlength(lead + ", ", font=tiny) + d.textlength(book, font=tiny_italic) <= room:
            lead += ", "
            d.text((30, 458), lead, font=tiny, fill=85, anchor="ls")
            d.text((30 + d.textlength(lead, font=tiny), 458), book, font=tiny_italic, fill=85, anchor="ls")
        else:
            d.text((30, 458), lead, font=tiny, fill=85, anchor="ls")

    # Text was drawn antialiased; snap everything to the 4 greys without dithering.
    return to_levels(canvas, dither=False)


def greeting_for(now: dt.datetime, settings: dict) -> str | None:
    """'morning' from morning_from until birds_from, 'night' once the birds stop
    (day_ends_hour) until morning_from. Times are UK clock times like "04:00"."""
    def mins(hhmm: str) -> int:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)
    now_m = now.hour * 60 + now.minute
    if now_m >= settings["day_ends_hour"] * 60 or now_m < mins(settings.get("morning_from", "04:00")):
        return "night"
    if now_m < mins(settings.get("birds_from", "06:30")):
        return "morning"
    return None


def render_greeting(kind: str, now: dt.datetime, settings: dict) -> Image.Image:
    """A screen with no bird: good morning and the date, or goodnight and the message."""
    canvas = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(canvas)
    big = font("CormorantGaramond-Italic.ttf", 104)
    small = font("CrimsonText-SemiBold.ttf", 22)
    love = font("EBGaramond-Italic.ttf", 42)
    cx = W // 2
    if kind == "morning":
        d.text((cx, 235), "Good morning", font=big, fill=0, anchor="ms")
        d.line((cx - 70, 278, cx + 70, 278), fill=85, width=1)
        d.text((cx, 325), now.strftime("%A %-d %B").upper(), font=small, fill=85, anchor="ms")
    else:
        d.text((cx, 235), "Goodnight", font=big, fill=0, anchor="ms")
        d.line((cx - 70, 278, cx + 70, 278), fill=85, width=1)
        d.text((cx, 335), settings["message"], font=love, fill=0, anchor="ms")
    return to_levels(canvas, dither=False)


def write_frame(out: Path, image: Image.Image, summary: str, visited: str) -> str:
    data = pack(image)
    out.mkdir(parents=True, exist_ok=True)
    (out / "frame.bin").write_bytes(data)
    image.convert("RGB").save(out / "frame.png")
    ident = hashlib.sha1(data).hexdigest()[:12]
    (out / "frame.txt").write_text(f"{ident}\n{summary}\nvisited: {visited}\n")
    return ident


def pack(indexed: Image.Image) -> bytes:
    px = indexed.tobytes()  # one palette index (0..3) per pixel, row by row
    assert len(px) == W * H and max(px) <= 3
    return bytes((px[i] << 4) | px[i + 1] for i in range(0, len(px), 2))


# ---------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out")
    ap.add_argument("--fixture", help="JSON {area name: [eBird observations]} instead of calling eBird")
    ap.add_argument("--now", help="pretend time, e.g. 2026-12-09T10:05 (UK time)")
    ap.add_argument("--bird", help="test only: force this eBird species code")
    ap.add_argument("--visitor-now", action="store_true", help="test only: show today's visitor right away")
    ap.add_argument("--previous", help="the frame.txt currently published (remembers today's visitor)")
    args = ap.parse_args()

    settings = load_settings()
    tz = ZoneInfo(settings["timezone"])
    now = dt.datetime.fromisoformat(args.now).replace(tzinfo=tz) if args.now else dt.datetime.now(tz)
    out = Path(args.out)

    visited = ""
    if args.previous and Path(args.previous).exists():
        for line in Path(args.previous).read_text().splitlines():
            if line.startswith("visited:"):
                visited = line.split(":", 1)[1].strip()

    # Before the birds start and after they stop: a greeting, no bird (no eBird needed).
    greeting = None if (args.bird or args.visitor_now) else greeting_for(now, settings)
    if greeting:
        image = render_greeting(greeting, now, settings)
        title = "Good morning" if greeting == "morning" else "Goodnight"
        ident = write_frame(out, image, f"{title} | {now:%Y-%m-%d %H:%M}", visited)
        print(f"{ident}  {title} screen")
        return

    if args.fixture:
        data = json.loads(Path(args.fixture).read_text())
        results = list(data.items())
    else:
        key = os.environ.get("EBIRD_API_KEY", "").strip()
        if not key:
            raise SystemExit("EBIRD_API_KEY is not set")
        areas = parse_areas(os.environ.get("AREAS", ""))
        results = [(name, fetch_area(key, lat, lng, settings)) for name, lat, lng in areas]

    plates = Plates()
    birds = collect(results, plates, settings)
    if not birds:
        print("No birds with artwork in the results; leaving the current frame as it is.")
        sys.exit(0)

    if args.visitor_now:
        bird = visitor(now, settings, visited, force=True)
    elif args.bird:
        bird = next(b for b in birds if b["code"] == args.bird)
    else:
        bird = pick(birds, now, settings, visited)
    if bird.get("when_text") and not args.visitor_now and visited[:10] != f"{now:%Y-%m-%d}":
        visited = f"{now:%Y-%m-%dT%H:%M}"  # a visitor: remember when today's visit began
    image = render(bird, now, settings, plates)
    summary = f"{bird['name']} | {bird['place'].replace(chr(10), ', ')} | {bird['when']:%Y-%m-%d %H:%M}"
    ident = write_frame(out, image, summary, visited)
    mode = "visitor" if bird.get("when_text") else "just seen" if bird.get("live") else "rotation"
    print(f"{ident}  {bird['name']} ({bird['sci']}) at {bird['place'].replace(chr(10), ', ')} [{mode}{', notable' if bird['notable'] else ''}], {len(birds)} species to choose from")


if __name__ == "__main__":
    main()
