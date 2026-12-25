"""Météo PMU de chaque Quinté de l'historique -> data/meteo.csv (complété à chaque passage)."""
import csv
import datetime as dt

import collecte as c

CHAMPS = "date reunion ciel temperature vent".split()
FICHIER = c.DATA / "meteo.csv"


def charger() -> dict:
    if not FICHIER.exists():
        return {}
    with FICHIER.open(encoding="utf-8", newline="") as f:
        return {x["date"]: x for x in csv.DictReader(f, delimiter=";")}


def main() -> None:
    connues = charger()
    for course in c.charger("courses"):
        date = course["date"]
        if date in connues:
            continue
        programme = c.lire(dt.date.fromisoformat(date).strftime("%d%m%Y"))
        if not programme:
            continue
        for reunion in programme["programme"]["reunions"]:
            if str(reunion.get("numOfficiel")) == str(course["reunion"]):
                m = reunion.get("meteo") or {}
                connues[date] = {"date": date, "reunion": course["reunion"], "ciel": m.get("nebulositeLibelleCourt", ""),
                                 "temperature": m.get("temperature", ""), "vent": m.get("forceVent", "")}
    with FICHIER.open("w", encoding="utf-8", newline="") as f:
        sortie = csv.DictWriter(f, CHAMPS, delimiter=";", lineterminator="\n")
        sortie.writeheader()
        sortie.writerows(connues[d] for d in sorted(connues))
    print(len(connues), "courses,", sum(x["temperature"] not in ("", None) for x in connues.values()), "avec météo")


if __name__ == "__main__":
    main()
