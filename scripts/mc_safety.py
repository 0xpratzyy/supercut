"""Content filter for demos and launch films: flags pages whose visible text is about death, violence, war, crime,
disasters, politics or disease. Cheap and blunt on purpose (it over-blocks): a flagged page is never picked
automatically. Claude still judges the page by eye; see SKILL.md. Turn off with --allow-sensitive.
"""
import re

TERMS = """
death dead die dies died dying killed kill kills killing killer murder murdered homicide massacre genocide slain shot shooting shooter gunman gun guns
war wars warfare invasion invade airstrike bomb bombing bombs missile missiles troops soldier soldiers military army weapons hostage hostages terror terrorist terrorism attack attacks attacked
crime criminal arrest arrested police prison jail sentenced trial convicted rape assault abuse abused abuser trafficking fraud scandal suicide victim victims
disaster earthquake flood floods hurricane wildfire wildfires tornado tsunami famine crash crashed fatal tragedy tragic injured injuries casualties
gaza israel hamas ukraine russia putin trump biden harris election elections vote voters senate congress parliament government president minister republican democrat democrats republicans political politics politician campaign protest protests riot
cancer covid pandemic virus outbreak disease overdose drug drugs refugee refugees migrant migrants
""".split()

_RE = re.compile(r"(?<![\w])(" + "|".join(sorted(set(TERMS), key=len, reverse=True)) + r")(?![\w])", re.I)


def flags(text, limit=6):
    """Distinct sensitive terms found in the text (lowercase), at most `limit`."""
    seen = []
    for m in _RE.finditer(text or ""):
        t = m.group(1).lower()
        if t not in seen:
            seen.append(t)
        if len(seen) >= limit:
            break
    return seen
