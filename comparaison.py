"""Compare chaque grille d'avant-course (data/pronos/) à l'arrivée officielle du Quinté+.

Écrit data/comparaisons.json (la plus récente d'abord) et le recopie dans data/turf.json pour l'application.
Relancé à la main par un commit si la tâche planifiée de GitHub tarde.
"""
import datetime as dt
import json

import collecte as c
import reseau as r


def comparer(date: str, prono: dict):
    """La comparaison du jour, ou None tant que l'arrivée ou les rapports ne sont pas connus."""
    jour = dt.date.fromisoformat(date).strftime("%d%m%Y")
    programme = c.lire(jour)
    trouve = programme and c.quinte(programme)
    if not trouve or not trouve[1].get("ordreArrivee"):
        return None
    course = trouve[1]
    places = c.places(course["ordreArrivee"])
    arrivee = sorted(places, key=places.get)[:5]
    base = f"{jour}/R{course['numReunion']}/C{course['numOrdre']}"
    participants = c.lire(f"{base}/participants") or {}
    lignes = c.extraire(date, trouve[0], course, participants, c.lire(f"{base}/rapports-definitifs") or [])
    rapports = {x["libelle"]: x["euros_pour_1"] for x in lignes["rapports"]}
    if len(arrivee) < 5 or not rapports:
        return None
    noms = {int(p["num"]): p["nom"] for p in lignes["partants"]}
    rang = [h["num"] for h in prono["classement"]]
    grille = rang[:5]
    tierce = "dans l'ordre" if rang[:3] == arrivee[:3] else "dans le désordre" if set(rang[:3]) == set(arrivee[:3]) else ""
    cotes = {int(p["num"]): r.nombre(p.get("cote_matin")) for p in lignes["partants"] if p.get("statut") == "PARTANT"}
    favoris = sorted((n for n in cotes if cotes[n] == cotes[n]), key=cotes.get)[:5]
    return {"favoris": len(set(favoris) & set(arrivee)) if len(favoris) == 5 else None,
            "date": date, "lieu": prono["course"]["lieu"], "nom": prono["course"]["nom"], "grille": grille,
            "arrivee": [{"num": n, "nom": noms.get(n, ""), "choix": rang.index(n) + 1 if n in rang else 0} for n in arrivee],
            "bons": len(set(grille) & set(arrivee)), "tierce": tierce,
            "gain": round(r.gain_course(rang, arrivee, rapports), 2), "mise": 3}


def main() -> None:
    fichier = c.DATA / "comparaisons.json"
    faites = json.loads(fichier.read_text(encoding="utf-8")) if fichier.exists() else []
    connues = {x["date"] for x in faites}
    nouvelles = 0
    for prono in sorted((c.DATA / "pronos").glob("*.json")):
        if prono.stem in connues:
            continue
        x = comparer(prono.stem, json.loads(prono.read_text(encoding="utf-8")))
        if x:
            faites.append(x)
            nouvelles += 1
            print(x["date"], "arrivée", [h["num"] for h in x["arrivee"]], "grille", x["grille"], x["bons"], "bons,", x["gain"], "€")
    if not nouvelles:
        print("Aucune nouvelle arrivée")
        return
    faites.sort(key=lambda x: x["date"], reverse=True)
    fichier.write_text(json.dumps(faites, ensure_ascii=False), encoding="utf-8")
    turf = c.DATA / "turf.json"
    sortie = json.loads(turf.read_text(encoding="utf-8"))
    sortie["comparaisons"] = faites[:60]
    turf.write_text(json.dumps(sortie, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
