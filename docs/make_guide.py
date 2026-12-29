"""Construit le guide PDF : python docs/make_guide.py [fichier.pdf]
Les captures de docs/screenshots ne montrent que des données fictives."""
import os
import sys

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    BaseDocTemplate, Frame, Image, KeepTogether, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import ui_common as uc  # noqa: E402

PRIMARY, INK = colors.HexColor(uc.COLOR_PRIMARY), colors.HexColor(uc.COLOR_TEXT)
MUTED, SOFT = colors.HexColor(uc.COLOR_TEXT_MUTED), colors.HexColor("#EEF2FF")
W = A4[0] - 36 * mm


def style(name, **kw):
    return ParagraphStyle(name, **{"fontName": "Helvetica", "fontSize": 10.5, "leading": 15, "textColor": INK, **kw})


H1 = style("H1", fontName="Helvetica-Bold", fontSize=18, leading=23, textColor=PRIMARY, spaceAfter=8)
H2 = style("H2", fontName="Helvetica-Bold", fontSize=12.5, leading=16, spaceBefore=10, spaceAfter=4, keepWithNext=1)
P = style("P", spaceAfter=6)
LI = style("LI", leftIndent=16, bulletIndent=2, spaceAfter=3)
CAP = style("CAP", fontSize=8.5, leading=11, textColor=MUTED, spaceAfter=8)
CELL = style("CELL", fontSize=9.5, leading=12.5)


def steps(*items):
    return [Paragraph(t, LI, bulletText=f"{i}.") for i, t in enumerate(items, start=1)]


def bullets(*items):
    return [Paragraph(t, LI, bulletText="•") for t in items]


def shot(name, caption, width=W, max_height=112 * mm):
    path = os.path.join(HERE, "screenshots", name + ".png")
    w, h = ImageReader(path).getSize()
    height = width * h / w
    if height > max_height:
        width, height = width * max_height / height, max_height
    img = Table([[Image(path, width, height)]], colWidths=[width + 4])
    img.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#C7D2FE")),
                             ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                             ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    return KeepTogether([Spacer(1, 3 * mm), img, Spacer(1, 1.5 * mm), Paragraph(caption, CAP)])


def note(text):
    t = Table([[Paragraph(text, CELL)]], colWidths=[W])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), SOFT), ("LINEBEFORE", (0, 0), (0, -1), 3, PRIMARY),
                           ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 7),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    return KeepTogether([Spacer(1, 2 * mm), t, Spacer(1, 3 * mm)])


def grid(rows, widths):
    t = Table([[Paragraph(f"<b>{c}</b>" if i == 0 else c, CELL) for c in r] for i, r in enumerate(rows)],
              colWidths=[W * w for w in widths], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C7D2FE")), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return [t, Spacer(1, 4 * mm)]


CHAPTERS = [
    ("Nouveautés de la version 1.3", [
        *bullets(
            "<b>Plan des étages</b> : pour une réservation, une fenêtre montre les chambres étage par étage, avec leur état. Un clic suffit.",
            "<b>Étages 1 à 4</b> : quand les travaux d'un étage sont finis, ses chambres s'ajoutent en une fois.",
            "<b>Feuille de ménage</b> refaite : cases à cocher, remarques, signature. La réception note ensuite les chambres faites en un clic.",
            "<b>État des chambres</b> : il suit les réservations tout seul, même si le programme était fermé.",
            "<b>Copie hors du PC</b> : sur une clé USB ou un autre disque, à l'ouverture et à la fermeture.",
            "<b>Longs séjours</b> : date de départ, et alerte quand la durée prévue est dépassée.",
            "<b>Vitesse</b> : testé avec 150 000 réservations, soit 3 ans avec 138 chambres pleines chaque nuit.",
        )]),
    ("Installer la mise à jour", [
        Paragraph("Vos données sont dans le fichier <b>arcantis.db</b>. On remplace <b>seulement</b> le programme, jamais ce fichier.", P),
        *steps("Fermez le programme sur le PC de la réception.",
               "Copiez <b>arcantis.db</b> sur une clé USB, par sécurité.",
               "Renommez l'ancien <b>GestionArcantis.exe</b> en <b>GestionArcantis-ancien.exe</b>.",
               "Copiez le nouveau <b>GestionArcantis.exe</b> dans le même dossier, à côté de arcantis.db.",
               "Lancez-le. Il fait d'abord une copie de sécurité dans le dossier « Sauvegardes ».",
               "Vérifiez que vos dernières réservations sont là, puis l'état des chambres."),
        note("Si le programme dit qu'aucune donnée n'a été trouvée, répondez <b>Non</b> et fermez-le : il n'est pas dans le bon dossier."),
        Paragraph("Tout de suite après", H2),
        *steps("<b>Paramètres &gt; Sauvegarde</b> : choisissez la clé USB qui recevra la copie de vos données.",
               "<b>Longs séjours</b> : regardez les conventions « À vérifier » et notez les départs."),
        Paragraph("Windows peut afficher un avertissement au premier lancement, car le programme n'est pas signé : "
                  "« Informations complémentaires », puis « Exécuter quand même ».", P)]),
    ("Accueil", [
        Paragraph("La situation du jour : occupation, arrivées, départs, taxe de séjour, et le cahier de liaison pour les consignes entre collègues.", P),
        shot("01-accueil", "L'accueil. En bas, le bandeau indique la dernière sauvegarde hors du PC (en jaune : à régler ou clé absente).")]),
    ("Faire une réservation", [
        *steps("<b>Courts séjours &gt; Nouvelle réservation...</b>",
               "Indiquez les dates, puis cliquez sur <b>Choisir...</b> à côté de « Logement ».",
               "Choisissez l'étage, puis la chambre. Les dates se corrigent aussi dans cette fenêtre.",
               "Cliquez sur <b>Choisir ce logement</b> (ou double-cliquez sur la chambre).",
               "Complétez le client, le canal, le prix, puis <b>Enregistrer</b>."),
        shot("09-plan-etages", "Le plan des étages. Chaque onglet indique le nombre de chambres disponibles pour ces dates."),
        *grid([["Couleur", "Signification"],
               ["Vert — Disponible", "Libre pour toutes les nuits demandées. « Ménage à faire » s'affiche si elle n'est pas prête aujourd'hui."],
               ["Orange — À vérifier", "Hors service, en option, ou état mis à la main. Le programme demande confirmation."],
               ["Rouge — Occupée / Réservée", "Déjà prise sur ces dates, avec le client et la période. Elle ne peut pas être choisie."]], [.3, .7]),
        Paragraph("Les filtres « Type », « Disponibles seulement » et « Accessibles PMR » réduisent la liste.", P),
        shot("14-reservation", "Le formulaire : sous le logement, l'étage, le type et la disponibilité se mettent à jour tout seuls.", max_height=100 * mm)]),
    ("Retrouver une réservation", [
        Paragraph("Le jour en cours est toujours en haut : arrivées, départs, clients présents.", P),
        shot("03-courts-sejours", "La liste des courts séjours."),
        *bullets("<b>Rechercher</b> : nom, chambre, téléphone ou numéro, sur toutes les années.",
                 "<b>Aller au</b> : tapez une date, puis Entrée.",
                 "<b>Afficher plus</b> : en bas d'une section, charge 150 lignes de plus.",
                 "<b>Afficher &gt; À encaisser</b> : tous les séjours commencés qui ne sont pas entièrement réglés, avec le total."),
        note("Client parti plus tôt ou qui prolonge : changez la <b>date de départ</b> dans la réservation. La chambre suit toute seule. "
             "Client qui annule : « Annuler la réservation... », pas « Supprimer ».")]),
    ("Chambres", [
        shot("02-chambres", "L'onglet Chambres, avec filtre par état et par étage."),
        Paragraph("L'état se met à jour tout seul", H2),
        *grid([["Situation", "État affiché"],
               ["Réservation à venir", "Réservée"], ["Client arrivé", "Occupée"],
               ["Jour du départ (dès minuit)", "Libre et sale"],
               ["Départ et arrivée le même jour", "Libre et sale jusqu'au ménage, puis Occupée"],
               ["Ménage noté", "Libre et propre"],
               ["HS (hors service)", "Ne change jamais tout seul"]], [.45, .55]),
        Paragraph("<b>Plan des étages...</b> montre la même vue que pour une réservation ; un double-clic ouvre la fiche de la chambre. "
                  "Pour une chambre en panne, choisissez l'état <b>HS</b> et écrivez la raison en commentaire.", P)]),
    ("Ouvrir un étage après travaux", [
        Paragraph("Les 96 chambres des étages 1 à 4 sont déjà connues du programme, mais elles restent invisibles tant que vous ne les ouvrez pas.", P),
        *steps("<b>Chambres &gt; Étages en travaux...</b>", "Cliquez sur l'étage terminé. Toutes ses chambres sont cochées.",
               "Décochez celles qui ne sont pas prêtes : vous les ouvrirez plus tard.",
               "Vérifiez le type. Tout est en « Studio » au départ : cochez seulement les 2 pièces, puis cliquez sur « 2 pièces ».",
               "Choisissez l'état : « À nettoyer » (conseillé) ou « Déjà propre ».",
               "Cliquez sur <b>Ouvrir ... chambre(s) à la vente</b>."),
        shot("10-ouvrir-etage", "Les étages en travaux. Les chambres PMR sont 108, 208, 308 et 408.", max_height=95 * mm),
        note("<b>Chambre 322</b> : c'est la chambre du personnel. Elle n'est pas mise en vente avec le 3e étage. Pour la louer, ouvrez sa fiche "
             "(« Modifier... ») et décochez « Chambre du personnel »."),
        Paragraph("En cas d'erreur, cochez les chambres et cliquez sur <b>Remettre en travaux...</b>. C'est refusé si un client y est attendu ou présent.", P)]),
    ("Ménage", [
        Paragraph("1. Imprimer la feuille", H2),
        Paragraph("<b>Chambres &gt; Ménage...</b> : écrivez le nom de la femme de chambre, choisissez les étages, puis <b>Imprimer</b>.", P),
        *bullets("<b>Ajouter les chambres occupées</b> : pour les recouches (client en place).",
                 "<b>Une feuille signée par étage</b> : si plusieurs personnes se partagent le travail."),
        shot("11-menage", "Préparer la feuille.", width=W * .62),
        Paragraph("2. Sur la feuille", H2),
        Paragraph("Les chambres attendues aujourd'hui sont en premier, en rouge. La femme de chambre coche <b>Draps</b>, <b>Salle de bain</b>, "
                  "<b>Sol</b>, puis <b>Terminé</b>. Elle note les problèmes dans « Remarques », puis signe en bas. La réception contrôle et signe aussi.", P),
        shot("13-feuille-menage", "La feuille imprimée.", max_height=118 * mm),
        Paragraph("3. Au retour de la feuille", H2),
        Paragraph("Dans la même fenêtre, onglet <b>2. Noter les chambres faites</b> : cochez les chambres terminées, puis <b>Ménage fait</b>. "
                  "Elles passent en « Libre et propre », avec le nom et la date.", P),
        shot("12-menage-fait", "Noter les chambres faites.", width=W * .62)]),
    ("Longs séjours", [
        shot("15-convention", "Une convention : logement, loyer et encaissements mois par mois.", max_height=90 * mm),
        *bullets("<b>Départ (si connu)</b> : remplissez-le quand le locataire annonce son départ. Ce jour-là, la convention se termine et la chambre passe en « Libre et sale ».",
                 "Sans date de départ, la chambre reste occupée, même si la durée prévue est dépassée.",
                 "<b>À vérifier</b> dans la liste : la durée prévue est dépassée. Prolongation ou départ ?",
                 "<b>Attestation d'hébergement...</b> : document à imprimer, signer et tamponner.")]),
    ("Récapitulatifs, factures et registre", [
        shot("05-recapitulatifs", "Les récapitulatifs du jour et du mois.", max_height=90 * mm),
        *bullets("<b>Facture...</b> (Courts séjours) : PDF, impression ou e-mail. Remplissez d'abord Paramètres &gt; Facturation.",
                 "<b>Registre de police...</b> (Courts séjours) : clients d'une période.",
                 "<b>Déclaration taxe de séjour...</b> (Récap mensuel) : chiffres à recopier pour la commune.",
                 "<b>Fichier &gt; Exporter un rapport...</b> : PDF ou Excel. Pour plusieurs années, prenez Excel : un PDF ferait des milliers de pages.")]),
    ("Sauvegarde", [
        shot("16-sauvegarde", "Paramètres > Sauvegarde.", max_height=95 * mm),
        *bullets("<b>Sur le PC</b> : une copie par jour, 30 copies gardées.",
                 "<b>Hors du PC</b> : choisissez une clé USB ou un autre disque. C'est la seule protection si le PC tombe en panne ou est volé.",
                 "<b>Restaurer</b> : reprend une ancienne copie. Les données actuelles sont mises à l'abri avant."),
        note("Laissez la clé branchée. Le bandeau du bas passe en jaune si la copie du jour n'est pas faite.")]),
    ("En cas de problème", [
        *grid([["Problème", "Solution"],
               ["« Déjà ouvert »", "Le programme tourne déjà : cherchez-le dans la barre des tâches."],
               ["Aucune donnée trouvée", "Répondez Non, fermez : l'exe n'est pas à côté de arcantis.db."],
               ["La chambre reste « Occupée »", "Le séjour n'est pas fini : changez la date de départ dans la réservation."],
               ["Une chambre n'apparaît pas", "Son étage n'est pas ouvert (Étages en travaux...), ou un filtre est actif."],
               ["Bandeau jaune en bas", "Branchez la clé USB, ou réglez Paramètres &gt; Sauvegarde."],
               ["L'impression ne part pas", "Le document s'ouvre : appuyez sur Ctrl + P."],
               ["Revenir à l'ancienne version", "Fermez, puis lancez GestionArcantis-ancien.exe. Les données restent lisibles."],
               ["Message d'erreur", "Envoyez le fichier erreur.log, à côté du programme, au support."]], [.35, .65])]),
]


class Guide(BaseDocTemplate):
    def afterFlowable(self, flowable):
        if getattr(flowable, "chapter", None):
            self.canv.bookmarkPage(flowable.chapter)
            self.canv.addOutlineEntry(flowable.getPlainText(), flowable.chapter, 0)
            self.notify("TOCEntry", (0, flowable.getPlainText(), self.page, flowable.chapter))


def on_page(canvas, doc):
    w, h = A4
    canvas.saveState()
    if doc.page == 1:
        canvas.setFillColor(PRIMARY)
        canvas.rect(0, h * .45, w, h * .55, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 34)
        canvas.drawString(22 * mm, h * .70, "Arcantis Gestion")
        canvas.setFont("Helvetica", 18)
        canvas.drawString(22 * mm, h * .70 - 13 * mm, "Guide d'utilisation")
        canvas.setFont("Helvetica", 12)
        canvas.drawString(22 * mm, h * .70 - 24 * mm, f"Version {uc.APP_VERSION} — décembre 2026")
        canvas.setFillColor(INK)
        canvas.drawString(22 * mm, h * .36, "Pour l'équipe de réception et la direction")
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 9)
        canvas.drawString(22 * mm, h * .36 - 7 * mm, "Les noms et montants des captures d'écran sont fictifs.")
        canvas.drawString(22 * mm, 14 * mm, uc.APP_CREDIT)
    else:
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(18 * mm, 10 * mm, f"Arcantis Gestion {uc.APP_VERSION} — Guide d'utilisation")
        canvas.drawRightString(w - 18 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def build(path):
    doc = Guide(path, pagesize=A4, title="Guide d'utilisation - Arcantis Gestion", author=uc.APP_AUTHOR)
    doc.addPageTemplates(PageTemplate("p", [Frame(18 * mm - 6, 16 * mm, W + 12, A4[1] - 34 * mm)], onPage=on_page))
    toc = TableOfContents(levelStyles=[style("TOC", fontSize=12, leading=23)], dotsMinLevel=0)
    story = [PageBreak(), Paragraph("Sommaire", H1), toc]
    for n, (title, content) in enumerate(CHAPTERS, start=1):
        heading = Paragraph(f"{n}. {title}", H1)
        heading.chapter = f"c{n}"
        story += [PageBreak(), heading, *content]
    doc.multiBuild(story)


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "Guide d'utilisation.pdf")
