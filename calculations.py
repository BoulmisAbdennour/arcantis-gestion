"""Règles de calcul : nuits, taxe de séjour, récapitulatifs.

Toute la logique métier (ce qui dans le classeur Excel était des formules)
est regroupée ici, pour qu'elle soit la même partout dans le programme.
"""
import calendar
from datetime import date, datetime, timedelta
from functools import lru_cache

import db


def parse_date(s):
    if not s:
        return None
    if isinstance(s, date):
        return s
    return _parse_text(s)


@lru_cache(maxsize=10000)  # les mêmes dates reviennent pour chaque réservation
def _parse_text(s):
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
        short_stays = _db.list_short_stays(date_from=to_iso(ref), date_to=to_iso(ref))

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
        short_stays = _db.list_stays_by_arrival(f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-31")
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


def yearly_recap(year):
    """Les douze monthly_recap d'une année, en ne lisant la base qu'une fois."""
    import db as _db
    months = {m: [] for m in range(1, 13)}
    for r in _db.list_stays_by_arrival(f"{year:04d}-01-01", f"{year:04d}-12-31"):
        a = parse_date(r["arrival"])
        if a:
            months[a.month].append(r)
    return [monthly_recap(year, m, rows) for m, rows in months.items()]


def _last_sync(today):
    """Jour de la dernière actualisation des états (aujourd'hui au plus)."""
    import db as _db
    return min(parse_date(_db.get_setting("rooms_synced_on")) or today, today)


def _current_room_occupants(room_no, today, short_stays, long_stays):
    """[(occupant, date d'arrivée)] des réservations (courtes ou longues) qui
    couvrent aujourd'hui pour ce logement. Une convention sans date d'arrivée
    est considérée déjà en place, comme sur l'écran Accueil."""
    found = []
    for r in short_stays:
        if r["room_no"] != room_no or is_cancelled(r):
            continue
        a, dep = parse_date(r["arrival"]), parse_date(r["departure"])
        if a and dep and a <= today < dep:
            found.append((r["client"], a))
    for r in long_stays:
        if r["room_no"] != room_no or not r["active"]:
            continue
        a, dep = parse_date(r["arrival"]) or date.min, parse_date(r["departure"])
        if a <= today and (dep is None or today < dep):
            found.append((r["occupant"], a))
    return found


def _uncleaned_departure(room, today, short_stays, long_stays, staying=None):
    """Un client est-il parti sans que l'état du logement en tienne compte ?
    Vrai pour un départ d'aujourd'hui, ou survenu depuis la dernière
    actualisation (programme resté fermé), si rien n'a été noté sur le
    logement depuis. Les départs plus anciens ont déjà été traités.
    staying : client présent aujourd'hui, qui ne fait que prolonger."""
    last_sync = _last_sync(today)
    noted = max(parse_date((room[c] or "")[:10]) or date.min for c in ("status_updated", "cleaned_at"))
    departures = [
        (parse_date(r["departure"]), r["client"]) for r in short_stays
        if r["room_no"] == room["room_no"] and not is_cancelled(r)
    ] + [(parse_date(r["departure"]), r["occupant"]) for r in long_stays if r["room_no"] == room["room_no"]]
    return any(
        d and who != staying and noted < d <= today and (d == today or d > last_sync)
        for d, who in departures
    )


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


def sync_room_occupancy(room_no, short_stays=None, long_stays=None, room=None):
    """Aligne automatiquement l'état d'un logement sur ses réservations,
    pour qu'il n'y ait jamais besoin de modifier à la fois une réservation
    et l'état du logement séparément (source unique de vérité) :

      - hors service : jamais modifié, c'est la réception qui décide
      - une réservation en cours aujourd'hui   -> "Occupée"
      - une arrivée aujourd'hui dans un logement pas encore nettoyé
        (sale, ou quitté par l'occupant précédent) -> "Libre et sale"
        tant que le ménage n'est pas fait, puis "Occupée" : sinon le
        logement le plus urgent manquerait sur la liste de ménage
      - un départ (fin du séjour, départ anticipé, changement de
        logement, annulation en cours de séjour), même survenu pendant
        que le programme était fermé -> "Libre et sale" ; le ménage
        reste une action manuelle, pour repasser à "Libre et propre"
      - une réservation à venir sur un logement propre -> "Réservée"
      - une réservation à venir annulée/déplacée -> redevient "Libre
        et propre"

    Un état "Occupée" posé à la main sans réservation associée n'est jamais
    repris : seul un état que cette fonction a elle-même posé l'est (voir le
    marqueur auto_synced dans la table rooms).

    Appelable aussi bien juste après l'ajout/modification/suppression
    d'une réservation que périodiquement (ex. à chaque rafraîchissement
    d'écran), pour rester correct même si la date change pendant que le
    programme reste ouvert (arrivée ou départ du jour)."""
    import db as _db
    room = room or _db.get_room(room_no)
    if room is None or room["is_staff"] or room["status"] == "HS":
        return
    today = date.today()
    if short_stays is None:
        # Les séjours terminés avant la dernière actualisation sont déjà traités.
        short_stays = _db.list_short_stays(room_no=room_no, date_from=to_iso(_last_sync(today)))
    if long_stays is None:
        long_stays = _db.list_long_stays()

    def apply(status, occupant):
        # Ne rien écrire si rien ne change, sinon "Mis à jour" afficherait
        # toujours la date du jour.
        if (room["status"], room["occupant"], room["auto_synced"]) != (status, occupant, 1):
            _db.update_room_status(room_no, status, occupant=occupant, comment=room["comment"], auto_synced=True)

    status = room["status"]
    auto_occupied = status == "Occupée" and room["auto_synced"]
    present = _current_room_occupants(room_no, today, short_stays, long_stays)
    if present:
        occupant, arrival = present[0]
        if arrival == today:
            if status == "Libre et sale":
                return
            if auto_occupied:
                # L'occupant affiché a-t-il laissé la place à un autre ? S'il
                # n'est noté que depuis aujourd'hui, c'est son nom qui a été corrigé.
                previous = room["occupant"]
                left_today = any(
                    r["room_no"] == room_no and not is_cancelled(r) and r["client"] == previous
                    and parse_date(r["departure"]) == today for r in short_stays
                )
                to_clean = (
                    previous not in [who for who, _ in present]
                    and parse_date((room["cleaned_at"] or "")[:10]) != today
                    and (left_today or (parse_date((room["status_updated"] or "")[:10]) or today) < today)
                )
            else:
                to_clean = status != "Occupée" and _uncleaned_departure(
                    room, today, short_stays, long_stays, staying=occupant)
            if to_clean:
                apply("Libre et sale", None)
                return
        apply("Occupée", occupant)
        return

    if auto_occupied:
        apply("Libre et sale", None)
        return

    if status in ("Réservée", "Libre et propre", "Option"):
        if _uncleaned_departure(room, today, short_stays, long_stays):
            apply("Libre et sale", None)
            return

    if status in ("Réservée", "Libre et propre"):
        nxt = _next_room_reservation(room_no, today, short_stays, long_stays)
        if nxt:
            apply("Réservée", nxt)
        elif status == "Réservée" and room["auto_synced"]:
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
    today = date.today().isoformat()
    sync_staff_rooms()
    _db.close_departed_long_stays(today)
    by_room = {}
    for kind, rows in enumerate((
            _db.list_short_stays(date_from=to_iso(_last_sync(date.today()))), _db.list_long_stays())):
        for r in rows:
            by_room.setdefault(r["room_no"], ([], []))[kind].append(r)
    for r in _db.list_rooms():
        short_stays, long_stays = by_room.get(r["room_no"], ([], []))
        sync_room_occupancy(r["room_no"], short_stays=short_stays, long_stays=long_stays, room=r)
    if _db.get_setting("rooms_synced_on") != today:
        _db.set_setting("rooms_synced_on", today)


def _short_date(iso):
    """30/12, avec l'année seulement si elle prêterait à confusion."""
    d = parse_date(iso)
    return d.strftime("%d/%m" if abs((d - date.today()).days) < 180 else "%d/%m/%Y")


def rooms_availability(arrival, departure=None, exclude_short=None, exclude_long=None):
    """Disponibilité de chaque logement sur [arrival, departure) (dates ISO ;
    sans départ : sans limite). {n°: (niveau, texte, détail)}, le niveau étant
    "free", "warn" (possible, mais à vérifier) ou "taken"."""
    import db as _db
    end = departure or "9999-12-31"
    today = date.today().isoformat()
    now = arrival <= today < end
    taken = {}
    for r in _db.list_short_stays(date_from=arrival, date_to=end):
        if r["id"] != exclude_short and r["departure"] > arrival and r["arrival"] < end:
            taken.setdefault(r["room_no"], []).append((r["arrival"], r["departure"], r["client"]))
    for r in _db.list_long_stays(active_only=True):
        a = r["arrival"] or ""
        if r["id"] != exclude_long and a < end and (not r["departure"] or r["departure"] > arrival):
            taken.setdefault(r["room_no"], []).append((a, r["departure"], r["occupant"]))
    result = {}
    for room in _db.list_rooms():
        no, status = room["room_no"], room["status"]
        if no in taken:
            a, dep, who = min(taken[no], key=lambda t: t[0])
            # Dates d'abord : le nom peut être coupé sur le plan des étages.
            if a <= today:
                when = f"jusqu'au {_short_date(dep)}" if dep else "long séjour"
            else:
                when = f"{_short_date(a)} au {_short_date(dep)}" if dep else f"long séjour dès le {_short_date(a)}"
            detail = f"{when} — {who}"
            result[no] = ("taken", "Occupée" if a <= today else "Réservée", detail)
        elif status == "HS":
            result[no] = ("warn", "Hors service", room["comment"] or "à remettre en service avant l'arrivée")
        elif now and status == "Occupée" and not room["auto_synced"]:
            result[no] = ("warn", "Occupée", (room["occupant"] or "sans réservation") + " — état mis à la main")
        elif status == "Option" or (status == "Réservée" and not room["auto_synced"]):
            result[no] = ("warn", status, room["occupant"] or "état mis à la main")
        else:
            result[no] = ("free", "Disponible",
                          "ménage à faire" if status == "Libre et sale" and now else "")
    return result


def long_stay_expected_end(row):
    """Fin prévue d'une convention (date de fin, sinon arrivée + durée), ou
    None. Simple repère : beaucoup de conventions se prolongent, seule la date
    de départ réel libère le logement."""
    end = parse_date(row["end_date"])
    arrival = parse_date(row["arrival"])
    if end or not (arrival and row["duration_months"]):
        return end
    months = arrival.year * 12 + arrival.month - 1 + int(row["duration_months"])
    year, month = divmod(months, 12)
    return date(year, month + 1, min(arrival.day, calendar.monthrange(year, month + 1)[1]))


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
