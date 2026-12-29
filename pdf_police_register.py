"""Registre des voyageurs (reportlab) : liste des clients courts séjours
sur une période, avec les informations d'identité, à présenter en cas de
contrôle (registre de police / fiche de voyageur, article R611-42 du
CESEDA pour les établissements d'hébergement touristique)."""
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_RIGHT

import db
import ui_common as uc

NAVY = colors.HexColor(uc.COLOR_PRIMARY)
MUTED = colors.HexColor(uc.COLOR_TEXT_MUTED)
BORDER = colors.HexColor(uc.COLOR_BORDER)
HEADER_BG = colors.HexColor(uc.COLOR_PRIMARY)

MARGIN = 14 * mm


def _footer(canvas, doc, hotel_name):
    canvas.saveState()
    w, h = landscape(A4)
    canvas.setFillColor(MUTED)
    canvas.setFont("Helvetica", 8)
    canvas.drawString(MARGIN, 10 * mm, uc.APP_CREDIT)
    canvas.drawRightString(w - MARGIN, 10 * mm, hotel_name)
    canvas.restoreState()


def export_police_register(path, date_from, date_to):
    """date_from / date_to : période (ISO AAAA-MM-JJ), mêmes bornes que
    db.list_short_stays (séjours recoupant la période)."""
    hotel_name = db.get_setting("hotel_name", db.APP_NAME)
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("PRTitle", parent=ss["Title"], fontName="Helvetica-Bold",
                           fontSize=16, textColor=NAVY, alignment=TA_RIGHT))
    ss.add(ParagraphStyle("PRMuted", parent=ss["Normal"], fontName="Helvetica", fontSize=9, textColor=MUTED))

    period_txt = f"du {uc.iso_to_display(date_from)} au {uc.iso_to_display(date_to)}" if date_from and date_to else "toute la base"
    story = []
    left = Paragraph(f"<b>{hotel_name}</b>", ss["Normal"])
    right = Paragraph(
        f"<font size=16 color='{uc.COLOR_PRIMARY}'><b>REGISTRE DES VOYAGEURS</b></font>"
        f"<br/><font size=9 color='{uc.COLOR_TEXT_MUTED}'>Arrivées {period_txt}</font>",
        ParagraphStyle("hdr", parent=ss["Normal"], alignment=TA_RIGHT, leading=14),
    )
    header = Table([[left, right]], colWidths=[90 * mm, 177 * mm])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(header)
    story.append(Spacer(1, 8 * mm))

    rows = db.list_short_stays(date_from=date_from, date_to=date_to)
    rows = sorted(rows, key=lambda r: (r["arrival"] or "", r["client"] or ""))

    table_rows = [["Arrivée", "Départ", "Logt", "Nom", "Nationalité", "Date de naissance", "N° pièce d'identité"]]
    for r in rows:
        table_rows.append([
            uc.iso_to_display(r["arrival"]), uc.iso_to_display(r["departure"]), r["room_no"] or "",
            r["client"] or "", r["client_nationality"] or "", uc.iso_to_display(r["client_birthdate"]) or "",
            r["client_id_number"] or "",
        ])
    if len(table_rows) == 1:
        table_rows.append(["—", "—", "—", "Aucune réservation sur cette période", "", "", ""])

    # Un tableau par page : bien plus rapide qu'un seul très long tableau.
    head, body, start, size = table_rows[0], table_rows[1:], 0, 16
    while start < len(body):
        table = Table([head] + body[start:start + size],
                      colWidths=[24 * mm, 24 * mm, 18 * mm, 55 * mm, 40 * mm, 32 * mm, 44 * mm])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("GRID", (0, 0), (-1, -1), 0.3, BORDER), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(uc.COLOR_BG)]),
        ]))
        if start:
            story.append(PageBreak())
        story.append(table)
        start, size = start + size, 23
    story.append(Spacer(1, 8 * mm))
    story.append(Paragraph(
        "Nationalité, date de naissance et n° de pièce d'identité ne sont imprimés que lorsqu'ils ont été "
        "renseignés dans la réservation (champs facultatifs, à remplir notamment pour les clients étrangers).",
        ss["PRMuted"],
    ))

    doc = SimpleDocTemplate(
        path, pagesize=landscape(A4), leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN, bottomMargin=18 * mm,
        title="Registre des voyageurs", author=uc.APP_AUTHOR,
    )
    on_page = lambda c, d: _footer(c, d, hotel_name)
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
