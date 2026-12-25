"""Classement du réseau de neurones pour le prochain Quinté+ -> data/turf.json (onglet Turf de l'application).

Prend le Quinté du jour s'il n'est pas parti, sinon celui du lendemain (un push de ce fichier relance le calcul). Le réseau apprend l'ordre d'arrivée
sur tout l'historique, puis classe les partants. Le bilan affiché vient du test fait par reseau.py.
"""
import datetime as dt
import json
import time
from zoneinfo import ZoneInfo

import collecte as c
import reseau as r


def prochain():
    """(date, réunion, course) du prochain Quinté pas encore parti, ou None."""
    jour = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    for d in (jour, jour + dt.timedelta(days=1)):
        programme = c.lire(d.strftime("%d%m%Y"))
        trouve = programme and c.quinte(programme)
        if trouve and not trouve[1].get("ordreArrivee") and time.time() < trouve[1].get("heureDepart", 0) / 1000:
            return d, trouve[0], trouve[1]
    return None


def main() -> None:
    trouve = prochain()
    if not trouve:
        print("Pas de Quinté à venir")
        return
    jour, reunion, course = trouve
    date = jour.isoformat()
    participants = c.lire(f"{jour.strftime('%d%m%Y')}/R{course['numReunion']}/C{course['numOrdre']}/participants")
    if not participants:
        print(date, ": partants absents")
        return
    du_jour = c.extraire(date, reunion, course, participants, [])
    courses = [x for x in c.charger("courses") if x["date"] < date] + du_jour["courses"]
    partants = [x for x in c.charger("partants") if x["date"] < date] + du_jour["partants"]
    preparees = r.preparer(courses, partants, a_venir=date)
    if not preparees or preparees[-1][0] != date:
        print(date, ": pas assez de partants")
        return
    modeles = [r.apprendre(preparees[:-1], g, ordre=True) for g in range(5)]
    chevaux = {int(p["num"]): p for p in du_jour["partants"] if p["statut"] == "PARTANT"}
    classement = [{"num": n, "nom": chevaux[n]["nom"], "cote": chevaux[n]["cote_matin"]}
                  for n in r.choix(modeles, preparees[-1])]
    ligne = du_jour["courses"][0]
    bilan = c.DATA / "bilan.json"
    sortie = {"course": {"date": date, "lieu": ligne["hippodrome"], "nom": ligne["libelle"]}, "classement": classement,
              **(json.loads(bilan.read_text(encoding="utf-8")) if bilan.exists() else {})}
    meteo = reunion.get("meteo") or {}
    if meteo:
        sortie["course"]["meteo"] = {"ciel": meteo.get("nebulositeLibelleCourt", ""), "temperature": meteo.get("temperature"),
                                     "vent": meteo.get("forceVent"), "direction": meteo.get("directionVent", "")}
    # la dernière grille calculée avant le départ est gardée pour la comparaison avec l'arrivée
    (c.DATA / "pronos").mkdir(exist_ok=True)
    (c.DATA / "pronos" / f"{date}.json").write_text(
        json.dumps({"course": sortie["course"], "classement": classement}, ensure_ascii=False), encoding="utf-8")
    faites = c.DATA / "comparaisons.json"
    if faites.exists():
        sortie["comparaisons"] = json.loads(faites.read_text(encoding="utf-8"))
    (c.DATA / "turf.json").write_text(json.dumps(sortie, ensure_ascii=False), encoding="utf-8")
    print(date, ligne["libelle"], [h["num"] for h in classement[:5]])


if __name__ == "__main__":
    main()
