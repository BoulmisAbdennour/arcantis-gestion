"""Facture client au format français (reportlab), ou — pour un séjour
des invités de la direction — une attestation de mise à disposition
gracieuse, non facturée (voir calculations.short_stay_totals et
db.channel_is_owner_free).

Deux régimes de TVA pris en charge (réglage « vat_mode » dans
Paramètres > Facturation) :
  - "franchise" : montant unique avec la mention légale « TVA non
    applicable, art. 293 B du CGI » (micro-entreprise...) ;
  - "assujetti" : Prix HT / TVA / Total TTC, avec le taux réglé.

La taxe de séjour n'est jamais soumise à la TVA (c'est une taxe
collectée pour le compte de la commune, pas une prestation) : elle
apparaît toujours sur une ligne séparée, hors TVA.
"""
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT, TA_RIGHT

import calculations as calc
import db
import ui_common as uc

NAVY = colors.HexColor(uc.COLOR_PRIMARY)
MUTED = colors.HexColor(uc.COLOR_TEXT_MUTED)
BORDER = colors.HexColor(uc.COLOR_BORDER)
ROW_ALT = colors.HexColor("#F8F8FD")
OK = colors.HexColor(uc.COLOR_OK)
DANGER = colors.HexColor(uc.COLOR_DANGER)
OWNER = colors.HexColor(uc.COLOR_OWNER)

MARGIN = 20 * mm


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("InvTitle", parent=ss["Title"], fontName="Helvetica-Bold",
                           fontSize=20, textColor=NAVY, alignment=TA_LEFT, spaceAfter=0))
    ss.add(ParagraphStyle("InvMuted", parent=ss["Normal"], fontName="Helvetica",
                           fontSize=9, textColor=MUTED, leading=13))
    ss.add(ParagraphStyle("InvMutedRight", parent=ss["InvMuted"], alignment=TA_RIGHT))
    ss.add(ParagraphStyle("InvNormal", parent=ss["Normal"], fontName="Helvetica", fontSize=10, leading=14))
    ss.add(ParagraphStyle("InvBold", parent=ss["InvNormal"], fontName="Helvetica-Bold"))
    ss.add(ParagraphStyle("InvSection", parent=ss["Normal"], fontName="Helvetica-Bold",
                           fontSize=11, textColor=NAVY, spaceBefore=10, spaceAfter=4))
    ss.add(ParagraphStyle("InvLegal", parent=ss["Normal"], fontName="Helvetica",
                           fontSize=7.5, textColor=MUTED, leading=10))
    return ss


def _hotel_info():
    return {
        "name": db.get_setting("hotel_name", db.APP_NAME),
        "address": db.get_setting("hotel_address", ""),
        "siret": db.get_setting("hotel_siret", ""),
        "tva_number": db.get_setting("hotel_tva_number", ""),
        "phone": db.get_setting("hotel_phone", ""),
        "email": db.get_setting("hotel_email", ""),
        "vat_mode": db.get_setting("vat_mode", "franchise"),
        "vat_rate": float(db.get_setting("vat_rate", "10") or 10),
    }


def _header_block(ss, hotel, doc_title, doc_no, doc_date, period_txt, doc_subtitle=None):
    left_lines = [f"<b>{hotel['name']}</b>"]
    if hotel["address"]:
        left_lines.append(hotel["address"].replace("\n", "<br/>"))
    if hotel["siret"]:
        left_lines.append(f"SIRET : {hotel['siret']}")
    if hotel["tva_number"]:
        left_lines.append(f"N° TVA : {hotel['tva_number']}")
    if hotel["phone"]:
        left_lines.append(f"Tél. {hotel['phone']}")
    if hotel["email"]:
        left_lines.append(hotel["email"])
    left = Paragraph("<br/>".join(left_lines), ss["InvNormal"])

    subtitle_html = f"<font size=9 color='{uc.COLOR_TEXT_MUTED}'>{doc_subtitle}</font><br/>" if doc_subtitle else ""
    right = Paragraph(
        f"<font size=18 color='{uc.COLOR_PRIMARY}'><b>{doc_title}</b></font><br/>"
        f"{subtitle_html}"
        f"<font size=11><b>N° {doc_no}</b></font><br/>"
        f"Date d'émission : {doc_date}<br/>"
        f"Séjour : {period_txt}",
        ParagraphStyle("hdr", parent=ss["InvNormal"], alignment=TA_RIGHT, leading=14),
    )
    t = Table([[left, right]], colWidths=[95 * mm, 75 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return t


def _client_block(ss, stay):
    lines = [f"<b>{stay['client']}</b>"]
    if stay["client_address"]:
        lines.append(stay["client_address"].replace("\n", "<br/>"))
    if stay["client_email"]:
        lines.append(stay["client_email"])
    if stay["phone"]:
        lines.append(stay["phone"])
    return Paragraph(
        "<font color='%s'>Facturé à :</font><br/>%s" % (uc.COLOR_TEXT_MUTED, "<br/>".join(lines)),
        ss["InvNormal"],
    )


def _totals_table(ss, rows, highlight_last=True):
    """rows : liste de (libellé, montant) — le libellé est mis dans un
    Paragraph pour qu'il passe à la ligne proprement s'il est long (ex.
    la mention légale de franchise en base de TVA), plutôt que de
    déborder sur la colonne du montant."""
    last = len(rows) - 1
    body = [
        [
            Paragraph(label, ss["InvBold"] if highlight_last and i == last else ss["InvNormal"]),
            Paragraph(value, ParagraphStyle(
                f"tot{i}", parent=(ss["InvBold"] if highlight_last and i == last else ss["InvNormal"]),
                alignment=TA_RIGHT, fontSize=12 if (highlight_last and i == last) else 10,
            )),
        ]
        for i, (label, value) in enumerate(rows)
    ]
    t = Table(body, colWidths=[110 * mm, 45 * mm])
    style = [
        ("ALIGN", (0, 0), (0, -1), "LEFT"), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if highlight_last:
        style += [("LINEABOVE", (0, last), (-1, last), 1, NAVY), ("TOPPADDING", (0, last), (-1, last), 6)]
    t.setStyle(TableStyle(style))
    return t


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


def export_invoice(path, short_stay_id):
    """Génère soit une facture (client payant), soit une attestation de
    mise à disposition gracieuse (invités de la direction).
    Retourne (document_no, is_owner_free)."""
    stay = db.get_short_stay(short_stay_id)
    if stay is None:
        raise ValueError("Réservation introuvable.")
    if stay["cancelled"]:
        raise ValueError("Cette réservation est annulée : aucune facture ne peut être émise.")
    totals = calc.short_stay_totals(stay)
    hotel = _hotel_info()
    ss = _styles()
    story = []
    period_txt = f"{calc.fmt_date(stay['arrival'])} → {calc.fmt_date(stay['departure'])} ({totals['nights']} nuit(s))"

    if totals["is_owner_free"]:
        doc_no = f"ATT-{datetime.now().year}-{stay['id']:04d}"
        doc_date = datetime.now().strftime("%d/%m/%Y")
        story.append(_header_block(ss, hotel, "ATTESTATION", doc_no, doc_date, period_txt,
                                    doc_subtitle="Mise à disposition gracieuse"))
        story.append(Spacer(1, 8 * mm))
        story.append(_client_block(ss, stay))
        story.append(Spacer(1, 6 * mm))
        story.append(Paragraph(
            "Ce document atteste que le logement désigné ci-dessous a été mis à disposition "
            "<b>à titre gracieux par la direction</b>, sans contrepartie financière. "
            "Il ne constitue pas une facture.",
            ss["InvNormal"],
        ))
        story.append(Spacer(1, 6 * mm))
        rows = [["Désignation", "Montant"],
                [f"Hébergement — logement {stay['room_no'] or '—'} ({period_txt})", "0,00 €  (gracieux)"]]
        if totals["tourist_tax_due"]:
            rows.append(["Taxe de séjour due à la commune (non soumise à TVA)", uc.euros(totals["tourist_tax_due"])])
        t = Table(rows, colWidths=[120 * mm, 45 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), OWNER), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(t)
        if totals["tourist_tax_due"]:
            story.append(Spacer(1, 6 * mm))
            paid = "réglée" if totals["balance_due"] <= 0.009 else "restant due"
            story.append(Paragraph(
                f"Taxe de séjour {paid} : {uc.euros(totals['tourist_tax_due'])} "
                "(collectée pour le compte de la commune, indépendamment de la gratuité de l'hébergement).",
                ss["InvMuted"],
            ))
        doc_title = f"Attestation {doc_no}"
    else:
        doc_no, invoice_date_iso = db.get_or_create_invoice_number(short_stay_id)
        doc_date = calc.fmt_date(invoice_date_iso) or datetime.now().strftime("%d/%m/%Y")
        story.append(_header_block(ss, hotel, "FACTURE", doc_no, doc_date, period_txt))
        story.append(Spacer(1, 8 * mm))
        story.append(_client_block(ss, stay))
        story.append(Spacer(1, 8 * mm))

        assujetti = hotel["vat_mode"] == "assujetti"
        designation = f"Hébergement — logement {stay['room_no'] or '—'}<br/>{period_txt}"
        desig_style = ParagraphStyle("desig", parent=ss["InvNormal"], fontSize=9, leading=12)

        def desig(text):
            return Paragraph(text, desig_style)

        if assujetti:
            rate = hotel["vat_rate"] / 100
            ht = round(totals["accommodation_amount"] / (1 + rate), 2)
            vat_amount = round(totals["accommodation_amount"] - ht, 2)
            rows = [["Désignation", "Qté", "PU HT", "TVA", "Total TTC"],
                    [desig(designation), str(totals["nights"] or 1), uc.euros(round(ht / (totals["nights"] or 1), 2)),
                     f"{hotel['vat_rate']:.1f} %".replace(".", ","), uc.euros(totals["accommodation_amount"])]]
            if totals["tourist_tax_due"]:
                rows.append([desig("Taxe de séjour (non soumise à TVA)"), "", "", "—", uc.euros(totals["tourist_tax_due"])])
            table = Table(rows, colWidths=[65 * mm, 15 * mm, 25 * mm, 20 * mm, 30 * mm])
        else:
            rows = [["Désignation", "Qté", "Total"],
                    [desig(designation), str(totals["nights"] or 1), uc.euros(totals["accommodation_amount"])]]
            if totals["tourist_tax_due"]:
                rows.append([desig("Taxe de séjour (non soumise à TVA)"), "", uc.euros(totals["tourist_tax_due"])])
            table = Table(rows, colWidths=[100 * mm, 20 * mm, 35 * mm])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("ALIGN", (0, 0), (0, -1), "LEFT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(table)
        story.append(Spacer(1, 6 * mm))

        totals_rows = []
        if assujetti:
            totals_rows.append(["Total HT hébergement", uc.euros(ht)])
            totals_rows.append([f"TVA ({hotel['vat_rate']:.1f} %)".replace(".", ","), uc.euros(vat_amount)])
        else:
            totals_rows.append(["Hébergement (TVA non applicable, art. 293 B du CGI)", uc.euros(totals["accommodation_amount"])])
        if totals["tourist_tax_due"]:
            totals_rows.append(["Taxe de séjour (hors TVA)", uc.euros(totals["tourist_tax_due"])])
        totals_rows.append(["TOTAL FACTURE TTC", uc.euros(totals["total_due"])])
        story.append(_totals_table(ss, totals_rows))

        story.append(Spacer(1, 6 * mm))
        color = OK if totals["balance_due"] <= 0.009 else DANGER
        pay_rows = [
            ["Montant réglé", uc.euros(totals["total_collected"])],
            ["Reste dû", uc.euros(totals["balance_due"])],
        ]
        pay_table = Table(pay_rows, colWidths=[40 * mm, 40 * mm])
        pay_table.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), "Helvetica"), ("FONTSIZE", (0, 0), (-1, -1), 9.5),
            ("TEXTCOLOR", (1, 1), (1, 1), color), ("FONTNAME", (1, 1), (1, 1), "Helvetica-Bold"),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ]))
        story.append(pay_table)

        story.append(Spacer(1, 10 * mm))
        legal = []
        if not assujetti:
            legal.append("TVA non applicable, article 293 B du Code général des impôts.")
        elif hotel["tva_number"]:
            legal.append(f"N° de TVA intracommunautaire : {hotel['tva_number']}.")
        legal.append(
            "Facture payable comptant, sauf accord contraire. Aucun escompte pour paiement anticipé. "
            "En cas de retard de paiement, une pénalité égale à trois fois le taux d'intérêt légal ainsi qu'une "
            "indemnité forfaitaire de 40 € pour frais de recouvrement sont exigibles de plein droit "
            "(articles L441-10 et D441-5 du Code de commerce)."
        )
        story.append(Paragraph(" ".join(legal), ss["InvLegal"]))
        doc_title = f"Facture {doc_no}"

    doc = SimpleDocTemplate(
        path, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN, bottomMargin=22 * mm,
        title=doc_title, author=uc.APP_AUTHOR,
    )
    on_page = lambda c, d: _footer(c, d, hotel["name"])
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return doc_no, totals["is_owner_free"]
