"""Feuille de ménage : à cocher et à signer par la femme de chambre."""
from datetime import date, datetime
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Flowable, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import calculations as calc
import db
import floors
import ui_common as uc

INK = colors.HexColor(uc.COLOR_TEXT)
PRIMARY = colors.HexColor(uc.COLOR_PRIMARY)
MUTED = colors.HexColor(uc.COLOR_TEXT_MUTED)
LINE = colors.HexColor("#9CA3AF")
SOFT = colors.HexColor("#EEF2FF")
DANGER = colors.HexColor(uc.COLOR_DANGER)
MARGIN = 13 * mm
WIDTH = A4[0] - 2 * MARGIN
TASKS = ("Draps", "Salle de bain", "Sol")
COLS = [17 * mm, 45 * mm, 15 * mm, 15 * mm, 15 * mm, 17 * mm, 0]
COLS[-1] = WIDTH - sum(COLS)


class CheckBox(Flowable):
    """Case vide à cocher au stylo."""

    def __init__(self, size=4.6 * mm, weight=0.9):
        super().__init__()
        self.width = self.height = size
        self.weight = weight
        self.hAlign = "CENTER"

    def draw(self):
        self.canv.setLineWidth(self.weight)
        self.canv.setStrokeColor(INK)
        self.canv.rect(0, 0, self.width, self.height)


def _styles():
    base = getSampleStyleSheet()["Normal"]

    def style(name, **kw):
        return ParagraphStyle(name, parent=base, **{"fontName": "Helvetica", "textColor": INK, **kw})
    return {
        "room": style("room", fontName="Helvetica-Bold", fontSize=14, leading=16, alignment=TA_CENTER),
        "todo": style("todo", fontSize=9.5, leading=11.5),
        "head": style("head", fontName="Helvetica-Bold", fontSize=8, leading=9.5, alignment=TA_CENTER,
                      textColor=colors.white),
        "floor": style("floor", fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=PRIMARY),
        "small": style("small", fontSize=8.5, leading=11, textColor=MUTED),
        "field": style("field", fontSize=10, leading=13.5),
    }


def housekeeping_rooms(day=None, include_stayovers=False, only_floors=None):
    """Ce qu'il y a à faire : [(étage, [dict(room, kind, note, arrival)])].
    kind : "clean" (ménage complet) ou "stay" (recouche, client en place)."""
    day = day or date.today()
    iso = day.isoformat()
    arrivals, departures = {}, set()
    for s in db.list_short_stays(date_from=iso, date_to=iso):
        if s["arrival"] == iso:
            arrivals[s["room_no"]] = s["client"]
        if s["departure"] == iso:
            departures.add(s["room_no"])
    for s in db.list_long_stays():
        if s["active"] and s["arrival"] == iso:
            arrivals.setdefault(s["room_no"], s["occupant"])
        if s["departure"] == iso:
            departures.add(s["room_no"])
    result = []
    for floor, rooms in floors.group_by_floor(db.list_rooms()):
        if only_floors is not None and floor not in only_floors:
            continue
        items = []
        for r in rooms:
            no = r["room_no"]
            if r["status"] == "Libre et sale":
                items.append({"room": r, "kind": "clean", "arrival": arrivals.get(no),
                              "note": "Départ aujourd'hui" if no in departures else ""})
            elif include_stayovers and r["status"] == "Occupée":
                items.append({"room": r, "kind": "stay", "arrival": None, "note": ""})
        # À faire en premier : les chambres attendues aujourd'hui.
        items.sort(key=lambda i: (i["kind"] == "stay", not i["arrival"]))
        if items:
            result.append((floor, items))
    return result


def _table(rows, st, extra=()):
    head = [Paragraph(t, st["head"]) for t in ("Chambre", "À faire") + TASKS + ("TERMINÉ", "Remarques")]
    table = Table([head] + rows, colWidths=COLS, repeatRows=1, rowHeights=[9 * mm] + [None] * len(rows))
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, LINE), ("BOX", (0, 0), (-1, -1), 0.9, INK),
        ("BACKGROUND", (5, 1), (5, -1), SOFT), ("TOPPADDING", (0, 1), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 5), ("LEFTPADDING", (1, 0), (1, -1), 5),
        ("ALIGN", (2, 1), (5, -1), "CENTER"), *extra,
    ]))
    return table


def _row(room, todo, st):
    return ([Paragraph(escape(room["room_no"]), st["room"]), Paragraph(todo, st["todo"])]
            + [CheckBox() for _ in TASKS] + [CheckBox(6.2 * mm, 1.4), Paragraph(escape(room["comment"] or ""), st["small"])])


def _todo(item, types):
    r = item["room"]
    kind = types.get(r["type"], r["type"]) + (" · PMR" if r["pmr"] else "")
    if item["kind"] == "stay":
        return f"<b>Recouche</b> (client en place)<br/><font size=8 color='{uc.COLOR_TEXT_MUTED}'>{escape(kind)}</font>"
    text = "<b>Ménage complet</b>"
    if item["note"]:
        text += f"<br/>{item['note']}"
    if item["arrival"]:
        text += f"<br/><font color='{uc.COLOR_DANGER}'><b>ARRIVÉE AUJOURD'HUI</b></font>"
    return text + f"<br/><font size=8 color='{uc.COLOR_TEXT_MUTED}'>{escape(kind)}</font>"


def _signature(st, name):
    def box(title, who):
        return Paragraph(f"<b>{title}</b><br/><br/>Nom : {who}<br/><br/>Date et heure : ........................"
                         "<br/><br/>Signature :", st["field"])
    dots = "......................................"
    table = Table([[box("Femme de chambre", escape(name) if name else dots), box("Contrôle (réception)", dots)]],
                  colWidths=[WIDTH / 2] * 2, rowHeights=[46 * mm])
    table.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.9, INK), ("LINEAFTER", (0, 0), (0, -1), 0.5, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 7),
    ]))
    return KeepTogether([
        Spacer(1, 5 * mm),
        Paragraph("Chambres terminées : ............ sur ............<br/>"
                  "Chambres non faites (n° et raison) : " + "." * 96,
                  st["field"]),
        Spacer(1, 4 * mm), table])


def export_housekeeping(path, housekeeper="", include_stayovers=False, only_floors=None, page_per_floor=False):
    """page_per_floor : une feuille signée par étage, pour partager le travail
    entre plusieurs personnes."""
    calc.sync_all_rooms_occupancy()
    st = _styles()
    types = {t["code"]: t["label"] for t in db.list_room_types()}
    hotel = db.get_setting("hotel_name", db.APP_NAME)
    today = date.today()
    groups = housekeeping_rooms(today, include_stayovers, only_floors)
    housekeeper = (housekeeper or "").strip()
    days = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")

    everything = [i for _, items in groups for i in items]
    n_clean = sum(1 for i in everything if i["kind"] == "clean")
    n_urgent = sum(1 for i in everything if i["arrival"])
    n_stay = len(everything) - n_clean

    def intro(items):
        clean = sum(1 for i in items if i["kind"] == "clean")
        urgent = sum(1 for i in items if i["arrival"])
        text = f"<b>{clean} ménage(s) complet(s)</b>"
        if include_stayovers:
            text += f" &nbsp;·&nbsp; <b>{len(items) - clean} recouche(s)</b>"
        if urgent:
            text += f" &nbsp;·&nbsp; <font color='{uc.COLOR_DANGER}'><b>{urgent} à faire en premier (arrivée aujourd'hui)</b></font>"
        who = escape(housekeeper) if housekeeper else "................................................"
        fields = Table([[Paragraph(f"Femme de chambre : <b>{who}</b>", st["field"]),
                         Paragraph("Début : ........... h &nbsp;&nbsp; Fin : ........... h", st["field"])]],
                       colWidths=[WIDTH * 0.62, WIDTH * 0.38])
        fields.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        return [Paragraph(text, st["field"]), Spacer(1, 2 * mm), fields,
                Paragraph("Cochez chaque tâche faite, puis « Terminé » quand la chambre est prête. "
                          "Notez dans « Remarques » ce qui manque ou ne marche pas.", st["small"]), Spacer(1, 3 * mm)]

    story = [] if page_per_floor and groups else intro(everything)
    for n, (floor, items) in enumerate(groups):
        if page_per_floor:
            if n:
                story.append(PageBreak())
            story += intro(items)
        rows = [_row(i["room"], _todo(i, types), st) for i in items]
        urgent = [("LINEBEFORE", (0, k), (0, k), 4, DANGER) for k, i in enumerate(items, start=1) if i["arrival"]]
        table = _table(rows, st, urgent)
        title = Paragraph(f"{floors.floor_label(floor)} — {len(items)} chambre(s)", st["floor"])
        title.keepWithNext = True
        story += [title, Spacer(1, 1.5 * mm), table, Spacer(1, 5 * mm)]
        if page_per_floor:
            story.append(_signature(st, housekeeper))
    if not groups:
        story += [Paragraph("Aucune chambre à nettoyer actuellement.", st["field"]), Spacer(1, 6 * mm)]

    staff = db.list_staff_rooms()
    if staff:
        if page_per_floor and groups:
            story.append(PageBreak())
        rows = [_row(r, f"<b>{escape(calc.staff_room_text(r))}</b>", st) for r in staff]
        story.append(KeepTogether([Paragraph("Chambre du personnel", st["floor"]), Spacer(1, 1.5 * mm), _table(rows, st)]))
    if not page_per_floor or not groups or staff:
        story.append(_signature(st, housekeeper))

    def on_page(canvas, doc):
        w, h = A4
        canvas.saveState()
        canvas.setFillColor(INK)
        canvas.setFont("Helvetica-Bold", 17)
        canvas.drawString(MARGIN, h - 15 * mm, "Feuille de ménage")
        canvas.setFont("Helvetica-Bold", 12)
        canvas.drawRightString(w - MARGIN, h - 15 * mm, f"{days[today.weekday()].capitalize()} {calc.fmt_date(today)}")
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN, h - 20 * mm, hotel)
        canvas.drawRightString(w - MARGIN, h - 20 * mm, f"Imprimée à {datetime.now().strftime('%H:%M')}")
        canvas.setStrokeColor(PRIMARY)
        canvas.setLineWidth(1.4)
        canvas.line(MARGIN, h - 22.5 * mm, w - MARGIN, h - 22.5 * mm)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(MARGIN, 8 * mm, uc.APP_CREDIT)
        canvas.drawRightString(w - MARGIN, 8 * mm, f"Page {doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(
        # 6 points : marge intérieure ajoutée par reportlab.
        path, pagesize=A4, leftMargin=MARGIN - 6, rightMargin=MARGIN - 6, topMargin=27 * mm, bottomMargin=14 * mm,
        title=f"Feuille de ménage {calc.fmt_date(today)}", author=uc.APP_AUTHOR,
    ).build(story, onFirstPage=on_page, onLaterPages=on_page)
    return {"clean": n_clean, "stay": n_stay, "urgent": n_urgent}
