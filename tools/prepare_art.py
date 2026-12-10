"""One-off: turn Fugleramme's colour cut-outs into small greyscale plates.

Each bird is flattened onto white, converted to greyscale and shrunk to fit
the 400x440 box the screen layout gives it. Dithering to 4 greys happens at
render time, so these stay smooth. Usage:
    python tools/prepare_art.py /path/to/fugleramme/assets/artwork/classic
"""
import json, sys
from pathlib import Path
from PIL import Image

src = Path(sys.argv[1])
out = Path(__file__).resolve().parent.parent / "cloud" / "assets" / "birds"
out.mkdir(parents=True, exist_ok=True)
manifest = json.loads((src / "manifest.json").read_text())
credits = {}
for f in sorted((src / "birds").glob("*.webp")):
    im = Image.open(f).convert("RGBA")
    bbox = im.getchannel("A").getbbox()
    if bbox:
        im = im.crop(bbox)
    im.thumbnail((400, 440), Image.LANCZOS)
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    bg.alpha_composite(im)
    bg.convert("L").save(out / f.name, "WEBP", quality=88, method=6)
    credits[f.stem] = manifest.get(f"birds/{f.name}", {}).get("source", "")
(out / "credits.json").write_text(json.dumps(credits, indent=0, sort_keys=True))
print(len(credits), "plates - now zip the folder: cd cloud/assets/birds && split it into cloud/assets/birds-1.zip and birds-2.zip, each under 25 MB")
