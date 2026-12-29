"""Import initial depuis le classeur Excel existant (une seule fois, ou à la demande).

Lit "ETAT OCCUPATION EPINAY ....xlsx" (onglets Logements, État chambres,
Paramètres, Courts séjours, Longs séjours) et remplit la base SQLite.
Conçu pour être tolérant : si une feuille ou une colonne manque, elle est
simplement ignorée plutôt que de faire planter l'import.
"""
import datetime as dt

import openpyxl

import db


def _norm(s):
    return (str(s or "")).strip()


def _num(v):
    if v is None or v == "":
        return 0.0
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return 0.0


def _date_iso(v):
    if v is None or v == "":
        return None
    if isinstance(v, (dt.datetime, dt.date)):
        return v.strftime("%Y-%m-%d")
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def find_header_row(ws, must_contain, max_row=20, max_col=40):
    """Cherche, dans les max_row premières lignes, celle qui contient le plus
    de libellés de `must_contain`. Retourne (row_idx, {libellé: col_idx})."""
    best_row, best_map, best_score = None, {}, -1
    for r in range(1, max_row + 1):
        col_map = {}
        for c in range(1, max_col + 1):
            val = _norm(ws.cell(row=r, column=c).value)
            if val:
                col_map[val] = c
        score = sum(1 for label in must_contain if label in col_map)
        if score > best_score:
            best_row, best_map, best_score = r, col_map, score
    return best_row, best_map


def find_row_by_label(ws, label, col=2, max_row=60):
    for r in range(1, max_row + 1):
        if _norm(ws.cell(row=r, column=col).value) == label:
            return r
    return None


def import_workbook(path, progress=None):
    """Importe tout ce qu'il peut depuis le classeur. Retourne un résumé texte."""
    wb = openpyxl.load_workbook(path, data_only=True)
    db.safety_copy("AVANT-IMPORT")  # l'import remplace l'état des chambres et les montants
    summary = []

    def report(msg):
        summary.append(msg)
        if progress:
            progress(msg)

    # ---- Paramètres -----------------------------------------------------
    if "Paramètres" in wb.sheetnames:
        ws = wb["Paramètres"]
        # Le taux de taxe de séjour est verrouillé (fixé par la commune) et ne
        # doit jamais être modifié, y compris par un (ré)import Excel.
        r = find_row_by_label(ws, "Année de suivi (longs séjours et synthèse)")
        if r:
            db.set_setting("year", int(_num(ws.cell(row=r, column=3).value) or 2026))
        r = find_row_by_label(ws, "Nombre total de logements")
        if r:
            db.set_setting("total_units", int(_num(ws.cell(row=r, column=3).value) or 42))

        r = find_row_by_label(ws, "Canal de réservation")
        if r:
            rr = r + 1
            while _norm(ws.cell(row=rr, column=2).value):
                name = _norm(ws.cell(row=rr, column=2).value)
                db.add_channel_if_missing(name, rr - r)
                rr += 1
        report("Paramètres importés (taxe de séjour, canaux).")

    # ---- Logements (liste de référence des chambres) ---------------------
    rooms_meta = {}
    if "Logements" in wb.sheetnames:
        ws = wb["Logements"]
        hdr_row, cmap = find_header_row(ws, ["N° logement", "Surface (m²)", "Type", "Propriétaire"])
        c_no = cmap.get("N° logement")
        c_surf = cmap.get("Surface (m²)")
        c_type = cmap.get("Type")
        c_owner = cmap.get("Propriétaire")
        if c_no:
            for r in range(hdr_row + 1, ws.max_row + 1):
                no = ws.cell(row=r, column=c_no).value
                if no in (None, ""):
                    continue
                room_no = str(int(no)) if isinstance(no, (int, float)) else str(no).strip()
                type_ = _norm(ws.cell(row=r, column=c_type).value).upper() if c_type else "ST"
                if type_ not in ("ST", "2P"):
                    type_ = "ST" if type_.startswith("ST") else "2P"
                surf = _num(ws.cell(row=r, column=c_surf).value) if c_surf else None
                owner = _norm(ws.cell(row=r, column=c_owner).value) if c_owner else None
                rooms_meta[room_no] = (type_, surf, owner)
        report(f"{len(rooms_meta)} logement(s) trouvé(s) dans l'onglet Logements.")

    # ---- État chambres (statut courant) -----------------------------------
    status_by_room = {}
    if "État chambres" in wb.sheetnames:
        ws = wb["État chambres"]
        hdr_row, cmap = find_header_row(
            ws, ["N° logement", "Type", "Surface (m²)", "État de la chambre", "Client en cours", "Commentaire"]
        )
        c_no = cmap.get("N° logement")
        c_type = cmap.get("Type")
        c_surf = cmap.get("Surface (m²)")
        c_state = cmap.get("État de la chambre")
        c_updated = cmap.get("Mis à jour le")
        c_client = cmap.get("Client en cours")
        c_comment = cmap.get("Commentaire")
        if c_no:
            for r in range(hdr_row + 1, ws.max_row + 1):
                no = ws.cell(row=r, column=c_no).value
                if no in (None, ""):
                    continue
                room_no = str(int(no)) if isinstance(no, (int, float)) else str(no).strip()
                type_ = _norm(ws.cell(row=r, column=c_type).value).upper() if c_type else None
                if type_ and type_ not in ("ST", "2P"):
                    type_ = "ST" if type_.startswith("ST") else "2P"
                surf = _num(ws.cell(row=r, column=c_surf).value) if c_surf else None
                if room_no not in rooms_meta:
                    rooms_meta[room_no] = (type_ or "ST", surf, None)
                raw_state = _norm(ws.cell(row=r, column=c_state).value) if c_state else ""
                state = _normalize_status(raw_state)
                client = _norm(ws.cell(row=r, column=c_client).value) if c_client else ""
                comment = _norm(ws.cell(row=r, column=c_comment).value) if c_comment else ""
                updated = _date_iso(ws.cell(row=r, column=c_updated).value) if c_updated else None
                status_by_room[room_no] = (state, client, comment, updated)

    for room_no, (type_, surf, owner) in rooms_meta.items():
        db.upsert_room(room_no, type_, surf, owner)
    for room_no, (state, client, comment, updated) in status_by_room.items():
        db.update_room_status(room_no, state, client or None, comment or None, updated_at=updated)
    report(f"{len(status_by_room)} statut(s) de chambre importé(s).")

    # ---- Courts séjours ----------------------------------------------------
    if "Courts séjours" in wb.sheetnames:
        ws = wb["Courts séjours"]
        wanted = [
            "N° réservation", "Date de réservation", "Logement n°", "Client", "Téléphone",
            "Canal de réservation", "Date d'arrivée", "Date de départ", "Nb personnes",
            "dont exonérés (mineurs)", "Prix de la nuitée (€)", "Mode paiement hébergement",
            "Hébergement encaissé (€)", "Date encaissement / virement", "Mode paiement taxe",
            "Taxe de séjour encaissée (€)", "Observations",
        ]
        hdr_row, cmap = find_header_row(ws, wanted)
        c_res = cmap.get("N° réservation")
        c_bdate = cmap.get("Date de réservation")
        c_room = cmap.get("Logement n°")
        c_client = cmap.get("Client")
        c_phone = cmap.get("Téléphone")
        c_channel = cmap.get("Canal de réservation")
        c_arr = cmap.get("Date d'arrivée")
        c_dep = cmap.get("Date de départ")
        c_guests = cmap.get("Nb personnes")
        c_exempt = cmap.get("dont exonérés (mineurs)")
        c_price = cmap.get("Prix de la nuitée (€)")
        c_pay_accom = cmap.get("Mode paiement hébergement")
        c_accom_coll = cmap.get("Hébergement encaissé (€)")
        c_coll_date = cmap.get("Date encaissement / virement")
        c_pay_tax = cmap.get("Mode paiement taxe")
        c_tax_coll = cmap.get("Taxe de séjour encaissée (€)")
        c_notes = cmap.get("Observations")

        n_imported = 0
        if c_client and c_arr and c_dep:
            for r in range(hdr_row + 1, ws.max_row + 1):
                client = _norm(ws.cell(row=r, column=c_client).value)
                arr = ws.cell(row=r, column=c_arr).value
                dep = ws.cell(row=r, column=c_dep).value
                if not client or not arr or not dep:
                    continue
                room_val = ws.cell(row=r, column=c_room).value if c_room else None
                room_no = (
                    str(int(room_val)) if isinstance(room_val, (int, float)) else (_norm(room_val) or None)
                )
                data = {
                    "reservation_no": _norm(ws.cell(row=r, column=c_res).value) if c_res else "",
                    "booking_date": _date_iso(ws.cell(row=r, column=c_bdate).value) if c_bdate else None,
                    "room_no": room_no,
                    "client": client,
                    "phone": _norm(ws.cell(row=r, column=c_phone).value) if c_phone else "",
                    "channel": _norm(ws.cell(row=r, column=c_channel).value) if c_channel else "",
                    "arrival": _date_iso(arr),
                    "departure": _date_iso(dep),
                    "guests": int(_num(ws.cell(row=r, column=c_guests).value)) or 1 if c_guests else 1,
                    "guests_exempt": int(_num(ws.cell(row=r, column=c_exempt).value)) if c_exempt else 0,
                    "nightly_price": _num(ws.cell(row=r, column=c_price).value) if c_price else 0,
                    "payment_mode_accom": _norm(ws.cell(row=r, column=c_pay_accom).value) if c_pay_accom else "",
                    "accom_collected": _num(ws.cell(row=r, column=c_accom_coll).value) if c_accom_coll else 0,
                    "collection_date": _date_iso(ws.cell(row=r, column=c_coll_date).value) if c_coll_date else None,
                    "payment_mode_tax": _norm(ws.cell(row=r, column=c_pay_tax).value) if c_pay_tax else "",
                    "tax_collected": _num(ws.cell(row=r, column=c_tax_coll).value) if c_tax_coll else 0,
                    "notes": _norm(ws.cell(row=r, column=c_notes).value) if c_notes else "",
                }
                existing_id = db.find_short_stay(
                    data["reservation_no"], data["room_no"], data["client"], data["arrival"], data["departure"]
                )
                if existing_id is not None:
                    # Les champs absents du classeur (email, pièce d'identité,
                    # montant forcé...) ne doivent pas être effacés.
                    data = {**dict(db.get_short_stay(existing_id)), **data}
                db.save_short_stay(data, id_=existing_id)
                n_imported += 1
        report(f"{n_imported} réservation(s) courts séjours importée(s) (les réservations déjà "
               "présentes sont mises à jour, jamais dupliquées).")

    # ---- Longs séjours ------------------------------------------------------
    if "Longs séjours" in wb.sheetnames:
        ws = wb["Longs séjours"]
        wanted = [
            "N° convention", "Logement n°", "Type", "Occupant", "Canal de réservation",
            "Date d'arrivée", "Durée convention (mois)", "Date de fin", "Loyer mensuel (€)",
            "Charges mensuelles (€)", "Mode de paiement", "Statut convention", "Observations",
        ]
        hdr_row, cmap = find_header_row(ws, wanted)
        c_conv = cmap.get("N° convention")
        c_room = cmap.get("Logement n°")
        c_occ = cmap.get("Occupant")
        c_channel = cmap.get("Canal de réservation")
        c_arr = cmap.get("Date d'arrivée")
        c_dur = cmap.get("Durée convention (mois)")
        c_end = cmap.get("Date de fin")
        c_rent = cmap.get("Loyer mensuel (€)")
        c_charges = cmap.get("Charges mensuelles (€)")
        c_pay = cmap.get("Mode de paiement")
        c_status = cmap.get("Statut convention")
        c_notes = cmap.get("Observations")

        # colonnes mensuelles : cellules de date dans la ligne d'en-tête
        month_cols = {}
        for c, label in cmap.items():
            pass
        for c in range(1, ws.max_column + 1):
            val = ws.cell(row=hdr_row, column=c).value
            if isinstance(val, (dt.datetime, dt.date)):
                month_cols[c] = val.strftime("%Y-%m")

        n_imported = 0
        if c_occ:
            for r in range(hdr_row + 1, ws.max_row + 1):
                occupant = _norm(ws.cell(row=r, column=c_occ).value)
                if not occupant:
                    continue
                room_val = ws.cell(row=r, column=c_room).value if c_room else None
                room_no = (
                    str(int(room_val)) if isinstance(room_val, (int, float)) else (_norm(room_val) or None)
                )
                data = {
                    "convention_no": _norm(ws.cell(row=r, column=c_conv).value) if c_conv else "",
                    "room_no": room_no,
                    "occupant": occupant,
                    "channel": _norm(ws.cell(row=r, column=c_channel).value) if c_channel else "",
                    "arrival": _date_iso(ws.cell(row=r, column=c_arr).value) if c_arr else None,
                    "duration_months": int(_num(ws.cell(row=r, column=c_dur).value)) if c_dur else None,
                    "end_date": _date_iso(ws.cell(row=r, column=c_end).value) if c_end else None,
                    "monthly_rent": _num(ws.cell(row=r, column=c_rent).value) if c_rent else 0,
                    "monthly_charges": _num(ws.cell(row=r, column=c_charges).value) if c_charges else 0,
                    "payment_mode": _norm(ws.cell(row=r, column=c_pay).value) if c_pay else "",
                    "active": 0 if c_status and _is_ended(ws.cell(row=r, column=c_status).value) else 1,
                    "notes": (_norm(ws.cell(row=r, column=c_notes).value) if c_notes else "")
                    or "Importé depuis le classeur Excel - à compléter si besoin.",
                }
                existing_id = db.find_long_stay(data["convention_no"], data["room_no"], data["occupant"], data["arrival"])
                if existing_id is not None:
                    existing = db.get_long_stay(existing_id)
                    data["active"], data["departure"] = existing["active"], existing["departure"]
                new_id = db.save_long_stay(data, id_=existing_id)
                for c, month in month_cols.items():
                    amount = _num(ws.cell(row=r, column=c).value)
                    if amount:
                        db.set_long_stay_payment(new_id, month, amount)
                n_imported += 1
        report(f"{n_imported} convention(s) longs séjours importée(s) (les conventions déjà "
               "présentes sont mises à jour, jamais dupliquées).")

    return summary


def _is_ended(raw):
    """Statut d'une convention dans le classeur : terminée, résiliée..."""
    s = _norm(raw).lower()
    return s.startswith(("termin", "résili", "resili", "clôtur", "clotur", "clos", "fini", "parti", "inacti"))


def _normalize_status(raw):
    s = (raw or "").strip().lower()
    if "libre" in s and "sale" in s:
        return "Libre et sale"
    if "libre" in s and "propre" in s:
        return "Libre et propre"
    if s == "hs" or "hors service" in s:
        return "HS"
    if "occup" in s:
        return "Occupée"
    if "réserv" in s or "reserv" in s:
        return "Réservée"
    if "option" in s:
        return "Option"
    return "Libre et propre"
