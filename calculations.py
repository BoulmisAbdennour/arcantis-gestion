"""Règles de calcul : nuits, taxe de séjour, commissions, récapitulatifs.

Toute la logique métier (ce qui dans le classeur Excel était des formules)
est regroupée ici, pour qu'elle soit la même partout dans le programme.
"""
from datetime import date, datetime, timedelta

import db


def parse_date(s):
    if not s:
        return None
    if isinstance(s, date):
        return s
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def fmt_date(d):
    if not d:
        return ""
    if isinstance(d, str):
        d = parse_date(d)
    return d.strftime("%d/%m/%Y") if d else ""


def to_iso(d):
    if not d:
        return None
    if isinstance(d, str):
        d = parse_date(d)
    return d.strftime("%Y-%m-%d") if d else None


def nights_between(arrival, departure):
    a, dep = parse_date(arrival), parse_date(departure)
    if not a or not dep:
        return 0
    return max((dep - a).days, 0)


def short_stay_totals(row, tax_rate=None, commission_pct=None, is_owner_free=None):
    """row: sqlite3.Row ou dict avec les colonnes de short_stays.
    Retourne un dict avec toutes les valeurs calculées (équivalent des
    colonnes grises du classeur Excel)."""
    if tax_rate is None:
        tax_rate = db.tourist_tax_rate()
    if is_owner_free is None:
        is_owner_free = db.channel_is_owner_free(row["channel"]) if row["channel"] else False
    if commission_pct is None:
        commission_pct = 0.0 if is_owner_free else (db.channel_commission(row["channel"]) if row["channel"] else 0.0)

    nights = nights_between(row["arrival"], row["departure"])
    guests = row["guests"] or 0
    exempt = row["guests_exempt"] or 0
    taxable_guests = max(guests - exempt, 0)

    try:
        override = row["accommodation_amount_override"]
    except (KeyError, IndexError):
        override = None

    # Un séjour "propriétaire (gratuit)" (client direct du propriétaire qui
    # ne paie rien) n'est jamais facturé pour l'hébergement, quel que soit le
    # prix/nuit ou le montant saisis par erreur : le canal porte lui-même
    # cette règle (voir ChannelsFrame et db.channel_is_owner_free), pour que
    # la réception n'ait jamais à se souvenir de mettre le prix à 0 à la main.
    # La taxe de séjour, elle, reste due à la commune comme pour tout séjour.
    if is_owner_free:
        accommodation_amount = 0.0
        price_is_average = False
        effective_nightly_price = 0.0
    else:
        # Un séjour de plusieurs nuits n'a pas toujours un prix identique chaque
        # nuit (ex. tarif week-end différent) : dans ce cas la réception saisit
        # directement le montant hébergement total réel via "override" plutôt
        # que de forcer un prix/nuit unique sur tout le séjour. "Prix/nuit"
        # reste alors affiché comme une moyenne informative (total / nuits).
        price_is_average = override not in (None, "")
        if price_is_average:
            accommodation_amount = round(float(override), 2)
        else:
            accommodation_amount = round((row["nightly_price"] or 0) * nights, 2)
        effective_nightly_price = round(accommodation_amount / nights, 2) if nights else (row["nightly_price"] or 0)

    tourist_tax_due = round(taxable_guests * nights * tax_rate, 2)
    total_due = round(accommodation_amount + tourist_tax_due, 2)

    commission_amount = round(accommodation_amount * (commission_pct or 0), 2)
    net_expected_accom = round(accommodation_amount - commission_amount, 2)

    accom_collected = 0.0 if is_owner_free else (row["accom_collected"] or 0)
    tax_collected = row["tax_collected"] or 0
    total_collected = round(accom_collected + tax_collected, 2)
    balance_due = round(total_due - total_collected, 2)

    if is_owner_free:
        status = "Propriétaire (gratuit)" if balance_due <= 0.009 else "Propriétaire — taxe due"
    elif balance_due <= 0.009:
        status = "Soldé"
    elif total_collected > 0:
        status = "Partiellement encaissé"
    else:
        status = "À encaisser"

    return {
        "nights": nights,
        "taxable_guests": taxable_guests,
        "is_owner_free": is_owner_free,
        "accommodation_amount": accommodation_amount,
        "price_is_average": price_is_average,
        "effective_nightly_price": effective_nightly_price,
        "tourist_tax_due": tourist_tax_due,
        "total_due": total_due,
        "commission_pct": commission_pct or 0.0,
        "commission_amount": commission_amount,
        "net_expected_accom": net_expected_accom,
        "total_collected": total_collected,
        "balance_due": balance_due,
        "status": status,
    }


def long_stay_total_monthly(row):
    return round((row["monthly_rent"] or 0) + (row["monthly_charges"] or 0), 2)


def month_key(d):
    d = parse_date(d) if isinstance(d, str) else d
    return d.strftime("%Y-%m") if d else None


def daily_recap(ref_date, short_stays=None, long_stays=None):
    """Indicateurs du jour (ce que montrait l'onglet 'Recap journalier')."""
    ref = parse_date(ref_date) if isinstance(ref_date, str) else ref_date
    if short_stays is None:
        import db as _db
        short_stays = _db.list_short_stays()

    arrivals = 0
    departures = 0
    occupied_short = 0
    ca_nuitee = 0.0
    taxe_nuitee = 0.0
    ca_arrivees = 0.0
    taxe_arrivees_due = 0.0

    for r in short_stays:
        a, dep = parse_date(r["arrival"]), parse_date(r["departure"])
        if not a or not dep:
            continue
        totals = short_stay_totals(r)
        if a == ref:
            arrivals += 1
            ca_arrivees += totals["total_due"]
            taxe_arrivees_due += totals["tourist_tax_due"]
        if dep == ref:
            departures += 1
        if a <= ref < dep:
            occupied_short += 1
            if totals["nights"] > 0:
                ca_nuitee += totals["accommodation_amount"] / totals["nights"]
                taxe_nuitee += totals["tourist_tax_due"] / totals["nights"]

    return {
        "date": ref,
        "arrivals": arrivals,
        "departures": departures,
        "occupied_short": occupied_short,
        "ca_nuitee": round(ca_nuitee, 2),
        "taxe_nuitee": round(taxe_nuitee, 2),
        "ca_arrivees": round(ca_arrivees, 2),
        "taxe_arrivees_due": round(taxe_arrivees_due, 2),
    }


def monthly_recap(year, month, short_stays=None):
    """Une ligne 'par mois d'arrivée', comme l'onglet Synthèse."""
    if short_stays is None:
        import db as _db
        short_stays = _db.list_short_stays()
    key = f"{year:04d}-{month:02d}"
    reservations = 0
    nights = 0
    revenue = 0.0
    tax_due = 0.0
    tax_collected = 0.0
    accom_collected = 0.0

    for r in short_stays:
        a = parse_date(r["arrival"])
        if not a or month_key(a) != key:
            continue
        totals = short_stay_totals(r)
        reservations += 1
        nights += totals["nights"]
        revenue += totals["accommodation_amount"]
        tax_due += totals["tourist_tax_due"]
        tax_collected += r["tax_collected"] or 0
        accom_collected += r["accom_collected"] or 0

    return {
        "month": key,
        "reservations": reservations,
        "nights": nights,
        "revenue": round(revenue, 2),
        "tax_due": round(tax_due, 2),
        "tax_collected": round(tax_collected, 2),
        "accom_collected": round(accom_collected, 2),
    }


def _current_room_occupant(room_no, today, short_stays, long_stays):
    """Nom de l'occupant si une réservation (courte ou longue) couvre
    aujourd'hui pour ce logement, sinon None."""
    for r in short_stays:
        if r["room_no"] != room_no:
            continue
        a, dep = parse_date(r["arrival"]), parse_date(r["departure"])
        if a and dep and a <= today < dep:
            return r["client"]
    for r in long_stays:
        if r["room_no"] != room_no or not r["active"]:
            continue
        a = parse_date(r["arrival"])
        if a and a <= today:
            return r["occupant"]
    return None


def _next_room_reservation(room_no, today, short_stays, long_stays):
    """Occupant de la prochaine réservation à venir pour ce logement,
    sinon None."""
    candidates = []
    for r in short_stays:
        if r["room_no"] != room_no:
            continue
        a = parse_date(r["arrival"])
        if a and a > today:
            candidates.append((a, r["client"]))
    for r in long_stays:
        if r["room_no"] != room_no or not r["active"]:
            continue
        a = parse_date(r["arrival"])
        if a and a > today:
            candidates.append((a, r["occupant"]))
    if not candidates:
        return None
    candidates.sort(key=lambda c: c[0])
    return candidates[0][1]


def sync_room_occupancy(room_no, short_stays=None, long_stays=None):
    """Aligne automatiquement l'état d'un logement sur ses réservations,
    pour qu'il n'y ait jamais besoin de modifier à la fois une réservation
    et l'état du logement séparément (source unique de vérité) :

      - une réservation en cours aujourd'hui   -> "Occupée"
      - un départ qui vient d'avoir lieu (plus aucune réservation en
        cours alors que l'état était "Occupée") -> "Libre et sale"
        (le ménage reste une action manuelle ensuite, pour repasser à
        "Libre et propre")
      - une réservation à venir sur un logement libre -> "Réservée"
      - une réservation à venir annulée/déplacée -> redevient "Libre
        et propre"
      - sinon (HS, ménage en cours...) : l'état n'est jamais modifié,
        ce sont des actions manuelles de la réception.

    Un état "Occupée" ou "Réservée" posé à la main (sans réservation
    associée, ex. via "Changer l'état...") n'est jamais repris ni
    effacé automatiquement : seul un état que cette fonction a
    elle-même posé peut ensuite être repris par elle (voir le marqueur
    auto_synced dans la table rooms).

    Appelable aussi bien juste après l'ajout/modification/suppression
    d'une réservation que périodiquement (ex. à chaque rafraîchissement
    d'écran), pour rester correct même si la date change pendant que le
    programme reste ouvert (arrivée ou départ du jour)."""
    import db as _db
    room = _db.get_room(room_no)
    if room is None:
        return
    today = date.today()
    if short_stays is None:
        short_stays = _db.list_short_stays()
    if long_stays is None:
        long_stays = _db.list_long_stays(active_only=True)

    current = _current_room_occupant(room_no, today, short_stays, long_stays)
    if current:
        _db.update_room_status(room_no, "Occupée", occupant=current, comment=room["comment"], auto_synced=True)
        return

    if room["status"] == "Occupée" and room["auto_synced"]:
        _db.update_room_status(room_no, "Libre et sale", occupant=None, comment=room["comment"], auto_synced=True)
        return

    if room["status"] in ("Réservée", "Libre et propre"):
        nxt = _next_room_reservation(room_no, today, short_stays, long_stays)
        if nxt:
            _db.update_room_status(room_no, "Réservée", occupant=nxt, comment=room["comment"], auto_synced=True)
        elif room["status"] == "Réservée" and room["auto_synced"]:
            _db.update_room_status(room_no, "Libre et propre", occupant=None, comment=room["comment"], auto_synced=True)


def sync_all_rooms_occupancy():
    """Variante groupée de sync_room_occupancy, pour tous les logements
    (utilisée à chaque rafraîchissement d'écran)."""
    import db as _db
    rooms = _db.list_rooms()
    short_stays = _db.list_short_stays()
    long_stays = _db.list_long_stays(active_only=True)
    for r in rooms:
        sync_room_occupancy(r["room_no"], short_stays=short_stays, long_stays=long_stays)


def occupancy_snapshot(rooms=None):
    """Répartition des logements par état, comme l'onglet 'Recap états'."""
    import db as _db
    if rooms is None:
        rooms = _db.list_rooms()
    by_status = {}
    for r in rooms:
        by_status.setdefault(r["status"], {"ST": 0, "2P": 0, "total": 0})
        t = r["type"] if r["type"] in ("ST", "2P") else "ST"
        by_status[r["status"]][t] += 1
        by_status[r["status"]]["total"] += 1
    total_rooms = len(rooms)
    occupied = by_status.get("Occupée", {}).get("total", 0)
    rate = (occupied / total_rooms * 100) if total_rooms else 0
    return {
        "by_status": by_status,
        "total_rooms": total_rooms,
        "occupied": occupied,
        "occupancy_rate": round(rate, 1),
    }
