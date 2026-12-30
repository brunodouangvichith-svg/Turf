"""Classement réseau de neurones + cotes pour le prochain Quinté+ -> data/turf.json (onglet Turf de l'application).

Prend le Quinté du jour s'il n'est pas parti, sinon celui du lendemain (un push de ce fichier relance le calcul). Le réseau apprend l'ordre d'arrivée
sur tout l'historique, puis classe les partants. Le bilan affiché vient du test fait par reseau.py.
"""
import datetime as dt
import json
import re
import time
from collections import Counter
from zoneinfo import ZoneInfo

import agent_g2 as ag
import collecte as c
import meteo as m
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


def bilan_quinte(historique: list, champ: str, nom: str, associe: str) -> dict:
    """Courses, victoires et places dans les 5 d'un jockey ou d'un entraîneur sur les Quinté de l'historique."""
    lignes = [x for x in historique if x[champ] == nom and x["statut"] == "PARTANT"] if nom else []
    places = [str(x["arrivee"]) for x in lignes]
    proches = Counter(x[associe] for x in lignes if x[associe])
    return {"nom": nom, "courses": len(lignes), "victoires": places.count("1"),
            "top5": sum(a in ("1", "2", "3", "4", "5") for a in places), "avec": [n for n, _ in proches.most_common(3)]}


def pluvieux(ciel: str) -> bool:
    return any(mot in ciel.lower() for mot in ("pluie", "pluvi", "averse", "ondée", "orage", "bruine", "neige"))


def conditions(nom: str, historique: list, courses: dict, meteos: dict, du_jour: dict, temps: dict) -> list:
    """Arrivées dans les 5 d'un cheval, en Quinté, dans des conditions proches de celles du jour.

    « chance » est une estimation prudente : avec peu de courses elle reste proche du hasard (5 / partants),
    qui compte pour 4 courses fictives. Elle n'a pas été testée comme prévision."""
    passees = [(courses.get((x["date"], x["reunion"], x["course"])), str(x["arrivee"]))
               for x in historique if x["nom"] == nom and x["statut"] == "PARTANT"]
    passees = [(k, a, meteos.get(k["date"])) for k, a in passees if k]
    distance = int(du_jour["distance"])
    criteres = [("Tous ses Quinté", lambda k, t: True),
                (f"À {du_jour['hippodrome'].title()}", lambda k, t: k["hippodrome"] == du_jour["hippodrome"]),
                (f"Même spécialité, {distance - 200} à {distance + 200} m",
                 lambda k, t: k["specialite"] == du_jour["specialite"] and abs(int(k["distance"]) - distance) <= 200)]
    if du_jour.get("terrain"):
        criteres.append((f"Terrain {du_jour['terrain'].lower()}", lambda k, t: k["terrain"] == du_jour["terrain"]))
    if temps.get("temperature") is not None:
        degres, pluie = float(temps["temperature"]), pluvieux(temps.get("ciel", ""))
        criteres.append((f"{'Pluie' if pluie else 'Sans pluie'}, {degres - 5:.0f} à {degres + 5:.0f} °C",
                         lambda k, t: bool(t) and t["temperature"] != "" and abs(float(t["temperature"]) - degres) <= 5
                         and pluvieux(t["ciel"]) == pluie))
    hasard = 5 / max(int(du_jour["partants"]), 5)
    sortie = []
    for libelle, garde in criteres:
        places = [a for k, a, t in passees if garde(k, t)]
        top5 = sum(a in ("1", "2", "3", "4", "5") for a in places)
        sortie.append({"libelle": libelle, "courses": len(places), "dans5": top5,
                       "chance": round(100 * (top5 + 4 * hasard) / (len(places) + 4)) if places else None})
    return sortie


def fiche(p: dict, historique: list) -> dict:
    """Ce que le PMU et l'historique disent d'un partant. Gains du PMU en centimes. Aucune donnée sur les blessures."""
    recentes = re.findall(r"([0-9DATR])[a-z]", re.sub(r"\(\d+\)", "", p["musique"] or ""))[:10]
    euros = lambda v: round(float(v) / 100) if v not in ("", None) else None
    return {"age": p["age"], "sexe": p["sexe"], "courses": p["courses"], "victoires": p["victoires"], "places": p["places"],
            "gains_carriere": euros(p["gains_carriere"]), "gains_annee": euros(p["gains_annee"]), "musique": p["musique"],
            "incidents": {"disqualifications": recentes.count("D"), "arrets": recentes.count("A"), "chutes": recentes.count("T"),
                          "sur": len(recentes)},
            "deferre": p["deferre"],
            "jockey": bilan_quinte(historique, "jockey", p["jockey"], "entraineur"),
            "entraineur": bilan_quinte(historique, "entraineur", p["entraineur"], "jockey")}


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
    preparees = r.preparer(courses, partants, a_venir=date, exclus={"cote_matin"})
    if not preparees or preparees[-1][0] != date:
        print(date, ": pas assez de partants")
        return
    modeles = [r.apprendre(preparees[:-1], g, ordre=True) for g in range(5)]
    poids = r.poids_melange(preparees[:-1])
    print("Poids du mélange (réseau, cotes) :", poids.round(2))
    chevaux = {int(p["num"]): p for p in du_jour["partants"] if p["statut"] == "PARTANT"}
    classement = [{"num": n, "nom": chevaux[n]["nom"], "cote": chevaux[n]["cote_matin"]}
                  for n in r.choix_melange(modeles, poids, preparees[-1], r.musiques(du_jour["partants"]),
                                            r.carrieres(du_jour["partants"]))]
    # L'agent apprend d'abord des courses courues depuis son dernier passage.
    try:
        etat = json.loads((c.DATA / "turf.json").read_text(encoding="utf-8"))["agent_g2"]
    except (OSError, KeyError, ValueError):
        etat = ag.depart("2026-12-28")
    if etat.get("base") != r.PARTS_G2:  # BrunoD a changé les parts : l'agent repart de ses nouveaux chiffres.
        etat = ag.depart("2026-12-28")
    etat = ag.rejouer(etat, modeles, preparees[:-1], r.musiques(partants), r.carrieres(partants))
    print("Agent grille 2 :", etat)
    g2 = r.grille2(modeles, preparees[-1], r.musiques(du_jour["partants"]), r.carrieres(du_jour["partants"]),
                   etat["parts"])
    print("Grille 2 :", g2[:5] if g2 else "en attente des cotes")
    p = r.proba_melange(modeles, poids, preparees[-1])
    mise = None if p is None else r.mise_kelly(p, preparees[-1][1], preparees[-1][4])
    if mise:
        mise["nom"] = chevaux[mise["num"]]["nom"]
    print("Mise de Kelly à blanc :", mise or "aucune")
    ligne = du_jour["courses"][0]
    historique = [x for x in c.charger("partants") if x["date"] < date]
    reunion_meteo = reunion.get("meteo") or {}
    temps = {"ciel": reunion_meteo.get("nebulositeLibelleCourt", ""), "temperature": reunion_meteo.get("temperature")}
    passees = {(x["date"], x["reunion"], x["course"]): x for x in c.charger("courses") if x["date"] < date}
    meteos = m.charger()
    for h in classement:
        h["fiche"] = fiche(chevaux[h["num"]], historique)
        h["fiche"]["conditions"] = conditions(h["nom"], historique, passees, meteos, ligne, temps)
        h["fiche"]["hasard"] = round(500 / max(int(ligne["partants"]), 5))
    bilan = c.DATA / "bilan.json"
    sortie = {"course": {"date": date, "lieu": ligne["hippodrome"], "nom": ligne["libelle"]}, "classement": classement, "mise_kelly": mise, "grille2": g2[:5] if g2 else [], "agent_g2": etat,
              **(json.loads(bilan.read_text(encoding="utf-8")) if bilan.exists() else {})}
    meteo = reunion.get("meteo") or {}
    if meteo:
        sortie["course"]["meteo"] = {"ciel": meteo.get("nebulositeLibelleCourt", ""), "temperature": meteo.get("temperature"),
                                     "vent": meteo.get("forceVent"), "direction": meteo.get("directionVent", "")}
    # la dernière grille calculée avant le départ est gardée pour la comparaison avec l'arrivée
    (c.DATA / "pronos").mkdir(exist_ok=True)
    (c.DATA / "pronos" / f"{date}.json").write_text(
        json.dumps({"course": sortie["course"], "classement": classement, "mise_kelly": mise}, ensure_ascii=False), encoding="utf-8")
    faites = c.DATA / "comparaisons.json"
    if faites.exists():
        sortie["comparaisons"] = json.loads(faites.read_text(encoding="utf-8"))
    (c.DATA / "turf.json").write_text(json.dumps(sortie, ensure_ascii=False), encoding="utf-8")
    print(date, ligne["libelle"], [h["num"] for h in classement[:5]])


if __name__ == "__main__":
    main()
