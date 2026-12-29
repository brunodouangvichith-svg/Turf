"""Essai à blanc, du 29/12/2026 au 28/02/2027 : décider la mise de Kelly avec la cote relevée quelques minutes avant le départ.

Règle fixée d'avance : mise au tiers, dès que l'avantage dépasse 0 (l'avantage est noté, pour juger ensuite
des seuils de 5 % ou 10 %). Aucun pari n'est passé. Le gain est compté à la cote finale, celle que verse le PMU.
-> data/essai_derniere_cote.json (journal) et data/essai_derniere_cote.md (bilan).
"""
import datetime as dt
import json
import sys
import time
from zoneinfo import ZoneInfo

import collecte as c
import reseau as r

DEBUT, FIN = "2026-12-29", "2027-02-28"
JOURNAL = c.DATA / "essai_derniere_cote.json"
AVANT = 6 * 60          # relevé des cotes, en secondes avant le départ
ATTENTE_MAX = 5 * 3600  # au-delà, un lancement plus tardif de la journée s'en chargera


def lire_journal() -> list:
    return json.loads(JOURNAL.read_text(encoding="utf-8")) if JOURNAL.exists() else []


def completer(journal: list) -> None:
    """Résultat et cote finale des courses notées, une fois collectées (le lendemain)."""
    arrivees = {x["date"]: x["arrivee"] for x in c.charger("courses") if x["arrivee"]}
    finales = {(p["date"], str(p["num"])): r.nombre(p["cote_finale"], 0) for p in c.charger("partants")}
    for e in journal:
        if "gagne" in e or e["date"] not in arrivees:
            continue
        if not e["pari"]:
            e["gagne"] = None
            continue
        finale = finales.get((e["date"], str(e["pari"]["num"])), 0)
        if finale:
            e["gagne"] = arrivees[e["date"]].split("-")[0] == str(e["pari"]["num"])
            e["cote_finale"] = finale


def bilan(journal: list) -> str:
    lignes = ["# Essai à blanc : mise décidée à la dernière cote", "",
              f"Du {DEBUT} au {FIN}. Courses relevées : {len(journal)}.", "",
              "| Avantage minimal | Paris jugés | Gagnés | Rendu pour 1 € | Capital de 100 € |", "|---|---|---|---|---|"]
    for seuil in (0, 0.05, 0.10):
        capital, n, g, rendu = 100.0, 0, 0, 0.0
        for e in journal:
            p = e["pari"]
            if not p or e.get("gagne") is None or p["avantage"] <= seuil:
                continue
            n += 1
            somme = capital * p["part"]
            if e["gagne"]:
                g += 1
                rendu += e["cote_finale"]
                capital += somme * (e["cote_finale"] - 1)
            else:
                capital -= somme
        lignes.append(f"| {seuil:.0%} | {n} | {g} | {f'{rendu / n:.2f} €' if n else '-'} | {capital:.1f} € |")
    return "\n".join(lignes) + "\n"


def ecrire(journal: list) -> None:
    JOURNAL.write_text(json.dumps(journal, ensure_ascii=False, indent=1), encoding="utf-8")
    JOURNAL.with_suffix(".md").write_text(bilan(journal), encoding="utf-8")


def quinte_du_jour(jour):
    programme = c.lire(jour.strftime("%d%m%Y"))
    trouve = programme and c.quinte(programme)
    if not trouve or trouve[1].get("ordreArrivee") or time.time() >= trouve[1].get("heureDepart", 0) / 1000 - 120:
        return None
    return trouve


def modele(date: str):
    """Réseaux et poids du mélange, appris sur le passé avec les cotes FINALES (les plus proches du départ)."""
    partants = c.charger("partants")
    passees = r.preparer([x for x in c.charger("courses") if x["date"] < date], partants, exclus={"cote_matin"})
    finales = {(p["date"], int(p["num"])): r.nombre(p["cote_finale"], 0) for p in partants if p["statut"] == "PARTANT"}
    predites, publics, jugees = [], [], []
    for debut in range(len(passees) // 2, len(passees), 92):
        reseaux = [r.apprendre(passees[:debut], g, ordre=True) for g in range(5)]
        for x in passees[debut:debut + 92]:
            predites.append(r.proba(sum(r.scores(m, x[2]) for m in reseaux) / 5))
            publics.append(r.public([finales.get((x[0], n)) or 999 for n in x[1]]))
            jugees.append(x)
    return [r.apprendre(passees, g, ordre=True) for g in range(5)], r.ajuster(predites, publics, jugees)


def main(essai: bool = False) -> None:
    journal = lire_journal()
    completer(journal)
    ecrire_apres = not essai
    jour = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    date = jour.isoformat()
    trouve = DEBUT <= date <= FIN and not any(e["date"] == date for e in journal) and quinte_du_jour(jour)
    depart = trouve and trouve[1]["heureDepart"] / 1000
    if not trouve or (depart - time.time() > ATTENTE_MAX and not essai):
        print(date, ": rien à relever maintenant")
        if ecrire_apres:
            ecrire(journal)
        return
    reseaux, poids = modele(date)
    if not essai:
        time.sleep(max(0, depart - AVANT - time.time()))
    trouve = quinte_du_jour(jour)  # l'heure de départ a pu changer
    if not trouve:
        print(date, ": course déjà partie, journée non relevée")
        return
    reunion, course = trouve
    participants = c.lire(f"{jour.strftime('%d%m%Y')}/R{course['numReunion']}/C{course['numOrdre']}/participants")
    if not participants:
        print(date, ": partants absents")
        return
    du_jour = c.extraire(date, reunion, course, participants, [])
    courses = [x for x in c.charger("courses") if x["date"] < date] + du_jour["courses"]
    partants = [x for x in c.charger("partants") if x["date"] < date] + du_jour["partants"]
    x = r.preparer(courses, partants, a_venir=date, exclus={"cote_matin"})[-1]
    directes = {int(p["num"]): r.nombre(p["cote_finale"], 0) for p in du_jour["partants"]}
    cotes = [directes.get(n) or 999 for n in x[1]]
    x = (*x[:4], cotes)
    p = r.proba_melange(reseaux, poids, x) if x[0] == date else None
    if p is None:
        print(date, ": cotes ou partants insuffisants")
        return
    minutes = int((course["heureDepart"] / 1000 - time.time()) / 60)
    pari = r.mise_kelly(p, x[1], cotes)
    print(date, f"{minutes} min avant le départ, poids {poids.round(2)} :", pari or "aucun pari")
    if ecrire_apres:
        journal.append({"date": date, "minutes_avant": minutes, "pari": pari})
        ecrire(journal)


if __name__ == "__main__":
    main("--essai" in sys.argv)
