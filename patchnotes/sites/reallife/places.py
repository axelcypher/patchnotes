"""Looks up place names in the bundled list (Natural Earth and GeoNames, see scripts/build_places.py). No service is asked."""
import gzip
import unicodedata
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).parent / "places.tsv.gz"


def key(name):
    """Lower case without accents and punctuation, so Kyjiw, Sao Paulo and São Paulo find their place."""
    plain = unicodedata.normalize("NFD", str(name).casefold().replace("ß", "ss"))
    return " ".join("".join(char if char.isalnum() else " " for char in plain if not unicodedata.combining(char)).split())


@lru_cache(maxsize=1)
def _index():
    index = {}
    with gzip.open(FILE, "rt", encoding="utf-8") as lines:
        rows = [line.rstrip("\n").split("\t") for line in lines]
    countries = {}  # any name of a country -> the shown one
    for kind, shown, others, country, *_ in rows:
        if kind == "Land":
            countries.update((key(name), shown) for name in [shown, *others.split("|")])
    for kind, shown, others, country, region, lon, lat, weight in rows:
        place = (kind, shown, country, region, float(lon), float(lat), int(weight))
        for rank, name in enumerate(dict.fromkeys(key(name) for name in [shown, *others.split("|")] if name)):
            index.setdefault(name, []).append((rank > 0, place))
    return index, countries


def find(name):
    """The most likely place of that name, or None. "Paris, USA" narrows it to a country or region."""
    index, countries = _index()
    full, (first, _, more) = key(name), name.partition(",")
    found = index.get(full, [])
    if not found and more.strip():
        within = key(more)
        country = countries.get(within)
        found = [(other, place) for other, place in index.get(key(first), []) if country and place[2] == country or key(place[3]) == within]
    if not found:
        return None
    _, (kind, shown, country, region, lon, lat, _) = min(found, key=lambda item: (-item[1][6] * (0.2 if item[0] else 1)))
    where = ", ".join(dict.fromkeys(part for part in (shown, region, country) if part))
    return {"name": f"{where} ({kind})", "lon": lon, "lat": lat}
