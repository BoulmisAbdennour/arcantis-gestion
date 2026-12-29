"""Attestation d'hébergement pour un long séjour (reportlab) : document
administratif courant (CAF, préfecture, banque, employeur...) qui atteste
qu'une personne réside dans l'établissement. Prête à imprimer, puis à
signer et tamponner (cachet) par le directeur / responsable de
l'établissement — ce document n'est jamais signé électroniquement : la
signature et le cachet restent manuscrits.
"""
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT, TA_RIGHT, TA_JUSTIFY

import calculations as calc
import db
import ui_common as uc

NAVY = colors.HexColor(uc.COLOR_PRIMARY)
MUTED = colors.HexColor(uc.COLOR_TEXT_MUTED)
BORDER = colors.HexColor(uc.COLOR_BORDER)

MARGIN = 22 * mm


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("AttTitle", parent=ss["Title"], fontName="Helvetica-Bold",
                           fontSize=16, textColor=NAVY, alignment=TA_RIGHT, spaceAfter=0))
    ss.add(ParagraphStyle("AttNormal", parent=ss["Normal"], fontName="Helvetica", fontSize=11, leading=16))
    ss.add(ParagraphStyle("AttJustify", parent=ss["AttNormal"], alignment=TA_JUSTIFY))
    ss.add(ParagraphStyle("AttMuted", parent=ss["Normal"], fontName="Helvetica", fontSize=9, textColor=MUTED, leading=13))
    ss.add(ParagraphStyle("AttMutedRight", parent=ss["AttMuted"], alignment=TA_RIGHT))
    ss.add(ParagraphStyle("AttBold", parent=ss["AttNormal"], fontName="Helvetica-Bold"))
    return ss


def _hotel_info():
    return {
        "name": db.get_setting("hotel_name", db.APP_NAME),
        "address": db.get_setting("hotel_address", ""),
        "city": db.get_setting("hotel_city", ""),
        "director_name": db.get_setting("hotel_director_name", ""),
    }


def _footer(canvas, doc, hotel_name):
    canvas.saveState()
    w, h = A4
    canvas.setFillColor(MUTED)
    canvas.setFont("Helvetica", 8)
    canvas.drawString(MARGIN, 12 * mm, uc.APP_CREDIT)
    canvas.drawRightString(w - MARGIN, 12 * mm, hotel_name)
    canvas.setStrokeColor(BORDER)
    canvas.line(MARGIN, 15 * mm, w - MARGIN, 15 * mm)
    canvas.restoreState()


def export_accommodation_attestation(path, long_stay_id):
    """Génère l'attestation d'hébergement pour une convention de long
    séjour. Retourne la référence du document."""
    stay = db.get_long_stay(long_stay_id)
    if stay is None:
        raise ValueError("Convention introuvable.")
    hotel = _hotel_info()
    ss = _styles()
    story = []

    ref = f"HEB-{datetime.now().year}-{stay['id']:04d}"
    today_txt = datetime.now().strftime("%d/%m/%Y")

    # ---- en-tête -----------------------------------------------------
    left_lines = [f"<b>{hotel['name']}</b>"]
    if hotel["address"]:
        left_lines.append(hotel["address"].replace("\n", "<br/>"))
    left = Paragraph("<br/>".join(left_lines), ss["AttNormal"])
    right = Paragraph(
        f"<font size=16 color='{uc.COLOR_PRIMARY}'><b>ATTESTATION<br/>D'HÉBERGEMENT</b></font>"
        f"<br/><font size=9 color='{uc.COLOR_TEXT_MUTED}'>Réf. {ref} — {today_txt}</font>",
        ParagraphStyle("hdr", parent=ss["AttNormal"], alignment=TA_RIGHT, leading=14),
    )
    header = Table([[left, right]], colWidths=[90 * mm, 80 * mm])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(header)
    story.append(Spacer(1, 14 * mm))

    # ---- corps ---------------------------------------------------------
    director = hotel["director_name"] or "____________________________"
    address_txt = hotel["address"] or "____________________________"
    story.append(Paragraph(
        f"Je soussigné(e), <b>{director}</b>, directeur(trice) / responsable de l'établissement "
        f"<b>{hotel['name']}</b>, situé {address_txt}, atteste par la présente que :",
        ss["AttJustify"],
    ))
    story.append(Spacer(1, 8 * mm))

    arrival_txt = calc.fmt_date(stay["arrival"]) if stay["arrival"] else None
    rows = [
        ["Nom et prénom de l'occupant(e)", stay["occupant"] or "—"],
        ["Logement occupé", f"N° {stay['room_no']}" if stay["room_no"] else "—"],
        ["Adresse d'hébergement", address_txt],
        ["Hébergé(e) depuis le", arrival_txt or "non renseigné"],
    ]
    if stay["active"]:
        rows.append(["Situation actuelle", "Hébergement en cours à la date de ce document"])
    else:
        end = stay["departure"] or stay["end_date"]
        end_txt = calc.fmt_date(end) if end else today_txt
        rows.append(["Situation actuelle", f"Hébergement terminé le {end_txt}"])
    table = Table(rows, colWidths=[65 * mm, 105 * mm])
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 10.5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(table)
    story.append(Spacer(1, 10 * mm))

    story.append(Paragraph(
        "La présente attestation est établie à la demande de l'intéressé(e), pour servir et valoir ce que de droit.",
        ss["AttJustify"],
    ))
    story.append(Spacer(1, 16 * mm))

    city = hotel["city"] or "____________________"
    story.append(Paragraph(f"Fait à {city}, le {today_txt}", ss["AttNormal"]))
    story.append(Spacer(1, 18 * mm))

    sign_rows = [[
        Paragraph("<b>Signature du directeur / responsable</b>", ss["AttNormal"]),
        Paragraph("<b>Cachet de l'établissement</b>", ss["AttNormal"]),
    ], [Spacer(1, 22 * mm), Spacer(1, 22 * mm)]]
    sign_table = Table(sign_rows, colWidths=[80 * mm, 80 * mm])
    sign_table.setStyle(TableStyle([
        ("BOX", (1, 0), (1, 1), 0.6, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(sign_table)

    doc = SimpleDocTemplate(
        path, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN, bottomMargin=22 * mm,
        title=f"Attestation d'hébergement {stay['occupant']}", author=uc.APP_AUTHOR,
    )
    on_page = lambda c, d: _footer(c, d, hotel["name"])
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return ref
