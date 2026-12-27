"""Règles de calcul : nuits, taxe de séjour, récapitulatifs.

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


def _get(row, key, default=None):
    try:
        value = row[key]
    except (KeyError, IndexError):
        return default
    return default if value is None else value


def is_cancelled(row):
    return bool(_get(row, "cancelled", 0))


def short_stay_totals(row, tax_rate=None, is_owner_free=None):
    """row: sqlite3.Row ou dict avec les colonnes de short_stays.
    Retourne un dict avec toutes les valeurs calculées (équivalent des
    colonnes grises du classeur Excel)."""
    if tax_rate is None:
        tax_rate = db.tourist_tax_rate()
    if is_owner_free is None:
        is_owner_free = db.channel_is_owner_free(row["channel"]) if row["channel"] else False

    nights = nights_between(row["arrival"], row["departure"])
    guests = row["guests"] or 0
    exempt = row["guests_exempt"] or 0
    taxable_guests = max(guests - exempt, 0)

    try:
        override = row["accommodation_amount_override"]
    except (KeyError, IndexError):
        override = None

    # Un invité de la direction ne paie rien, ni hébergement ni taxe de séjour
    # (elle ne porte que sur les séjours payants), quel que soit le prix saisi
    # par erreur : le canal porte lui-même cette règle.
    if is_owner_free:
        taxable_guests = 0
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
    is_fixed_total = db.channel_is_fixed_total(row["channel"])
    if is_fixed_total:
        # Le montant convenu est tout ce que le client paie : la taxe est
        # prise dedans, au lieu de s'y ajouter.
        tourist_tax_due = min(tourist_tax_due, accommodation_amount)
        accommodation_amount = round(accommodation_amount - tourist_tax_due, 2)
        effective_nightly_price = round(accommodation_amount / nights, 2) if nights else 0.0
    total_due = round(accommodation_amount + tourist_tax_due, 2)

    accom_collected = 0.0 if is_owner_free else (row["accom_collected"] or 0)
    tax_collected = row["tax_collected"] or 0
    total_collected = round(accom_collected + tax_collected, 2)
    balance_due = round(total_due - total_collected, 2)

    if is_owner_free:
        balance_due = 0.0
        status = "Direction (gratuit)"
    elif balance_due <= 0.009:
        status = "Soldé"
    elif total_collected > 0:
        status = "Partiellement encaissé"
    else:
        status = "À encaisser"

    if is_cancelled(row):
        # Plus rien n'est dû ; seul reste l'éventuel montant conservé
        # (acompte non remboursé, frais d'annulation versés par la plateforme).
        accommodation_amount = tourist_tax_due = balance_due = 0.0
        taxable_guests = 0
        total_due = total_collected = round(_get(row, "cancel_kept_amount", 0), 2)
        status = "Annulée"

    return {
        "nights": nights,
        "taxable_nights": taxable_guests * nights,
        "taxable_guests": taxable_guests,
        "is_owner_free": is_owner_free,
        "is_fixed_total": is_fixed_total,
        "accommodation_amount": accommodation_amount,
        "price_is_average": price_is_average,
        "effective_nightly_price": effective_nightly_price,
        "tourist_tax_due": tourist_tax_due,
        "total_due": total_due,
        "total_collected": total_collected,
        "balance_due": balance_due,
        "status": status,
    }


def group_stays_by_day(rows, day):
    """Range les réservations autour d'un jour donné :
    - "arrivals", "departures", "present" : ce qui concerne ce jour ;
    - "upcoming" : arrivées suivantes, la plus proche d'abord ;
    - "past" : séjours terminés, le plus récent d'abord ;
    - "cancelled" : annulées, à part."""
    groups = {k: [] for k in ("arrivals", "departures", "present", "upcoming", "past", "cancelled")}
    for r in rows:
        a, dep = parse_date(r["arrival"]), parse_date(r["departure"])
        if is_cancelled(r):
            key = "cancelled"
        elif a and a > day:
            key = "upcoming"
        elif a == day:
            key = "arrivals"
        elif dep == day:
            key = "departures"
        elif a and dep and dep > day:
            key = "present"
        else:
            key = "past"
        groups[key].append(r)

    def room_order(r):
        return len(r["room_no"] or ""), r["room_no"] or ""
    for key in ("arrivals", "departures", "present"):
        groups[key].sort(key=room_order)
    groups["upcoming"].sort(key=lambda r: (r["arrival"], room_order(r)))
    groups["past"].sort(key=lambda r: (r["departure"] or "", r["arrival"] or ""), reverse=True)
    groups["cancelled"].sort(key=lambda r: r["arrival"] or "", reverse=True)
    return groups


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
        if not a or not dep or is_cancelled(r):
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
        short_stays = _db.list_short_stays(include_cancelled=True)
    key = f"{year:04d}-{month:02d}"
    reservations = 0
    nights = 0
    taxable_nights = 0
    cancellations = 0
    cancel_kept = 0.0
    revenue = 0.0
    tax_due = 0.0
    tax_collected = 0.0
    accom_collected = 0.0

    for r in short_stays:
        a = parse_date(r["arrival"])
        if not a or month_key(a) != key:
            continue
        totals = short_stay_totals(r)
        if is_cancelled(r):
            cancellations += 1
            cancel_kept += totals["total_collected"]
            continue
        reservations += 1
        nights += totals["nights"]
        taxable_nights += totals["taxable_nights"]
        revenue += totals["accommodation_amount"]
        tax_due += totals["tourist_tax_due"]
        tax_collected += r["tax_collected"] or 0
        accom_collected += r["accom_collected"] or 0

    return {
        "month": key,
        "reservations": reservations,
        "nights": nights,
        "taxable_nights": taxable_nights,
        "cancellations": cancellations,
        "cancel_kept": round(cancel_kept, 2),
        "revenue": round(revenue, 2),
        "tax_due": round(tax_due, 2),
        "tax_collected": round(tax_collected, 2),
        "accom_collected": round(accom_collected, 2),
    }


def _current_room_occupant(room_no, today, short_stays, long_stays):
    """(occupant, date d'arrivée) si une réservation (courte ou longue)
    couvre aujourd'hui pour ce logement, sinon None."""
    for r in short_stays:
        if r["room_no"] != room_no or is_cancelled(r):
            continue
        a, dep = parse_date(r["arrival"]), parse_date(r["departure"])
        if a and dep and a <= today < dep:
            return r["client"], a
    for r in long_stays:
        if r["room_no"] != room_no or not r["active"]:
            continue
        a = parse_date(r["arrival"])
        if a and a <= today:
            return r["occupant"], a
    return None


def _next_room_reservation(room_no, today, short_stays, long_stays):
    """Occupant de la prochaine réservation à venir pour ce logement,
    sinon None."""
    candidates = []
    for r in short_stays:
        if r["room_no"] != room_no or is_cancelled(r):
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
      - une arrivée aujourd'hui dans un logement pas encore nettoyé
        (sale, ou quitté ce matin par le client précédent) -> "Libre et
        sale" tant que le ménage n'est pas fait, puis "Occupée" : sinon
        le logement le plus urgent manquerait sur la liste de ménage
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
    if room is None or room["is_staff"]:
        return
    today = date.today()
    if short_stays is None:
        short_stays = _db.list_short_stays()
    if long_stays is None:
        long_stays = _db.list_long_stays(active_only=True)

    current = _current_room_occupant(room_no, today, short_stays, long_stays)
    def apply(status, occupant):
        # Ne rien écrire si rien ne change, sinon "Mis à jour" afficherait
        # toujours la date du jour.
        if (room["status"], room["occupant"], room["auto_synced"]) != (status, occupant, 1):
            _db.update_room_status(room_no, status, occupant=occupant, comment=room["comment"], auto_synced=True)

    if current:
        occupant, arrival = current
        if arrival == today:
            if room["status"] == "Libre et sale":
                return
            left_today = any(
                r["room_no"] == room_no and not is_cancelled(r) and parse_date(r["departure"]) == today
                for r in short_stays
            )
            cleaned_today = parse_date((room["cleaned_at"] or "")[:10]) == today
            if (room["status"] == "Occupée" and room["auto_synced"] and room["occupant"] != occupant
                    and left_today and not cleaned_today):
                apply("Libre et sale", None)
                return
        apply("Occupée", occupant)
        return

    if room["status"] == "Occupée" and room["auto_synced"]:
        apply("Libre et sale", None)
        return

    if room["status"] in ("Réservée", "Libre et propre"):
        nxt = _next_room_reservation(room_no, today, short_stays, long_stays)
        if nxt:
            apply("Réservée", nxt)
        elif room["status"] == "Réservée" and room["auto_synced"]:
            apply("Libre et propre", None)


STAFF_WAKE_HOUR = 6


def sync_staff_rooms(now=None):
    """Une chambre du personnel marquée "Occupée" passe à "Libre et sale" à
    6 h le lendemain matin, pour que la femme de chambre sache qu'il faut la
    refaire même si personne n'y pense. Le nom reste affiché."""
    import db as _db
    now = now or datetime.now()
    for room in _db.list_staff_rooms():
        if room["status"] != "Occupée":
            continue
        try:
            since = datetime.strptime(room["status_updated"], "%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            continue
        end = since.replace(hour=STAFF_WAKE_HOUR, minute=0, second=0)
        if since >= end:
            end += timedelta(days=1)
        if now >= end:
            _db.update_room_status(room["room_no"], "Libre et sale", occupant=room["occupant"],
                                   comment=room["comment"], auto_synced=True)


def staff_room_text(room):
    """Situation d'une chambre du personnel, en clair (écran Chambres et liste
    de ménage)."""
    who = room["occupant"] or "le personnel"
    since = fmt_date((room["status_updated"] or "")[:10])
    if room["status"] == "Occupée":
        return f"Occupée par {who} (nuit du {since}) — à nettoyer après son départ"
    if room["status"] == "Libre et sale":
        return "À nettoyer" + (f" — {room['occupant']} y a dormi" if room["occupant"] else "")
    if room["status"] == "Libre et propre":
        return "Libre et propre — rien à faire"
    return room["status"]


def sync_all_rooms_occupancy():
    """Variante groupée de sync_room_occupancy, pour tous les logements
    (utilisée à chaque rafraîchissement d'écran)."""
    import db as _db
    sync_staff_rooms()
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
