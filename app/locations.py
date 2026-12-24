"""Rwanda: province > district > sector > cell.

Provinces and districts are built in. For sector and cell suggestions, put an official list
in app/data/locations.csv with the header: district,sector,cell
Without that file people simply type the sector and cell.
"""
import csv
import os

PROVINCES = {
    "Kigali City": ["Gasabo", "Kicukiro", "Nyarugenge"],
    "Northern Province": ["Burera", "Gakenke", "Gicumbi", "Musanze", "Rulindo"],
    "Southern Province": ["Gisagara", "Huye", "Kamonyi", "Muhanga", "Nyamagabe", "Nyanza", "Nyaruguru", "Ruhango"],
    "Eastern Province": ["Bugesera", "Gatsibo", "Kayonza", "Kirehe", "Ngoma", "Nyagatare", "Rwamagana"],
    "Western Province": ["Karongi", "Ngororero", "Nyabihu", "Nyamasheke", "Rubavu", "Rusizi", "Rutsiro"],
}


def _load():
    path = os.path.join(os.path.dirname(__file__), "data", "locations.csv")
    tree = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                cells = tree.setdefault(row["district"].strip(), {}).setdefault(row["sector"].strip(), set())
                if row.get("cell"):
                    cells.add(row["cell"].strip())
    return {d: {s: sorted(c) for s, c in sectors.items()} for d, sectors in tree.items()}


TREE = _load()
