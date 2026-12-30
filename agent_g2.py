"""Agent d'apprentissage de la grille 2 (demandé par BrunoD le 29/12/2026).

Après chaque Quinté où la grille 2 a au moins 3 bons numéros, il augmente un peu la part des critères qui
distinguaient les chevaux arrivés de ceux joués à tort, et baisse les autres. Ce n'est pas une IA de langage :
un calcul reproductible. L'état (parts, date, compteurs) est gardé dans data/turf.json.
"""
import numpy as np

import reseau as r

SEUIL = 3       # bons numéros sur 5 à partir desquels l'agent apprend
PAS = 0.05      # vitesse d'ajustement
PART_MIN = 0.2  # aucun critère ne disparaît (en %)


def depart(date: str) -> dict:
    return {"parts": dict(r.PARTS_G2), "base": dict(r.PARTS_G2), "jusqu_au": date, "courses": 0, "ajustements": 0}


def apprendre(parts: dict, termes: dict, nums: list, arrivee: list):
    """(nouvelles parts, bons numéros, ajusté ou non) après une course."""
    choix = r.classer(parts, termes, nums)[:5]
    bons = len(set(choix) & set(arrivee[:5]))
    faux = [nums.index(n) for n in choix if n not in arrivee[:5]]
    vrais = [nums.index(n) for n in arrivee[:5] if n in nums]
    if bons < SEUIL or not faux or not vrais:
        return parts, bons, False
    neuf = {k: v * np.exp(PAS * np.clip(termes[k][vrais].mean() - termes[k][faux].mean(), -1, 1))
            for k, v in parts.items()}
    total = sum(neuf.values())
    neuf = {k: max(100 * v / total, PART_MIN) for k, v in neuf.items()}
    total = sum(neuf.values())
    return {k: round(float(100 * v / total), 3) for k, v in neuf.items()}, bons, True


def rejouer(etat: dict, modeles, courses: list, connues: dict, gains: dict) -> dict:
    """Apprend des courses courues après etat["jusqu_au"], une par une, dans l'ordre."""
    for x in courses:
        if x[0] <= etat["jusqu_au"] or len(x[3]) < 5:
            continue
        termes = r.termes_g2(modeles, x, connues, gains)
        if termes is None:
            continue
        parts, _, ajuste = apprendre(etat["parts"], termes, x[1], x[3])
        etat = {"parts": parts, "base": etat.get("base"), "jusqu_au": x[0], "courses": etat["courses"] + 1,
                "ajustements": etat["ajustements"] + ajuste}
    return etat
