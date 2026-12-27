"""Categories that the editor creates freely: a name, a hue and a symbol. The page derives the colours for dark and
light from the hue. Mixed into the store of a site that has them; the site's schema holds TABLE."""
from .db import Invalid, clean_text, fold, number, stamp, utc

TABLE = """CREATE TABLE categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, key TEXT NOT NULL UNIQUE,
    hue INTEGER NOT NULL, symbol TEXT NOT NULL, created_at TEXT NOT NULL)"""
SYMBOLS = {
    "gespraech": "Krieg und Politik, Diplomatie", "schild": "Verteidigung, Versicherung", "kurve": "Wirtschaft", "muenze": "Geld, Rechnungen", "paket": "Handel, Bestellungen",
    "blatt": "Natur", "thermometer": "Klima", "pfote": "Tiere", "planet": "Raumfahrt", "stern": "Astronomie, Auszeichnungen", "puls": "Gesundheit", "chip": "Technik",
    "telefon": "Netz, Medien", "saeulen": "Behörden, Recht", "vertrag": "Verträge, Abos", "kalender": "Termine", "schloss": "Sicherheit", "ball": "Sport", "note": "Kultur, Musik",
    "blitz": "Energie, Unfälle", "welle": "Meer, Wetter", "buch": "Wissen, Bildung", "rad": "Verkehr", "etikett": "Sonstiges"}


class Categories:
    @staticmethod
    def _hue(value):
        return number("farbton", value, 0, 359)

    @staticmethod
    def _symbol(value):
        if not isinstance(value, str) or value not in SYMBOLS:
            raise Invalid(f"symbol must be one of: {', '.join(SYMBOLS)}")
        return value

    def _category(self, db, name):
        row = db.execute("SELECT * FROM categories WHERE key=?", (fold(clean_text("kategorie", name, 40, True)),)).fetchone()
        if row:
            return row
        known = ", ".join(row["name"] for row in db.execute("SELECT name FROM categories ORDER BY id")) or "none yet"
        raise Invalid(f"unknown kategorie. Known: {known}. Use create_category if none of them fits")

    def _add_category(self, db, name, hue, symbol):
        name = clean_text("name", name, 40, True)
        self._public(name)
        row = db.execute("SELECT * FROM categories WHERE key=?", (fold(name),)).fetchone()
        if row:
            return {"ergebnis": "schon vorhanden", **self._category_out(row)}
        hue, symbol = self._hue(hue), self._symbol(symbol)
        new = db.execute("INSERT INTO categories(name, key, hue, symbol, created_at) VALUES(?,?,?,?,?)", (name, fold(name), hue, symbol, stamp(utc()))).lastrowid
        return {"ergebnis": "angelegt", **self._category_out(db.execute("SELECT * FROM categories WHERE id=?", (new,)).fetchone())}

    @staticmethod
    def _category_out(row):
        return {"name": row["name"], "farbton": row["hue"], "symbol": row["symbol"]}

    def add_category(self, name, hue, symbol):
        with self.write() as db:
            return self._add_category(db, name, hue, symbol)

    def change_category(self, name, new_name=None, hue=None, symbol=None):
        with self.write() as db:
            row = self._category(db, name)
            new_name = clean_text("neuer_name", new_name, 40, True) if new_name is not None else row["name"]
            self._public(new_name)
            other = db.execute("SELECT id FROM categories WHERE key=? AND id<>?", (fold(new_name), row["id"])).fetchone()
            if other:
                raise Invalid("another kategorie already has this name", "doppelt")
            db.execute("UPDATE categories SET name=?, key=?, hue=?, symbol=? WHERE id=?",
                       (new_name, fold(new_name), row["hue"] if hue is None else self._hue(hue), row["symbol"] if symbol is None else self._symbol(symbol), row["id"]))
            return {"ergebnis": "geaendert", **self._category_out(db.execute("SELECT * FROM categories WHERE id=?", (row["id"],)).fetchone())}
