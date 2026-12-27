"""Déclaration de taxe de séjour (reportlab) : récapitulatif mensuel des
nuitées taxables et du montant collecté, prêt à reporter dans la
déclaration en ligne ou papier demandée par la commune. Ce n'est pas un
formulaire officiel normalisé (il n'en existe pas d'unique au niveau
national) : juste les chiffres déjà calculés par le programme, mis en
forme pour être recopiés ou joints facilement."""
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_RIGHT

import calculations as calc
import db
import ui_common as uc

NAVY = colors.HexColor(uc.COLOR_PRIMARY)
MUTED = colors.HexColor(uc.COLOR_TEXT_MUTED)
BORDER = colors.HexColor(uc.COLOR_BORDER)
HEADER_BG = colors.HexColor(uc.COLOR_PRIMARY)

MARGIN = 20 * mm
MONTH_NAMES = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août",
               "Septembre", "Octobre", "Novembre", "Décembre"]


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("TTTitle", parent=ss["Title"], fontName="Helvetica-Bold",
                           fontSize=16, textColor=NAVY, alignment=TA_RIGHT))
    ss.add(ParagraphStyle("TTNormal", parent=ss["Normal"], fontName="Helvetica", fontSize=10, leading=14))
    ss.add(ParagraphStyle("TTMuted", parent=ss["Normal"], fontName="Helvetica", fontSize=9, textColor=MUTED, leading=13))
    return ss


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


def export_tourist_tax_declaration(path, year):
    hotel_name = db.get_setting("hotel_name", db.APP_NAME)
    hotel_address = db.get_setting("hotel_address", "")
    tax_rate = db.tourist_tax_rate()
    ss = _styles()
    story = []

    left = Paragraph(
        f"<b>{hotel_name}</b>" + (f"<br/>{hotel_address}" if hotel_address else ""),
        ss["TTNormal"],
    )
    right = Paragraph(
        f"<font size=16 color='{uc.COLOR_PRIMARY}'><b>DÉCLARATION DE<br/>TAXE DE SÉJOUR</b></font>"
        f"<br/><font size=9 color='{uc.COLOR_TEXT_MUTED}'>Année {year} — tarif {tax_rate:.2f} €/pers./nuit</font>",
        ParagraphStyle("hdr", parent=ss["TTNormal"], alignment=TA_RIGHT, leading=14),
    )
    header = Table([[left, right]], colWidths=[90 * mm, 80 * mm])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(header)
    story.append(Spacer(1, 12 * mm))

    short_stays = db.list_short_stays()
    rows = [["Mois", "Nuitées taxables*", "Taxe due", "Taxe encaissée"]]
    totals = {"nights": 0, "tax_due": 0.0, "tax_collected": 0.0}
    for m in range(1, 13):
        r = calc.monthly_recap(year, m, short_stays)
        totals["nights"] += r["taxable_nights"]
        totals["tax_due"] += r["tax_due"]
        totals["tax_collected"] += r["tax_collected"]
        rows.append([MONTH_NAMES[m - 1], str(r["taxable_nights"]), uc.euros(r["tax_due"]), uc.euros(r["tax_collected"])])
    rows.append(["TOTAL ANNÉE", str(totals["nights"]), uc.euros(totals["tax_due"]), uc.euros(totals["tax_collected"])])

    table = Table(rows, colWidths=[50 * mm, 40 * mm, 40 * mm, 40 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"), ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor(uc.COLOR_BG)),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(table)
    story.append(Spacer(1, 10 * mm))

    story.append(Paragraph(
        "* Nombre de personnes non exonérées × nombre de nuits. Les réservations annulées ne sont pas comptées.<br/><br/>"
        "Ce document reprend les nuitées et montants de taxe de séjour calculés par le programme à partir "
        "des réservations enregistrées (arrivées de l'année indiquée). Il ne remplace pas le formulaire "
        "officiel de la commune : les chiffres ci-dessus sont destinés à être recopiés dans la déclaration "
        "demandée par la collectivité (en ligne ou papier).",
        ss["TTMuted"],
    ))

    doc = SimpleDocTemplate(
        path, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN, bottomMargin=22 * mm,
        title=f"Déclaration taxe de séjour {year}", author=uc.APP_AUTHOR,
    )
    on_page = lambda c, d: _footer(c, d, hotel_name)
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
