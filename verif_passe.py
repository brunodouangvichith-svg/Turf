"""Test rétrospectif sur les 2 dernières semaines : la musique enregistrée contient-elle la course elle-même ?

Si les données d'une course incluaient son résultat, la première place citée par la musique
serait presque toujours la place obtenue dans cette course. Sinon l'accord reste dû au hasard (~10 à 20 %).
"""
import datetime as dt
import re

import collecte as c


def derniere_place(musique: str) -> str:
    """« (26) 3p5p » -> « 3 » ; « Da2a » -> « D » ; « » si le cheval n'a jamais couru."""
    m = re.match(r"\s*([0-9DATR])[a-z]", re.sub(r"\(\d+\)", "", musique or ""))
    return m[1] if m else ""


def tester(partants: list, depuis: str) -> tuple[int, int]:
    """(accords, partants testés) parmi les chevaux classés 1 à 9."""
    testes = [p for p in partants if p["date"] >= depuis and str(p["arrivee"]) in "123456789" and p["arrivee"]
              and derniere_place(p["musique"])]
    return sum(derniere_place(p["musique"]) == str(p["arrivee"]) for p in testes), len(testes)


if __name__ == "__main__":
    partants = c.charger("partants")
    if not partants:
        raise SystemExit("Pas encore de données.")
    fin = dt.date.fromisoformat(max(p["date"] for p in partants))
    depuis = (fin - dt.timedelta(days=13)).isoformat()
    accords, n = tester(partants, depuis)
    part = accords / n if n else 0
    verdict = "fuite probable" if part > 0.5 else "pas de fuite détectée dans la musique"
    texte = (f"# Test sur 2 semaines passées\n\nDu {depuis} au {fin} : {accords} accords sur {n} partants classés "
             f"({part:.0%}) : {verdict}.\n")
    (c.DATA / "verification_passe.md").write_text(texte, encoding="utf-8")
    print(texte)
