"""Réseau de neurones du Quinté+ : seule méthode de pronostic du projet.

Il note chaque partant, les notes sont mises en concurrence au sein d'une course (softmax),
et il apprend à placer les 5 premiers en tête. Entraîné sur le passé, jugé sur les 12 derniers mois.
Classement publié (méthode de Benter) : un réseau qui ne voit pas la cote, puis mélangé à la cote du matin
avec deux poids appris sur des courses que le réseau n'avait pas vues. La cote finale n'est pas utilisée.
"""
import datetime as dt
import json
import re
from collections import defaultdict

import numpy as np

import collecte as c

# Champs à retirer si le contrôle avant/après course révèle qu'ils contiennent le résultat.
EXCLUS: set[str] = set()


def nombre(v, defaut=np.nan) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return defaut


def forme(musique: str) -> tuple[float, float, float]:
    """Sur les 5 dernières courses : place moyenne (0 ou incident = 11), part de podiums, part d'incidents."""
    r = re.findall(r"([0-9DATR])[a-z]", re.sub(r"\(\d+\)", "", musique or ""))[:5]
    if not r:
        return np.nan, np.nan, np.nan
    places = [int(x) if x.isdigit() and x != "0" else 11 for x in r]
    return float(np.mean(places)), sum(p <= 3 for p in places) / len(r), sum(not x.isdigit() for x in r) / len(r)


LETTRES = {"PLAT": "p", "ATTELE": "a", "MONTE": "m", "HAIE": "h", "STEEPLECHASE": "s", "STEEPLE": "s", "CROSS": "c"}


def forme_discipline(musique: str, course: dict) -> float:
    """Place moyenne sur les 5 dernières courses de la même discipline (lettre de la musique)."""
    texte = (course.get("specialite") or "") + " " + (course.get("discipline") or "")
    lettre = next((v for k, v in LETTRES.items() if k in texte.upper()), "")
    r = [x for x, d in re.findall(r"([0-9DATR])([a-z])", re.sub(r"\(\d+\)", "", musique or "")) if d == lettre][:5]
    return float(np.mean([int(x) if x.isdigit() and x != "0" else 11 for x in r])) if r else np.nan


def aptitude(vus: list, course: dict) -> list:
    """Dans les Quinté précédents du cheval : repos, et part de top 5 à distance proche et sur le même terrain."""
    repos = np.nan
    if vus:
        repos = np.log1p((dt.date.fromisoformat(course["date"]) - dt.date.fromisoformat(vus[-1][0])).days)
    part = lambda l: (sum(l) + 0.5) / (len(l) + 2) if l else np.nan
    distance, terrain = nombre(course.get("distance")), course.get("terrain") or ""
    return [repos, part([ok for _, d, _, ok in vus if abs(d - distance) <= 200]),
            part([ok for _, _, t, ok in vus if terrain and t == terrain])]


def preparer(courses: list, partants: list, a_venir: str = "", exclus: set = frozenset()) -> list:
    """Une entrée par course, dans l'ordre chronologique : (date, numéros, matrice, arrivée, cotes)."""
    par_date = defaultdict(list)
    for p in partants:
        if p["statut"] == "PARTANT":
            par_date[p["date"]].append(p)
    passe = {"jockey": defaultdict(lambda: [0, 0]), "entraineur": defaultdict(lambda: [0, 0])}
    chevaux_vus = defaultdict(list)  # nom -> [(date, distance, terrain, dans les 5)]
    sortie = []
    for course in sorted(courses, key=lambda x: x["date"]):
        chevaux = par_date.get(course["date"], [])
        arrivee = [int(n) for n in course["arrivee"].split("-") if n]
        if len(chevaux) < 8 or (len(arrivee) < 5 and course["date"] != a_venir):
            continue
        lignes = []
        for p in chevaux:
            f = {}
            f["age"] = nombre(p["age"])
            for k in ("corde", "poids", "valeur", "cote_matin"):
                f[k] = nombre(p[k])
            f["cote_matin"] = np.log(f["cote_matin"]) if f["cote_matin"] > 0 else np.nan
            f["male"], f["hongre"] = p["sexe"] == "MALES", p["sexe"] == "HONGRES"
            f["deferre"] = p["deferre"].startswith("DEFERRE")
            f["oeilleres"] = p["oeilleres"] not in ("", "SANS_OEILLERES")
            f["forme_place"], f["forme_podium"], f["forme_incident"] = forme(p["musique"])
            n = max(nombre(p["courses"], 0), 0)
            f["courses"] = np.log1p(n)
            f["victoires"] = nombre(p["victoires"], 0) / (n + 5)
            f["places"] = nombre(p["places"], 0) / (n + 5)
            f["gains_carriere"] = np.log1p(max(nombre(p["gains_carriere"], 0), 0) / max(n, 1))
            f["gains_annee"] = np.log1p(max(nombre(p["gains_annee"], 0), 0))
            for role in passe:  # réussite dans les Quinté PRÉCÉDENTS seulement
                places, total = passe[role][p[role]]
                f[role] = (places + 1.5) / (total + 5)
            f["forme_discipline"] = forme_discipline(p["musique"], course)
            f["repos"], f["apt_distance"], f["apt_terrain"] = aptitude(chevaux_vus[p["nom"]], course)
            lignes.append([np.nan if k in EXCLUS or k in exclus else float(v) for k, v in f.items()])
        x = np.array(lignes)
        # chaque critère est exprimé par rapport aux autres partants de la même course
        connu = ~np.isnan(x)
        n = np.maximum(connu.sum(0), 1)
        moyenne = np.where(connu, x, 0).sum(0) / n
        ecart = np.sqrt((np.where(connu, x - moyenne, 0) ** 2).sum(0) / n)
        z = np.where(connu, (x - moyenne) / np.where(ecart > 1e-9, ecart, 1), 0)
        nums = [int(p["num"]) for p in chevaux]
        cotes = [nombre(p["cote_matin"], 999) for p in chevaux]
        sortie.append((course["date"], nums, np.hstack([z, ~connu]), arrivee, cotes))
        for p in chevaux:  # après la course seulement
            chevaux_vus[p["nom"]].append((course["date"], nombre(course.get("distance")), course.get("terrain") or "",
                                          int(p["num"]) in arrivee[:5]))
            for role in passe:
                s = passe[role][p[role]]
                s[0] += int(p["num"]) in arrivee[:5]
                s[1] += 1
    return sortie


def scores(poids, x):
    W1, b1, w2 = poids
    return np.tanh(x @ W1 + b1) @ w2


def ecart(s: np.ndarray, nums: list, arrivee: list, ordre: bool) -> np.ndarray:
    """Gradient de la perte par rapport aux scores.

    ordre=False : les 5 premiers comptent à égalité. ordre=True : le réseau apprend le 1er,
    puis le 2e parmi les restants, jusqu'au 5e (modèle de Plackett-Luce).
    """
    def softmax(restants):
        p = np.where(restants, np.exp(s - s.max()), 0.0)
        return p / p.sum()

    restants = np.ones(len(nums), bool)
    if not ordre:
        cible = np.array([n in arrivee[:5] for n in nums], float)
        return softmax(restants) - cible / max(cible.sum(), 1)
    total, rangs = np.zeros(len(nums)), 0
    for n in arrivee[:5]:
        if n not in nums:
            continue
        i = nums.index(n)
        total += softmax(restants)
        total[i] -= 1
        restants[i] = False
        rangs += 1
    return total / max(rangs, 1)


def apprendre(courses: list, graine: int, epoques: int = 60, cache: int = 8, l2: float = 0.01, ordre: bool = False):
    rng = np.random.default_rng(graine)
    d = courses[0][2].shape[1]
    poids = [rng.normal(0, 0.1, (d, cache)), np.zeros(cache), rng.normal(0, 0.1, cache)]
    m, v, t = [np.zeros_like(p) for p in poids], [np.zeros_like(p) for p in poids], 0
    for _ in range(epoques):
        for i in rng.permutation(len(courses)):
            _, nums, x, arrivee, _ = courses[i]
            W1, b1, w2 = poids
            h = np.tanh(x @ W1 + b1)
            ds = ecart(h @ w2, nums, arrivee, ordre)
            dh = np.outer(ds, w2) * (1 - h ** 2)
            grads = [x.T @ dh + l2 * W1, dh.sum(0), h.T @ ds + l2 * w2]
            t += 1
            for k, g in enumerate(grads):
                m[k] = 0.9 * m[k] + 0.1 * g
                v[k] = 0.999 * v[k] + 0.001 * g ** 2
                poids[k] = poids[k] - 0.003 * (m[k] / (1 - 0.9 ** t)) / (np.sqrt(v[k] / (1 - 0.999 ** t)) + 1e-8)
    return poids


# Petit bonus demandé par BrunoD : un cheval bien classé récemment (musique sans « 0 ») remonte un peu.
POIDS_MUSIQUE = 0.07  # « forme récente » : 0,1 auparavant, un peu réduit à la demande de BrunoD (29/12/2026)


def bonus_musique(musique: str) -> float:
    """De 0 à 1 sur les 5 dernières courses : 1 pour une victoire, 1/9 pour une 9e place, 0 pour « 0 » ou incident."""
    r = re.findall(r"([0-9DATR])[a-z]", re.sub(r"\(\d+\)", "", musique or ""))[:5]
    return sum((10 - int(x)) / 9 for x in r if x in "123456789") / len(r) if r else 0.0


def musiques(partants: list) -> dict:
    return {(p["date"], int(p["num"])): p["musique"] for p in partants if p["statut"] == "PARTANT"}


def choix(modeles, course, connues: dict) -> list:
    """Les numéros du plus au moins probable : moyenne de plusieurs réseaux, plus le bonus de musique."""
    s = sum(scores(m, course[2]) for m in modeles) / len(modeles)
    s = s + POIDS_MUSIQUE * s.std() * np.array([bonus_musique(connues.get((course[0], n))) for n in course[1]])
    return [course[1][i] for i in np.argsort(-s)]


def proba(s: np.ndarray) -> np.ndarray:
    p = np.exp(s - s.max())
    return p / p.sum()


def public(cotes: list):
    """Probabilités des parieurs (1 / cote) ; None si moins de la moitié des cotes sont connues."""
    q = np.array([1 / k if 0 < k < 900 else np.nan for k in cotes])
    if np.isnan(q).mean() > 0.5:
        return None
    q = np.where(np.isnan(q), np.nanmin(q), q)
    return q / q.sum()


def ajuster(reseaux: list, publics: list, courses: list) -> np.ndarray:
    """Poids (réseau, public) qui donnent la plus forte probabilité aux vrais gagnants. Jamais négatifs."""
    def newton(colonnes):
        w = np.zeros(len(colonnes))
        for _ in range(50):
            g, H = np.zeros(len(w)), np.zeros((len(w), len(w)))
            for a, b, x in zip(reseaux, publics, courses):
                if b is None or x[3][0] not in x[1]:
                    continue
                F = np.log(np.c_[a, b])[:, colonnes]
                p = proba(F @ w)
                m = p @ F
                g += F[x[1].index(x[3][0])] - m
                H += (F * p[:, None]).T @ F - np.outer(m, m)
            w += np.linalg.solve(H + 1e-8 * np.eye(len(w)), g)
        return w

    w = newton([0, 1])
    if w[0] < 0:  # un réseau qui n'apporte rien pèse 0, il ne joue pas à l'envers
        return np.array([0.0, newton([1])[0]])
    return np.array([w[0], max(w[1], 0.0)])


def poids_melange(courses: list, bloc: int = 92) -> np.ndarray:
    """Walk-forward sur la seconde moitié de courses préparées SANS la cote, puis ajustement des deux poids."""
    predites, publics, jugees = [], [], []
    for debut in range(len(courses) // 2, len(courses), bloc):
        modeles = [apprendre(courses[:debut], g, ordre=True) for g in range(5)]
        for x in courses[debut:debut + bloc]:
            predites.append(proba(sum(scores(m, x[2]) for m in modeles) / 5))
            publics.append(public(x[4]))
            jugees.append(x)
    return ajuster(predites, publics, jugees)


# Kelly réduit au tiers (méthode de Benter). Mise à blanc : aucun pari n'est passé.
FRACTION_KELLY = 1 / 3


def proba_melange(modeles, w: np.ndarray, course):
    """Probabilités de victoire du mélange, sans le bonus de musique ; None sans les cotes."""
    pm, pub = proba(sum(scores(m, course[2]) for m in modeles) / len(modeles)), public(course[4])
    return None if pub is None else proba(w[0] * np.log(pm) + w[1] * np.log(pub))


def mise_kelly(p: np.ndarray, nums: list, cotes: list):
    """Le cheval au plus grand avantage (probabilité x cote - 1) et la part du capital ; None sans avantage.

    Un seul cheval par course, en Simple Gagnant : plus prudent que de répartir sur plusieurs."""
    paris = [(p[i] * k - 1, i) for i, k in enumerate(cotes) if 1 < k < 900]
    if not paris or max(paris)[0] <= 0:
        return None
    avantage, i = max(paris)
    return {"num": nums[i], "probabilite": round(float(p[i]), 3), "cote": cotes[i], "avantage": round(float(avantage), 3),
            "part": round(float(FRACTION_KELLY * avantage / (cotes[i] - 1)), 4)}


def simuler_kelly(tests: list, probas, finales: dict) -> dict:
    """Décision sur la cote du matin, paiement à la cote finale (celle que verse réellement le PMU)."""
    capital, joues, gagnes, mise, gain = 100.0, 0, 0, 0.0, 0.0
    for x in tests:
        p = probas(x)
        m = None if p is None else mise_kelly(p, x[1], x[4])
        finale = m and finales.get((x[0], m["num"]))
        if not finale:
            continue
        joues += 1
        somme = capital * m["part"]
        gagne = m["num"] == x[3][0]
        gagnes += gagne
        capital += somme * (finale - 1) if gagne else -somme
        mise += 1
        gain += finale if gagne else 0
    return {"courses": len(tests), "joues": joues, "gagnes": gagnes, "capital": capital, "mise": mise, "gain": gain}


# Réglages demandés par BrunoD (29/12/2026) : la cote du matin pèse un peu moins, les gains en carrière
# comptent directement dans le classement (les gains de l'année, seulement à travers le réseau).
PART_COTE = 0.8
POIDS_CARRIERE = 0.1


def carrieres(partants: list) -> dict:
    return {(p["date"], int(p["num"])): nombre(p["gains_carriere"], 0) for p in partants if p["statut"] == "PARTANT"}


def choix_melange(modeles, w: np.ndarray, course, connues: dict, gains: dict) -> list:
    """Classement réseau + cotes, avec les bonus de musique et de gains. Sans les cotes, le réseau seul."""
    pm, pub = proba(sum(scores(m, course[2]) for m in modeles) / len(modeles)), public(course[4])
    s = np.log(pm) if pub is None else w[0] * np.log(pm) + w[1] * np.log(pub)
    ecart = s.std()  # mesuré avant la réduction, pour que les bonus gardent leur taille
    if pub is not None:
        s = w[0] * np.log(pm) + PART_COTE * w[1] * np.log(pub)
    g = np.log1p([max(gains.get((course[0], n), 0), 0) for n in course[1]])
    g = (g - g.min()) / (g.max() - g.min()) if g.max() > g.min() else g * 0  # de 0 à 1 dans la course
    musique = np.array([bonus_musique(connues.get((course[0], n))) for n in course[1]])
    s = s + ecart * (POIDS_MUSIQUE * musique + POIDS_CARRIERE * g)
    return [course[1][i] for i in np.argsort(-s)]


# Grille 2 : parts réelles choisies par BrunoD (29/12/2026). Chaque critère est ramené à la même échelle dans la
# course (moyenne 0, écart 1), puis pondéré. Les colonnes sont celles de preparer(). Sans les cotes : pas de grille.
PARTS_G2 = {"cote": 87, "carriere": 3.5, "musique": 2, "cheval": 2, "hommes": 1.5, "entraineur": 1.5, "conditions": 1,
            "course": 0.8, "forme": 0.7}
# hommes = jockey ou driver ; conditions = aptitude à la distance et au terrain du jour.
GROUPES_G2 = {"cheval": (0, 5, 6, 7, 8, 12, 13, 14, 15, 16), "hommes": (17,), "entraineur": (18,),
              "conditions": (21, 22), "course": (1, 2, 3), "forme": (9, 10, 11, 19, 20)}


def reduit(v) -> np.ndarray:
    v = np.asarray(v, float)
    e = v.std()
    return (v - v.mean()) / e if e > 1e-9 else v * 0


def termes_g2(modeles, course, connues: dict, gains: dict):
    """Chaque critère ramené à la même échelle pour les partants ; None tant que les cotes ne sont pas connues."""
    pub = public(course[4])
    if pub is None:
        return None
    date, nums, x = course[0], course[1], course[2]
    termes = {"cote": np.log(pub), "carriere": np.log1p([max(gains.get((date, n), 0), 0) for n in nums]),
              "musique": [bonus_musique(connues.get((date, n))) for n in nums]}
    n = x.shape[1] // 2
    for nom, colonnes in GROUPES_G2.items():  # le réseau ne voit que les critères du groupe
        vu = np.zeros_like(x)
        for k in colonnes:
            vu[:, k], vu[:, n + k] = x[:, k], x[:, n + k]
        termes[nom] = sum(scores(m, vu) for m in modeles) / len(modeles)
    return {k: reduit(v) for k, v in termes.items()}


def classer(parts: dict, termes: dict, nums: list) -> list:
    s = sum(part * termes[nom] for nom, part in parts.items())
    return [nums[i] for i in np.argsort(-s)]


def grille2(modeles, course, connues: dict, gains: dict, parts: dict = None) -> list:
    """Le classement de la grille 2, ou None tant que les cotes du matin ne sont pas connues."""
    termes = termes_g2(modeles, course, connues, gains)
    return None if termes is None else classer(parts or PARTS_G2, termes, course[1])


def gain_course(s: list, arrivee: list, r: dict) -> float:
    """Ce qu'auraient rapporté un Tiercé à 1 € et un Quinté+ à 2 € joués dans l'ordre du classement s."""
    gain = 0.0
    if s[:3] == arrivee[:3]:
        gain += r.get("Tiercé Ordre", 0)
    elif set(s[:3]) == set(arrivee[:3]):
        gain += r.get("Tiercé Désordre", 0)
    if s[:5] == arrivee[:5]:
        gain += 2 * r.get("Quinté+ Ordre", 0)
    elif set(s[:5]) == set(arrivee[:5]):
        gain += 2 * r.get("Quinté+ Désordre", 0)
    elif len(set(s[:5]) & set(arrivee[:4])) == 4:
        gain += 2 * r.get("Bonus 4sur5", 0)
    elif set(arrivee[:3]) <= set(s[:5]):
        gain += 2 * r.get("Bonus 3", 0)
    return gain


def evaluer(tests: list, selection, rapports: dict) -> dict:
    """Bons dans les 5, gagnant trouvé, et bilan d'un Tiercé à 1 € et d'un Quinté+ à 2 € par course."""
    bons, gagnant, mise, gain = [], 0, 0.0, 0.0
    for course in tests:
        date, _, _, arrivee, _ = course
        s = selection(course)
        bons.append(len(set(s[:5]) & set(arrivee[:5])))
        gagnant += s[0] == arrivee[0]
        r = rapports.get(date, {})
        if not r:
            continue
        mise += 3
        gain += gain_course(s, arrivee, r)
    return {"bons": float(np.mean(bons)), "gagnant": gagnant / len(tests), "mise": mise, "gain": gain}


def main() -> None:
    partants = c.charger("partants")
    courses = preparer(c.charger("courses"), partants)
    connues = musiques(partants)
    if len(courses) < 200:
        raise SystemExit(f"Trop peu de courses exploitables : {len(courses)}")
    limite = (dt.date.fromisoformat(courses[-1][0]) - dt.timedelta(days=365)).isoformat()
    train = [x for x in courses if x[0] <= limite]
    tests = [x for x in courses if x[0] > limite]
    rapports = defaultdict(dict)
    for r in c.charger("rapports"):
        rapports[r["date"]][r["libelle"]] = float(r["euros_pour_1"])
    modeles = [apprendre(train, g) for g in range(5)]
    modeles_ordre = [apprendre(train, g, ordre=True) for g in range(5)]
    resultats = {
        "Réseau de neurones": evaluer(tests, lambda x: choix(modeles, x, connues), rapports),
        "Réseau, ordre d'arrivée": evaluer(tests, lambda x: choix(modeles_ordre, x, connues), rapports),
        "Repère : 5 favoris du matin": evaluer(tests, lambda x: [n for _, n in sorted(zip(x[4], x[1]))], rapports),
    }
    sans = preparer(c.charger("courses"), partants, exclus={"cote_matin"})
    w = poids_melange(sans[:len(train)])
    modeles_sans = [apprendre(sans[:len(train)], g, ordre=True) for g in range(5)]
    par_date = {x[0]: x for x in sans}
    gains = carrieres(partants)
    melange = lambda x: choix_melange(modeles_sans, w, par_date[x[0]], connues, gains)
    resultats["Mélange réseau + cotes"] = evaluer(tests, melange, rapports)
    resultats["Grille 2 (parts choisies)"] = evaluer(tests, lambda x: grille2(modeles_sans, par_date[x[0]], connues, gains)
                                             or melange(x), rapports)
    finales = {(p["date"], int(p["num"])): nombre(p["cote_finale"], 0) for p in partants if p["statut"] == "PARTANT"}
    k = simuler_kelly(tests, lambda x: proba_melange(modeles_sans, w, par_date[x[0]]), finales)
    hasard = float(np.mean([25 / len(x[1]) for x in tests]))
    lignes = ["# Réseau de neurones : test sur 12 mois jamais vus", "",
              f"Entraînement : {len(train)} courses. Test : {len(tests)} courses après le {limite}. "
              f"Au hasard : {hasard:.2f} bons sur 5.", "",
              "| Méthode | Bons sur 5 | Gagnant trouvé | Misé | Gagné |", "|---|---|---|---|---|"]
    lignes[3:3] = ["", f"Poids du mélange : réseau {w[0]:.2f}, cotes {w[1]:.2f}."]
    lignes += [f"| {nom} | {r['bons']:.2f} | {r['gagnant']:.0%} | {r['mise']:.0f} € | {r['gain']:.0f} € |"
               for nom, r in resultats.items()]
    # repris par pronostic.py pour l'onglet Turf de l'application
    # les 10 dernières courses de test, une par une, pour le graphique de l'application
    bons = lambda s, x: len(set(s[:5]) & set(x[3][:5]))
    recentes = [{"date": x[0], "reseau": bons(melange(x), x),
                 "favoris": bons([n for _, n in sorted(zip(x[4], x[1]))], x)} for x in tests[-10:]]
    (c.DATA / "bilan.json").write_text(json.dumps({"recentes": recentes,
        "periode": f"Sur {len(tests)} Quinté que le réseau n'avait jamais vus (depuis le {limite}).",
        "bilan": [{"methode": nom, "bons": f"{r['bons']:.2f}", "mise": round(r["mise"]), "gain": round(r["gain"])}
                  for nom, r in resultats.items() if nom != "Réseau de neurones"]}, ensure_ascii=False), encoding="utf-8")
    lignes += ["", "## Mise de Kelly au tiers, Simple Gagnant (à blanc)", "",
               f"Courses jouées : {k['joues']} sur {k['courses']}, gagnées : {k['gagnes']}. "
               f"Capital de 100 € devenu {k['capital']:.1f} €. À 1 € par pari : {k['mise']:.0f} € misés, {k['gain']:.1f} € rendus."]
    (c.DATA / "reseau_resultats.md").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    print("\n".join(lignes))


if __name__ == "__main__":
    main()
