"""Export d'un rapport PDF professionnel (reportlab).

Un seul document, prêt à imprimer ou à transmettre, qui regroupe : la
situation du jour (KPI), l'état des chambres, les courts séjours, les
longs séjours et le récapitulatif mensuel. Chaque page porte le nom de
l'établissement, la pagination et la mention de l'auteur du programme.
"""
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak,
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT

import calculations as calc
import db
import ui_common as uc

NAVY = colors.HexColor(uc.COLOR_PRIMARY)
NAVY_LIGHT = colors.HexColor(uc.COLOR_PRIMARY_LIGHT)
GOLD = colors.HexColor(uc.COLOR_GOLD)
MUTED = colors.HexColor(uc.COLOR_TEXT_MUTED)
BORDER = colors.HexColor(uc.COLOR_BORDER)
ROW_ALT = colors.HexColor("#F1F5F9")
OK = colors.HexColor(uc.COLOR_OK)
WARN = colors.HexColor(uc.COLOR_WARN)
DANGER = colors.HexColor(uc.COLOR_DANGER)
OWNER = colors.HexColor(uc.COLOR_OWNER)

ALL_SECTIONS = ("rooms", "short_stays", "long_stays", "monthly_recap")
SECTION_LABELS = {
    "rooms": "Chambres",
    "short_stays": "Courts séjours",
    "long_stays": "Longs séjours",
    "monthly_recap": "Récapitulatif mensuel",
}

PAGE_SIZE = landscape(A4)
MARGIN = 16 * mm
ROWS_PER_PAGE = 24


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("ArcTitle", parent=ss["Title"], fontName="Helvetica-Bold",
                           fontSize=18, textColor=NAVY, alignment=TA_LEFT, spaceAfter=0))
    ss.add(ParagraphStyle("ArcSubtitle", parent=ss["Normal"], fontName="Helvetica",
                           fontSize=10, textColor=MUTED, alignment=TA_LEFT))
    ss.add(ParagraphStyle("ArcSection", parent=ss["Heading2"], fontName="Helvetica-Bold",
                           fontSize=13, textColor=NAVY, spaceBefore=14, spaceAfter=6))
    ss.add(ParagraphStyle("ArcCell", parent=ss["Normal"], fontName="Helvetica", fontSize=8, leading=10))
    ss.add(ParagraphStyle("ArcCellBold", parent=ss["Normal"], fontName="Helvetica-Bold", fontSize=8, leading=10))
    return ss


def _on_page(canvas, doc, hotel_name):
    canvas.saveState()
    w, h = PAGE_SIZE
    # Bandeau d'en-tête
    canvas.setFillColor(NAVY)
    canvas.rect(0, h - 14 * mm, w, 14 * mm, stroke=0, fill=1)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 12)
    canvas.drawString(MARGIN, h - 9.5 * mm, hotel_name)
    canvas.setFont("Helvetica", 9)
    canvas.drawRightString(w - MARGIN, h - 9.5 * mm,
                            datetime.now().strftime("Rapport généré le %d/%m/%Y à %H:%M"))
    # Pied de page
    canvas.setFillColor(MUTED)
    canvas.setFont("Helvetica", 8)
    canvas.drawString(MARGIN, 8 * mm, uc.APP_CREDIT)
    canvas.drawRightString(w - MARGIN, 8 * mm, f"Page {doc.page}")
    canvas.setStrokeColor(BORDER)
    canvas.line(MARGIN, 11 * mm, w - MARGIN, 11 * mm)
    canvas.restoreState()


def _table(data, col_widths, header_bg=NAVY, align=None, zebra=True):
    t = Table(data, colWidths=col_widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), header_bg),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if zebra:
        for i in range(1, len(data)):
            if i % 2 == 0:
                style.append(("BACKGROUND", (0, i), (-1, i), ROW_ALT))
    if align:
        for col, a in align.items():
            style.append(("ALIGN", (col, 0), (col, -1), a))
    t.setStyle(TableStyle(style))
    return t


def _status_color(status):
    if status.startswith("Direction"):
        return OWNER
    if status == "Annulée":
        return MUTED
    if status == "Soldé":
        return OK
    if status == "Partiellement encaissé":
        return WARN
    return DANGER


def export_pdf(path, sections=None, date_from=None, date_to=None):
    """sections : sous-ensemble de ALL_SECTIONS à inclure (None = toutes).
    date_from/date_to (ISO AAAA-MM-JJ) : limite la liste détaillée des
    courts séjours à cette période (le récapitulatif mensuel reste lui
    toujours annuel, sur l'année de suivi réglée dans Paramètres)."""
    sections = set(sections) if sections else set(ALL_SECTIONS)
    hotel_name = db.get_setting("hotel_name", db.APP_NAME)
    year = int(db.get_setting("year", str(datetime.now().year)))
    ss = _styles()
    story = []

    rooms = db.list_rooms()
    short_stays = db.list_short_stays(date_from=date_from, date_to=date_to, include_cancelled=True) \
        if "short_stays" in sections else []
    n_active = db.count_short_stays()
    long_stays = db.list_long_stays()
    snap = calc.occupancy_snapshot(rooms)

    # ---- Page de garde / synthèse ---------------------------------------
    story.append(Paragraph(hotel_name, ss["ArcTitle"]))
    period_txt = "toute la période" if not (date_from or date_to) else (
        f"du {calc.fmt_date(date_from) or '…'} au {calc.fmt_date(date_to) or '…'}"
    )
    story.append(Paragraph(
        f"Rapport de gestion — {', '.join(SECTION_LABELS[s].lower() for s in ALL_SECTIONS if s in sections)} "
        f"({period_txt})",
        ss["ArcSubtitle"],
    ))
    story.append(Spacer(1, 8 * mm))

    kpi_specs = [
        ("Taux d'occupation", f"{snap['occupancy_rate']:.1f} %".replace(".", ","), uc.COLOR_PRIMARY),
        ("Logements", str(snap["total_rooms"]), uc.COLOR_PRIMARY_LIGHT),
        ("Courts séjours", str(n_active), uc.COLOR_GOLD),
        ("Longs séjours actifs", str(sum(1 for l in long_stays if l["active"])), uc.COLOR_OWNER),
    ]
    kpi_row = Table(
        [[Paragraph(
            f"<font size=9 color='{uc.COLOR_TEXT_MUTED}'>{label}</font><br/><font size=20 color='{color}'><b>{value}</b></font>",
            ss["Normal"],
        ) for label, value, color in kpi_specs]],
        colWidths=[60 * mm] * 4, rowHeights=[20 * mm],
    )
    kpi_row.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER), ("INNERGRID", (0, 0), (-1, -1), 0.6, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(kpi_row)
    story.append(Spacer(1, 6 * mm))

    status_rows = [["État", "Studios", "2 pièces", "Total"]]
    for status, counts in sorted(snap["by_status"].items(), key=lambda kv: -kv[1]["total"]):
        status_rows.append([status, str(counts["ST"]), str(counts["2P"]), str(counts["total"])])
    story.append(Paragraph("Répartition des chambres par état", ss["ArcSection"]))
    story.append(_table(status_rows, [90 * mm, 50 * mm, 50 * mm, 50 * mm],
                         align={1: "CENTER", 2: "CENTER", 3: "CENTER"}))

    # ---- Chambres --------------------------------------------------------
    if "rooms" in sections:
        story.append(PageBreak())
        story.append(Paragraph("État des chambres", ss["ArcSection"]))
        room_rows = [["N°", "Type", "Surface (m²)", "État", "Occupant / client", "Commentaire"]]
        for r in rooms:
            room_rows.append([
                r["room_no"], r["type"], f"{r['surface_m2']:.1f}".replace(".", ",") if r["surface_m2"] else "",
                r["status"], r["occupant"] or "", r["comment"] or "",
            ])
        story.append(_table(room_rows, [22 * mm, 18 * mm, 24 * mm, 36 * mm, 50 * mm, 90 * mm],
                             align={0: "CENTER", 1: "CENTER", 2: "CENTER"}))

    # ---- Courts séjours ----------------------------------------------------
    if "short_stays" in sections:
        story.append(PageBreak())
        story.append(Paragraph("Courts séjours", ss["ArcSection"]))
        if date_from or date_to:
            story.append(Paragraph(f"Période : {period_txt}", ss["ArcSubtitle"]))
            story.append(Spacer(1, 2 * mm))
        ss_head = ["Arrivée", "Départ", "Nuits", "Logement", "Client", "Canal", "Montant", "Taxe", "Encaissé", "Reste dû", "Statut"]
        ss_rows, statuses = [], []
        tot_amount = tot_tax = tot_collected = tot_due = 0.0
        owner_nights = 0
        for r in short_stays:
            t = calc.short_stay_totals(r)
            tot_amount += t["accommodation_amount"]
            tot_tax += t["tourist_tax_due"]
            tot_collected += t["total_collected"]
            tot_due += t["balance_due"]
            if t["is_owner_free"] and not r["cancelled"]:
                owner_nights += t["nights"]
            statuses.append(t["status"])
            ss_rows.append([
                calc.fmt_date(r["arrival"]), calc.fmt_date(r["departure"]), str(t["nights"]),
                r["room_no"], r["client"] or "", r["channel"] or "",
                uc.euros(t["accommodation_amount"]), uc.euros(t["tourist_tax_due"]),
                uc.euros(t["total_collected"]), uc.euros(t["balance_due"]), t["status"],
            ])
        ss_rows.append(["", "", "", "", "", "TOTAL",
                         uc.euros(tot_amount), uc.euros(tot_tax), uc.euros(tot_collected), uc.euros(tot_due), ""])
        # Un tableau par page : reportlab ralentit énormément sur un tableau de
        # plusieurs milliers de lignes.
        for start in range(0, len(ss_rows), ROWS_PER_PAGE):
            chunk = ss_rows[start:start + ROWS_PER_PAGE]
            ss_table = _table([ss_head] + chunk, [20 * mm, 20 * mm, 14 * mm, 20 * mm, 38 * mm, 28 * mm, 24 * mm, 20 * mm, 24 * mm, 22 * mm, 30 * mm],
                              align={2: "CENTER", 6: "RIGHT", 7: "RIGHT", 8: "RIGHT", 9: "RIGHT"})
            extra_style = [("FONTNAME", (10, 1), (10, -1), "Helvetica-Bold")]
            for i, status in enumerate(statuses[start:start + ROWS_PER_PAGE], start=1):
                extra_style.append(("TEXTCOLOR", (10, i), (10, i), _status_color(status)))
            if start + ROWS_PER_PAGE >= len(ss_rows):
                extra_style += [("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"), ("LINEABOVE", (0, -1), (-1, -1), 1, NAVY)]
            ss_table.setStyle(TableStyle(extra_style))
            if start:
                story.append(PageBreak())
            story.append(ss_table)
        if owner_nights:
            story.append(Spacer(1, 3 * mm))
            story.append(Paragraph(
                f"Dont {owner_nights} nuitée(s) d'invités de la direction (gratuites, non comprises dans le chiffre d'affaires ci-dessus).",
                ss["ArcSubtitle"],
            ))

    # ---- Longs séjours -----------------------------------------------------
    if "long_stays" in sections:
        story.append(PageBreak())
        story.append(Paragraph("Longs séjours", ss["ArcSection"]))
        ls_rows = [["Logement", "Occupant", "Arrivée", "Loyer", "Charges", "Total mensuel", "Statut"]]
        for r in long_stays:
            ls_rows.append([
                r["room_no"], r["occupant"] or "", calc.fmt_date(r["arrival"]) or "En place",
                uc.euros(r["monthly_rent"]), uc.euros(r["monthly_charges"]),
                uc.euros(calc.long_stay_total_monthly(r)), "En cours" if r["active"] else "Terminé",
            ])
        story.append(_table(ls_rows, [24 * mm, 48 * mm, 26 * mm, 26 * mm, 26 * mm, 30 * mm, 26 * mm],
                             align={2: "CENTER", 3: "RIGHT", 4: "RIGHT", 5: "RIGHT", 6: "CENTER"}))

    # ---- Récapitulatif mensuel ----------------------------------------------
    if "monthly_recap" in sections:
        story.append(PageBreak())
        story.append(Paragraph(f"Récapitulatif mensuel {year}", ss["ArcSection"]))
        rec_rows = [["Mois", "Réservations", "Nuitées", "CA hébergement", "Taxe due", "Taxe encaissée", "Hébergement encaissé", "Annul.", "Conservé sur annul."]]
        ann_res = ann_nights = ann_rev = ann_tax_due = ann_tax_col = ann_accom_col = ann_cancel = ann_kept = 0
        for m in calc.yearly_recap(year):
            ann_res += m["reservations"]
            ann_nights += m["nights"]
            ann_rev += m["revenue"]
            ann_tax_due += m["tax_due"]
            ann_tax_col += m["tax_collected"]
            ann_accom_col += m["accom_collected"]
            ann_cancel += m["cancellations"]
            ann_kept += m["cancel_kept"]
            rec_rows.append([
                m["month"], str(m["reservations"]), str(m["nights"]),
                uc.euros(m["revenue"]), uc.euros(m["tax_due"]), uc.euros(m["tax_collected"]), uc.euros(m["accom_collected"]),
                str(m["cancellations"]), uc.euros(m["cancel_kept"]),
            ])
        rec_rows.append([
            "TOTAL ANNÉE", str(ann_res), str(ann_nights),
            uc.euros(ann_rev), uc.euros(ann_tax_due), uc.euros(ann_tax_col), uc.euros(ann_accom_col),
            str(ann_cancel), uc.euros(ann_kept),
        ])
        rec_table = _table(rec_rows, [28 * mm, 24 * mm, 20 * mm, 34 * mm, 28 * mm, 32 * mm, 40 * mm, 18 * mm, 36 * mm],
                            align={1: "CENTER", 2: "CENTER", 3: "RIGHT", 4: "RIGHT", 5: "RIGHT", 6: "RIGHT", 7: "CENTER", 8: "RIGHT"})
        last = len(rec_rows) - 1
        rec_table.setStyle(TableStyle([("FONTNAME", (0, last), (-1, last), "Helvetica-Bold"),
                                        ("LINEABOVE", (0, last), (-1, last), 1, NAVY),
                                        ("BACKGROUND", (0, last), (-1, last), ROW_ALT)]))
        story.append(rec_table)

    doc = SimpleDocTemplate(
        path, pagesize=PAGE_SIZE,
        leftMargin=MARGIN, rightMargin=MARGIN, topMargin=20 * mm, bottomMargin=16 * mm,
        title=f"Rapport {hotel_name}", author=uc.APP_AUTHOR,
    )
    on_page = lambda canvas, d: _on_page(canvas, d, hotel_name)
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
