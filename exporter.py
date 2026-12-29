"""Export de la base vers un classeur Excel (sauvegarde / comptabilité)."""
import openpyxl
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font

import calculations as calc
import db


def _header(ws, labels):
    cells = [WriteOnlyCell(ws, value=label) for label in labels]
    for cell in cells:
        cell.font = Font(bold=True)
    ws.append(cells)


ALL_SECTIONS = ("rooms", "short_stays", "long_stays", "monthly_recap")


def export_workbook(path, sections=None, date_from=None, date_to=None):
    """sections : sous-ensemble de ALL_SECTIONS à inclure (None = toutes).
    date_from/date_to (ISO AAAA-MM-JJ) : limite la feuille "Courts séjours"
    à cette période (le récap mensuel reste annuel)."""
    sections = set(sections) if sections else set(ALL_SECTIONS)
    # write_only : les lignes partent sur le disque au fur et à mesure, pour
    # pouvoir exporter plusieurs années sans saturer la mémoire.
    wb = openpyxl.Workbook(write_only=True)

    # ---- Chambres ---------------------------------------------------
    if "rooms" in sections:
        ws = wb.create_sheet("Chambres")
        _header(ws, ["N° logement", "Type", "Surface (m²)", "État", "Occupant / client", "Commentaire", "Mis à jour", "PMR"])
        for r in db.list_rooms():
            ws.append([r["room_no"], r["type"], r["surface_m2"], r["status"], r["occupant"], r["comment"], r["status_updated"], "Oui" if r["pmr"] else ""])

    # ---- Courts séjours -----------------------------------------------
    if "short_stays" in sections:
        ws = wb.create_sheet("Courts séjours")
        _header(ws, [
            "N° réservation", "Date résa", "Logement", "Client", "Téléphone", "Email", "Canal",
            "Arrivée", "Départ", "Nuits", "Pers.", "Dont exonérés", "Prix/nuit",
            "Montant hébergement", "Taxe de séjour due", "Total dû", "Hébergement encaissé", "Taxe encaissée",
            "Reste à encaisser", "Statut", "Observations",
            "Annulée le", "Motif d'annulation", "Montant conservé",
        ])
        stays = db.list_short_stays(date_from=date_from, date_to=date_to, include_cancelled=True)
        for r in stays:
            t = calc.short_stay_totals(r)
            ws.append([
                r["reservation_no"], r["booking_date"], r["room_no"], r["client"], r["phone"], r["client_email"], r["channel"],
                r["arrival"], r["departure"], t["nights"], r["guests"], r["guests_exempt"], t["effective_nightly_price"],
                t["accommodation_amount"], t["tourist_tax_due"], t["total_due"], r["accom_collected"], r["tax_collected"], t["balance_due"], t["status"], r["notes"],
                r["cancelled_at"], r["cancel_reason"], r["cancel_kept_amount"] if r["cancelled"] else None,
            ])

    # ---- Longs séjours --------------------------------------------------
    if "long_stays" in sections:
        ws = wb.create_sheet("Longs séjours")
        _header(ws, [
            "N° convention", "Logement", "Occupant", "Canal", "Arrivée", "Durée (mois)",
            "Date fin", "Loyer mensuel", "Charges mensuelles", "Total mensuel", "Mode paiement",
            "Statut", "Observations",
        ])
        for r in db.list_long_stays():
            ws.append([
                r["convention_no"], r["room_no"], r["occupant"], r["channel"], r["arrival"], r["duration_months"],
                r["departure"] or r["end_date"], r["monthly_rent"], r["monthly_charges"], calc.long_stay_total_monthly(r),
                r["payment_mode"], "En cours" if r["active"] else "Terminé", r["notes"],
            ])

    # ---- Récap mensuel ----------------------------------------------------
    if "monthly_recap" in sections:
        ws = wb.create_sheet("Récap mensuel")
        _header(ws, ["Mois", "Réservations", "Nuitées", "CA hébergement (€)", "Taxe due (€)", "Taxe encaissée (€)", "Hébergement encaissé (€)", "Annulations", "Conservé sur annulations (€)"])
        year = int(db.get_setting("year", "2026"))
        for m in calc.yearly_recap(year):
            ws.append([m["month"], m["reservations"], m["nights"], m["revenue"], m["tax_due"], m["tax_collected"], m["accom_collected"],
                       m["cancellations"], m["cancel_kept"]])

    if not wb.sheetnames:
        wb.create_sheet("Export")

    wb.save(path)
