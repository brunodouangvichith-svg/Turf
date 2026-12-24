"""Historique des courses du Quinté+ (et leurs rapports Tiercé / Quinté+) depuis l'API publique TurfInfo du PMU.

API non documentée : elle peut changer sans préavis. Une requête à la fois, avec une pause.
Usage : python collecte.py [--annees 3]
"""
import argparse
import csv
import datetime as dt
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://online.turfinfo.api.pmu.fr/rest/client/1/programme/"
DATA = Path(__file__).parent / "data"
TABLES = {
    "courses": "date reunion course hippodrome libelle discipline specialite distance allocation partants terrain arrivee".split(),
    "partants": ("date reunion course num nom age sexe statut corde poids valeur deferre oeilleres jockey entraineur "
                 "musique courses victoires places gains_carriere gains_annee cote_matin cote_finale arrivee").split(),
    "rapports": "date reunion course pari libelle combinaison euros_pour_1 gagnants".split(),
}


def lire(chemin: str, essais: int = 3):
    """JSON de l'API ; None si la ressource n'existe pas."""
    for essai in range(1, essais + 1):
        try:
            requete = urllib.request.Request(BASE + chemin, headers={"User-Agent": "collecte-turf/1.0", "Accept": "application/json"})
            with urllib.request.urlopen(requete, timeout=30) as r:
                corps = r.read()
                return json.loads(corps) if r.status == 200 and corps else None
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                return None
            if essai == essais:
                raise
        except (OSError, ValueError):
            if essai == essais:
                raise
        time.sleep(5 * essai)


def quinte(programme: dict):
    for reunion in programme["programme"]["reunions"]:
        for c in reunion["courses"]:
            if any(p.get("typePari") in ("QUINTE_PLUS", "E_QUINTE_PLUS") for p in c.get("paris", [])):
                return reunion, c
    return None


def places(ordre) -> dict:
    """ordreArrivee [[1], [9], [2, 3]] -> {numéro: place} (les ex æquo partagent la place)."""
    sortie, rang = {}, 1
    for groupe in ordre or []:
        for num in groupe:
            sortie[num] = rang
        rang += len(groupe)
    return sortie


def extraire(date: str, reunion: dict, course: dict, participants: dict, rapports: list) -> dict:
    cle = {"date": date, "reunion": course["numReunion"], "course": course["numOrdre"]}
    arrivee = places(course.get("ordreArrivee"))
    lignes = {"courses": [{**cle,
        "hippodrome": reunion.get("hippodrome", {}).get("libelleCourt", ""), "libelle": course.get("libelle", ""),
        "discipline": course.get("discipline", ""), "specialite": course.get("specialite", ""),
        "distance": course.get("distance", ""), "allocation": course.get("montantPrix", ""),
        "partants": course.get("nombreDeclaresPartants", ""),
        "terrain": (course.get("penetrometre") or {}).get("intitule", ""),
        "arrivee": "-".join(str(n) for n in sorted(arrivee, key=arrivee.get))}], "partants": [], "rapports": []}
    for p in participants.get("participants", []):
        gains = p.get("gainsParticipant") or {}
        lignes["partants"].append({**cle,
            "num": p.get("numPmu", ""), "nom": p.get("nom", ""), "age": p.get("age", ""), "sexe": p.get("sexe", ""),
            "statut": p.get("statut", ""), "corde": p.get("placeCorde", ""), "poids": p.get("handicapPoids", ""),
            "valeur": p.get("handicapValeur", ""), "deferre": p.get("deferre", ""), "oeilleres": p.get("oeilleres", ""),
            "jockey": p.get("driver", ""), "entraineur": p.get("entraineur", ""), "musique": p.get("musique", ""),
            "courses": p.get("nombreCourses", ""), "victoires": p.get("nombreVictoires", ""), "places": p.get("nombrePlaces", ""),
            "gains_carriere": gains.get("gainsCarriere", ""), "gains_annee": gains.get("gainsAnneeEnCours", ""),
            "cote_matin": (p.get("dernierRapportReference") or {}).get("rapport", ""),
            "cote_finale": (p.get("dernierRapportDirect") or {}).get("rapport", ""),
            "arrivee": arrivee.get(p.get("numPmu"), "")})
    vus = set()
    for pari in rapports or []:
        if pari.get("typePari") not in ("TIERCE", "QUINTE_PLUS"):
            continue
        for r in pari.get("rapports", []):
            ligne = {**cle, "pari": pari["typePari"], "libelle": r.get("libelle", ""), "combinaison": r.get("combinaison", ""),
                     "euros_pour_1": r.get("dividendePourUnEuro", 0) / 100, "gagnants": r.get("nombreGagnants", "")}
            if tuple(ligne.values()) not in vus:
                vus.add(tuple(ligne.values()))
                lignes["rapports"].append(ligne)
    return lignes


def charger(nom: str) -> list:
    f = DATA / f"{nom}.csv"
    if not f.exists():
        return []
    with f.open(encoding="utf-8", newline="") as h:
        return list(csv.DictReader(h, delimiter=";"))


def enregistrer(tables: dict) -> None:
    DATA.mkdir(exist_ok=True)
    for nom, colonnes in TABLES.items():
        with (DATA / f"{nom}.csv").open("w", encoding="utf-8", newline="") as h:
            w = csv.DictWriter(h, colonnes, delimiter=";", lineterminator="\n")
            w.writeheader()
            w.writerows(sorted(tables[nom], key=lambda l: str(l["date"])))


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--annees", type=int, default=3)
    a.add_argument("--pause", type=float, default=0.4)
    args = a.parse_args()
    tables = {nom: charger(nom) for nom in TABLES}
    faits = {l["date"] for l in tables["courses"]}
    jour = dt.date.today() - dt.timedelta(days=365 * args.annees)
    echecs, suite, nouveaux, debut = [], 0, 0, time.time()
    while jour < dt.date.today() and time.time() - debut < 80 * 60:
        date, code, jour = jour.isoformat(), jour.strftime("%d%m%Y"), jour + dt.timedelta(days=1)
        if date in faits:
            continue
        try:
            programme = lire(code)
            trouve = programme and quinte(programme)
            if not trouve:
                echecs.append(f"{date} : {'pas de quinté' if programme else 'programme absent'}")
                continue
            reunion, course = trouve
            if not course.get("ordreArrivee"):
                echecs.append(f"{date} : arrivée absente")
                continue
            chemin = f"{code}/R{course['numReunion']}/C{course['numOrdre']}"
            participants = lire(chemin + "/participants")
            if not participants:
                echecs.append(f"{date} : partants absents")
                continue
            for nom, lignes in extraire(date, reunion, course, participants, lire(chemin + "/rapports-definitifs")).items():
                tables[nom] += lignes
            suite, nouveaux = 0, nouveaux + 1
            if nouveaux % 50 == 0:
                enregistrer(tables)
                print(date, nouveaux, "courses", flush=True)
        except (OSError, ValueError, KeyError) as e:
            echecs.append(f"{date} : {type(e).__name__} {e}")
            suite += 1
            if suite >= 15:
                print("Trop d'erreurs de suite : arrêt.", e)
                break
        finally:
            time.sleep(args.pause)
    enregistrer(tables)
    (DATA / "journal.txt").write_text("\n".join(echecs) + "\n", encoding="utf-8")
    print(f"{nouveaux} courses ajoutées, {len(tables['courses'])} au total, {len(echecs)} jours sans course enregistrée")
    if not tables["courses"]:
        raise SystemExit("Aucune course collectée : voir data/journal.txt")


if __name__ == "__main__":
    main()
