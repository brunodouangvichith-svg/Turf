"""Contrôle de fuite, à partir du 25/12/2026 : les données relevées après une course contiennent-elles son résultat ?

Plusieurs fois avant le départ (le dernier relevé est gardé), les partants du Quinté du jour sont enregistrés AVANT le départ (data/avant_course/).
Ils sont ensuite comparés à data/partants.csv, relevé après la course -> data/verification.md.
"""
import datetime as dt
import json
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import collecte as c

DOSSIER = c.DATA / "avant_course"
DEBUT, FIN = "2026-12-25", "2027-12-31"
# Ne doivent pas changer entre avant et après ; les cotes, elles, bougent jusqu'au départ.
STABLES = "musique courses victoires places gains_carriere gains_annee valeur poids deferre".split()
COTES = ["cote_matin", "cote_finale"]


def relever() -> None:
    jour = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    date = jour.isoformat()
    fichier = DOSSIER / f"{date}.json"
    if not DEBUT <= date <= FIN:
        return
    code = jour.strftime("%d%m%Y")
    programme = c.lire(code)
    trouve = programme and c.quinte(programme)
    if not trouve:
        print(date, ": pas de quinté")
        return
    reunion, course = trouve
    depart = course.get("heureDepart", 0) / 1000
    if course.get("ordreArrivee") or time.time() >= depart - 120:
        print(date, ": course déjà partie, pas de relevé avant course")
        return
    participants = c.lire(f"{code}/R{course['numReunion']}/C{course['numOrdre']}/participants")
    if not participants:
        print(date, ": partants absents")
        return
    DOSSIER.mkdir(parents=True, exist_ok=True)
    lignes = c.extraire(date, reunion, course, participants, [])["partants"]
    fichier.write_text(json.dumps({"releve": int(time.time()), "depart": int(depart), "partants": lignes},
                                  ensure_ascii=False), encoding="utf-8")
    print(date, ":", len(lignes), "partants relevés", int((depart - time.time()) / 60), "min avant le départ")


def comparer(avant: list, apres: list) -> dict:
    """{champ: nombre de partants dont la valeur a changé} ; ne compte que les chevaux présents des deux côtés."""
    par_num = {str(l["num"]): l for l in apres}
    ecarts, n = {k: 0 for k in STABLES + COTES}, 0
    for a in avant:
        b = par_num.get(str(a["num"]))
        if b is None:
            continue
        n += 1
        for k in ecarts:
            ecarts[k] += str(a[k]) != str(b[k])
    return {"partants": n, "ecarts": ecarts}


def rapport() -> None:
    if not DOSSIER.exists():
        return
    apres = c.charger("partants")
    lignes, total, n = [], {k: 0 for k in STABLES + COTES}, 0
    for f in sorted(DOSSIER.glob("*.json")):
        avant = json.loads(f.read_text(encoding="utf-8"))["partants"]
        r = comparer(avant, [l for l in apres if l["date"] == f.stem])
        if not r["partants"]:
            lignes.append(f"| {f.stem} | en attente du relevé après course | |")
            continue
        n += r["partants"]
        for k, v in r["ecarts"].items():
            total[k] += v
        changes = ", ".join(f"{k} ({v})" for k, v in r["ecarts"].items() if v and k in STABLES) or "aucun"
        lignes.append(f"| {f.stem} | {r['partants']} | {changes} |")
    texte = ["# Contrôle avant / après course", "", "| Date | Partants comparés | Champs modifiés (nombre de chevaux) |",
             "|---|---|---|", *lignes, ""]
    if n:
        texte += [f"Sur {n} partants :", ""] + [f"- {k} : {v} changement(s)" for k, v in total.items()]
    (c.DATA / "verification.md").write_text("\n".join(texte) + "\n", encoding="utf-8")


if __name__ == "__main__":
    try:
        relever()
    finally:
        rapport()
