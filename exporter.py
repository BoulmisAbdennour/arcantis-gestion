"""Export de la base vers un classeur Excel (sauvegarde / comptabilité)."""
import openpyxl
from openpyxl.styles import Font

import calculations as calc
import db


def _header(ws, labels):
    ws.append(labels)
    for cell in ws[1]:
        cell.font = Font(bold=True)


ALL_SECTIONS = ("rooms", "short_stays", "long_stays", "monthly_recap")


def export_workbook(path, sections=None, date_from=None, date_to=None):
    """sections : sous-ensemble de ALL_SECTIONS à inclure (None = toutes).
    date_from/date_to (ISO AAAA-MM-JJ) : limite la feuille "Courts séjours"
    à cette période (le récap mensuel reste annuel)."""
    sections = set(sections) if sections else set(ALL_SECTIONS)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    # ---- Chambres ---------------------------------------------------
    if "rooms" in sections:
        ws = wb.create_sheet("Chambres")
        _header(ws, ["N° logement", "Type", "Surface (m²)", "État", "Occupant / client", "Commentaire", "Mis à jour"])
        for r in db.list_rooms():
            ws.append([r["room_no"], r["type"], r["surface_m2"], r["status"], r["occupant"], r["comment"], r["status_updated"]])

    # ---- Courts séjours -----------------------------------------------
    if "short_stays" in sections:
        ws = wb.create_sheet("Courts séjours")
        _header(ws, [
            "N° réservation", "Date résa", "Logement", "Client", "Téléphone", "Email", "Canal",
            "Arrivée", "Départ", "Nuits", "Pers.", "Dont exonérés", "Prix/nuit",
            "Montant hébergement", "Taxe de séjour due", "Total dû", "Commission %",
            "Net attendu hébergement", "Hébergement encaissé", "Taxe encaissée",
            "Reste à encaisser", "Statut", "Observations",
        ])
        stays = db.list_short_stays(date_from=date_from, date_to=date_to) if (date_from or date_to) else db.list_short_stays()
        for r in stays:
            t = calc.short_stay_totals(r)
            ws.append([
                r["reservation_no"], r["booking_date"], r["room_no"], r["client"], r["phone"], r["client_email"], r["channel"],
                r["arrival"], r["departure"], t["nights"], r["guests"], r["guests_exempt"], t["effective_nightly_price"],
                t["accommodation_amount"], t["tourist_tax_due"], t["total_due"], round(t["commission_pct"] * 100, 2),
                t["net_expected_accom"], r["accom_collected"], r["tax_collected"], t["balance_due"], t["status"], r["notes"],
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
                r["end_date"], r["monthly_rent"], r["monthly_charges"], calc.long_stay_total_monthly(r),
                r["payment_mode"], "En cours" if r["active"] else "Terminé", r["notes"],
            ])

    # ---- Récap mensuel ----------------------------------------------------
    if "monthly_recap" in sections:
        ws = wb.create_sheet("Récap mensuel")
        _header(ws, ["Mois", "Réservations", "Nuitées", "CA hébergement (€)", "Taxe due (€)", "Taxe encaissée (€)", "Hébergement encaissé (€)"])
        year = int(db.get_setting("year", "2026"))
        short_stays = db.list_short_stays()
        for month in range(1, 13):
            m = calc.monthly_recap(year, month, short_stays)
            ws.append([m["month"], m["reservations"], m["nights"], m["revenue"], m["tax_due"], m["tax_collected"], m["accom_collected"]])

    if not wb.sheetnames:
        wb.create_sheet("Export")

    wb.save(path)
