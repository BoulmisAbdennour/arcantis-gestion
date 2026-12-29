"""Étages de l'hôtel et chambres prévues dans les étages en travaux.

Les étages 5 à 7 sont exploités depuis le début. Les chambres des étages 1 à 4
sont connues d'avance (liste ci-dessous) mais n'existent pas dans le programme
tant que la réception n'ouvre pas leur vente : voir ui_floors.FloorsDialog.
"""
import db

# Même disposition à chaque étage en travaux : 24 chambres, la 08 est PMR
# (accessible aux personnes à mobilité réduite).
_NUMBERS = (2, 4, 6, 8, 10, 12, 14, 15, 16, 17, 18, 20, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33)
_PMR_NUMBER = 8
PLANNED_FLOORS = (1, 2, 3, 4)
PLANNED = {
    f"{floor}{n:02d}": {"floor": floor, "pmr": n == _PMR_NUMBER}
    for floor in PLANNED_FLOORS for n in _NUMBERS
}


def floor_of(room_no):
    """Étage d'après le numéro (512 -> 5). None si le numéro n'en indique pas."""
    room_no = str(room_no or "")
    return int(room_no[:-2]) if room_no.isdigit() and len(room_no) >= 3 else None


def floor_label(floor):
    if floor is None:
        return "Autres"
    if floor == 0:
        return "Rez-de-chaussée"
    return "1er étage" if floor == 1 else f"{floor}e étage"


def group_by_floor(rooms):
    """[(étage, [chambres])], du plus bas au plus haut, "Autres" à la fin."""
    groups = {}
    for r in rooms:
        groups.setdefault(floor_of(r["room_no"]), []).append(r)
    return sorted(groups.items(), key=lambda kv: (kv[0] is None, kv[0] or 0))


def planned_state():
    """{étage: {"open": [n°], "closed": [n°], "staff": [n°]}} des étages prévus."""
    staff = {r["room_no"] for r in db.list_staff_rooms()}
    existing = {r["room_no"] for r in db.list_rooms()}
    state = {f: {"open": [], "closed": [], "staff": []} for f in PLANNED_FLOORS}
    for room_no, info in PLANNED.items():
        kind = "staff" if room_no in staff else "open" if room_no in existing else "closed"
        state[info["floor"]][kind].append(room_no)
    return state
