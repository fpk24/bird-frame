"""One-off: work out which book each plate came from, for the credit line.

Reads Fugleramme's manifest.json (plate -> artist key + source URL) and writes
cloud/assets/plate_books.json (plate -> book title). A plate gets a title only
when its artist made one book here or its source URL names the book; anything
ambiguous gets none, and the frame then shows just the artist.

    python tools/plate_books.py path/to/fugleramme/assets/artwork/classic/manifest.json
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

# (artist key, regex on the source URL or None for "any URL", book title)
# First match wins. Titles from cloud/assets/ATTRIBUTION-plates.md.
RULES = [
    # Gould published many works; only name the book when the URL does.
    ("gould", r"[Bb]irds_?I?(?:of_)?Europe|birds%20of%20europe", "The Birds of Europe"),
    ("gould", r"[Aa]ustralia", "The Birds of Australia"),
    ("gould", r"centurybirds|Century_of_Birds|Himalaya", "A Century of Birds from the Himalaya Mountains"),
    ("gould", r"greatbrit|Great_Britain|GreatBritain", "The Birds of Great Britain"),
    ("gould", r"New_Guinea|newguinea", "The Birds of New Guinea"),
    ("gould", r"[Bb]irds_?(?:of_)?Asia|birdsofasia", "The Birds of Asia"),
    ("vonwright", None, "Svenska Fåglar"),
    ("dresser", None, "A History of the Birds of Europe"),
    ("audubon", None, "The Birds of America"),
    ("keulemans", r"[Oo]nze[_ ]?vogels|onzevogels", "Onze Vogels in Huis en Tuin"),
    ("morris", None, "British Game Birds and Wildfowl"),
    ("lilford", None, "Coloured Figures of the Birds of the British Islands"),
    ("desmurs", None, "Iconographie Ornithologique"),
    ("dorbigny", None, "Dictionnaire Universel d'Histoire Naturelle"),
    ("jardine", None, "Illustrations of Ornithology"),
    ("wilson", None, "American Ornithology"),
    ("siebold", None, "Fauna Japonica"),
    ("temminck", None, "Nouveau Recueil de Planches Coloriées"),
    ("martinet", r"planchesenlumin", "Planches Enluminées"),
    ("bonaparte", r"Iconografia", "Iconografia della Fauna Italica"),
    ("emory", None, "Report on the Mexican Boundary Survey"),
    ("baird", r"1860", "The Birds of North America"),
    ("bree", None, "A History of the Birds of Europe"),
    ("greene", None, "Parrots in Captivity"),
    ("legge", None, "A History of the Birds of Ceylon"),
    ("levaillant", None, "Histoire Naturelle des Oiseaux d'Afrique"),
    ("vieillot", None, "La Galerie des Oiseaux"),
    ("ruppell", None, "Neue Wirbelthiere zu der Fauna von Abyssinien"),
    ("sclater", None, "Exotic Ornithology"),
    ("elliot", r"newheretofore", "New and Heretofore Unfigured Birds of North America"),
    ("dawson", None, "The Birds of California"),
    ("cassin", r"[Ii]llustrations", "Illustrations of the Birds of California"),
    ("malherbe", None, "Monographie des Picidées"),
    ("holmes", None, "Birds of the West"),
    ("sharpe", None, "A Monograph of the Hirundinidae"),
    ("whitaker", None, "The Birds of Tunisia"),
    ("finchdavies", None, "The Game-Birds and Water-Fowl of South Africa"),
    ("lesson", None, "Histoire Naturelle des Oiseaux-Mouches"),
    ("edwards", r"naturalhistoryof", "A Natural History of Uncommon Birds"),
    ("naumann", None, "Naturgeschichte der Vögel Mitteleuropas"),
]


def book_for(source, url):
    for key, pattern, title in RULES:
        if key != source:
            continue
        if pattern is None:
            return title
        m = re.search(pattern, url)
        if m:
            return title
    return None


def main(manifest_path):
    manifest = json.loads(Path(manifest_path).read_text())
    out, missing = {}, Counter()
    for path, entry in manifest.items():
        key = Path(path).stem
        book = book_for(entry.get("source", ""), entry.get("url", ""))
        if book:
            out[key] = book
        else:
            missing[entry.get("source", "?")] += 1
    dest = Path(__file__).resolve().parent.parent / "cloud" / "assets" / "plate_books.json"
    dest.write_text(json.dumps(dict(sorted(out.items())), indent=0, ensure_ascii=False) + "\n")
    print(f"{len(out)} of {len(manifest)} plates named -> {dest}")
    print("no book for:", missing.most_common(12))


if __name__ == "__main__":
    main(sys.argv[1])
