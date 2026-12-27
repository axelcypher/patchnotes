"""Builds patchnotes/sites/reallife/places.tsv.gz, the bundled place names. Needed only to refresh the data.

    python scripts/build_places.py <folder with the Natural Earth files> <cities.json>

Natural Earth (public domain), 1:10m GeoJSON: populated_places, admin_0_countries, admin_1_states_provinces,
geography_regions_polys, geography_marine_polys, lakes. cities.json is GeoNames (CC BY 4.0) as a list of
{name, country, population, lon, lat}, for example from the npm package all-the-cities.
"""
import gzip
import json
import sys
from pathlib import Path

MIN_POPULATION = 10000
OUT = Path(__file__).parent.parent / "patchnotes/sites/reallife/places.tsv.gz"
FEW = {"USA": "USA|Vereinigte Staaten|US", "GBR": "UK|Großbritannien|Vereinigtes Königreich", "COD": "DR Kongo|Demokratische Republik Kongo|Kongo-Kinshasa",
       "KOR": "Südkorea", "PRK": "Nordkorea", "CZE": "Tschechien", "ARE": "VAE", "NLD": "Niederlande|Holland", "TWN": "Taiwan", "BLR": "Belarus|Weißrussland", "CHN": "China"}

# Names that are common in the news and missing or misleading in both sources: kind, shown, others, country, lon, lat
EXTRA = [("Ort", "Kyjiw", ["Kiew", "Kiev", "Kyiv"], "UKR", 30.52, 50.45), ("Region", "Gazastreifen", ["Gaza", "Gaza Strip"], "PSX", 34.4, 31.42),
         ("Region", "Westjordanland", ["West Bank"], "PSX", 35.25, 31.95), ("Meer", "Straße von Hormus", ["Hormus", "Strait of Hormuz"], "", 56.4, 26.6),
         ("Meer", "Karibik", ["Caribbean"], "", -75.0, 15.0), ("Meer", "Pazifik", ["Pacific"], "", -160.0, 10.0), ("Meer", "Atlantik", ["Atlantic"], "", -35.0, 25.0),
         ("Meer", "Indischer Ozean", ["Indian Ocean", "Indik"], "", 75.0, -15.0), ("Region", "Arktis", ["Arctic"], "", 0.0, 85.0), ("Region", "Antarktis", ["Antarctica"], "", 0.0, -82.0),
         ("Ort", "Cape Canaveral", ["Kap Canaveral", "Kennedy Space Center"], "USA", -80.6, 28.4), ("Ort", "Boca Chica", ["Starbase"], "USA", -97.16, 25.99),
         ("Region", "Cerro Pachón", ["Cerro Pachon"], "CHL", -70.74, -30.24), ("Region", "Pantanal", [], "BRA", -56.6, -17.0), ("Region", "Naher Osten", ["Middle East"], "", 41.0, 31.0),
         ("Region", "Europa", ["Europe", "EU", "Europäische Union"], "", 10.0, 50.0), ("Region", "Afrika", ["Africa"], "", 20.0, 5.0), ("Region", "Asien", ["Asia"], "", 90.0, 40.0)]


def layer(folder, name):
    data = json.loads((folder / f"ne_10m_{name}.geojson").read_text(encoding="utf-8"))
    for feature in data["features"]:
        yield {key.lower(): value for key, value in feature["properties"].items()}, feature["geometry"]


def middle(geometry):
    """Centre of gravity of the largest outer ring."""
    parts = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    best = (0, 0, 0)
    for part in parts:
        ring, area, x, y = part[0], 0, 0, 0
        for (x0, y0, *_), (x1, y1, *_) in zip(ring, ring[1:]):
            cross = x0 * y1 - x1 * y0
            area, x, y = area + cross, x + (x0 + x1) * cross, y + (y0 + y1) * cross
        if abs(area) > best[0]:
            best = (abs(area), x / (3 * area), y / (3 * area))
    return best[1], best[2]


def main(folder, cities):
    rows, names, known = [], {}, set()

    def add(kind, shown, others, country, region, lon, lat, weight):
        others = list(dict.fromkeys(name.strip() for name in others if name and name.strip() and name != shown))
        rows.append("\t".join([kind, shown.strip(), "|".join(others), country or "", region or "", f"{lon:.2f}", f"{lat:.2f}", str(int(weight))]))

    for p, _ in layer(folder, "admin_0_countries"):
        few = FEW.get(p["adm0_a3"], "").split("|")
        shown = few[0] if few[0] else p["name_de"] or p["name"]
        names[p["adm0_a3"]] = shown
        if p["iso_a2"] != "-99":
            names[p["iso_a2"]] = shown
        add("Land", shown, [*few, p["name_de"], p["name"], p["name_en"], p["admin"], p["adm0_a3"]], shown, "", p["label_x"], p["label_y"], 60_000_000)
    names.setdefault("FR", "Frankreich")
    names.setdefault("NO", "Norwegen")
    for p, _ in layer(folder, "admin_1_states_provinces"):
        if p["name"] or p["name_de"]:
            add("Region", p["name_de"] or p["name"], [p["name"], p["name_en"]], names.get(p["adm0_a3"], p["admin"]), "", p["longitude"], p["latitude"], 2_000_000 - 100_000 * p["scalerank"])
    for kind, name, weight in (("Region", "geography_regions_polys", 3_000_000), ("Meer", "geography_marine_polys", 5_000_000), ("See", "lakes", 500_000)):
        for p, geometry in layer(folder, name):
            if p["name"] or p["name_de"]:
                add(kind, p["name_de"] or p["name"].title(), [p["name"], p.get("namealt"), p["name_en"]], "", "", *middle(geometry), weight - 10_000 * p["scalerank"])
    for p, _ in layer(folder, "populated_places"):
        country = names.get(p["adm0_a3"], p["adm0name"])
        add("Ort", p["name_de"] or p["name"], [p["name"], p["name_en"], p["namealt"]], country, p.get("adm1name"), p["longitude"], p["latitude"], max(p["pop_max"], 1000))
        known.update((name, round(p["longitude"]) + i, round(p["latitude"]) + j) for name in (p["name"], p["name_en"], p["name_de"]) for i in (-1, 0, 1) for j in (-1, 0, 1))
    for city in json.loads(Path(cities).read_text(encoding="utf-8")):
        if city["population"] >= MIN_POPULATION and (city["name"], round(city["lon"]), round(city["lat"])) not in known:
            add("Ort", city["name"], [city.get("alt")], names.get(city["country"], city["country"]), "", city["lon"], city["lat"], city["population"])
    for kind, shown, others, country, lon, lat in EXTRA:
        add(kind, shown, others, names.get(country, ""), "", lon, lat, 90_000_000)
    with open(OUT, "wb") as file, gzip.GzipFile(fileobj=file, mode="wb", mtime=0, compresslevel=9) as packed:
        packed.write("\n".join(rows).encode())
    print(len(rows), "places,", OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
