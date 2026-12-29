"""Boîte de dialogue d'export : choisir le format, le contenu et la
période avant de générer le rapport PDF et/ou le classeur Excel, plutôt
qu'un unique bouton qui exportait toujours tout."""
import calendar
import tkinter as tk
from tkinter import ttk, filedialog
from datetime import date, datetime

import db
import exporter
import pdf_exporter
import ui_common as uc

SECTIONS = [
    ("rooms", "Chambres — état des logements"),
    ("short_stays", "Courts séjours — liste détaillée des réservations"),
    ("long_stays", "Longs séjours — conventions en cours"),
    ("monthly_recap", "Récapitulatif mensuel (année de suivi)"),
]


class ExportOptionsDialog(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Exporter un rapport")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        outer = ttk.Frame(self, padding=18)
        outer.pack(fill="both", expand=True)

        uc.section_title(outer, "Format").pack(anchor="w")
        self.format_var = tk.StringVar(value="pdf")
        fmt_fr = ttk.Frame(outer)
        fmt_fr.pack(anchor="w", pady=(6, 14))
        ttk.Radiobutton(fmt_fr, text="Rapport PDF (prêt à imprimer ou transmettre)",
                        variable=self.format_var, value="pdf").pack(anchor="w")
        ttk.Radiobutton(fmt_fr, text="Classeur Excel (données brutes, pour retraitement)",
                        variable=self.format_var, value="xlsx").pack(anchor="w", pady=(4, 0))
        ttk.Radiobutton(fmt_fr, text="Les deux (deux fichiers générés)",
                        variable=self.format_var, value="both").pack(anchor="w", pady=(4, 0))

        uc.section_title(outer, "Contenu à inclure").pack(anchor="w")
        self.section_vars = {}
        sec_fr = ttk.Frame(outer)
        sec_fr.pack(anchor="w", pady=(6, 14))
        for code, label in SECTIONS:
            var = tk.BooleanVar(value=True)
            ttk.Checkbutton(sec_fr, text=label, variable=var).pack(anchor="w", pady=1)
            self.section_vars[code] = var

        uc.section_title(outer, "Période (courts séjours)").pack(anchor="w")
        period_fr = ttk.Frame(outer)
        period_fr.pack(anchor="w", pady=(6, 14))
        self.period_var = tk.StringVar(value="month")
        ttk.Radiobutton(period_fr, text="Toute la base", variable=self.period_var,
                        value="all", command=self._toggle_custom).pack(anchor="w")
        ttk.Radiobutton(period_fr, text="Mois en cours", variable=self.period_var,
                        value="month", command=self._toggle_custom).pack(anchor="w", pady=(4, 0))
        ttk.Radiobutton(period_fr, text="Plage personnalisée :", variable=self.period_var,
                        value="custom", command=self._toggle_custom).pack(anchor="w", pady=(4, 0))
        self.custom_fr = ttk.Frame(period_fr)
        self.custom_fr.pack(anchor="w", padx=(22, 0), pady=(4, 0))
        ttk.Label(self.custom_fr, text="Du").pack(side="left")
        self.date_from = uc.DateField(self.custom_fr, initial="")
        self.date_from.pack(side="left", padx=(4, 10))
        ttk.Label(self.custom_fr, text="au").pack(side="left")
        self.date_to = uc.DateField(self.custom_fr, initial="")
        self.date_to.pack(side="left", padx=(4, 0))
        self._toggle_custom()

        btns = ttk.Frame(outer)
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="Annuler", command=self.destroy).pack(side="right")
        uc.accent_button(btns, "Enregistrer...", self._generate).pack(side="right", padx=(0, 8))
        uc.accent_button(btns, "Imprimer", self._print).pack(side="right", padx=(0, 8))

        uc.center_window(self, parent.winfo_toplevel())

    def _toggle_custom(self):
        state = "normal" if self.period_var.get() == "custom" else "disabled"
        for child in self.custom_fr.winfo_children():
            try:
                child.entry.configure(state=state)
            except AttributeError:
                pass

    def _date_range(self):
        choice = self.period_var.get()
        if choice == "all":
            return None, None
        if choice == "month":
            today = date.today()
            start = today.replace(day=1)
            end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
            return start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")
        if not self.date_from.is_valid(required=False) or not self.date_to.is_valid(required=False):
            uc.warn("Export", "Dates de la plage personnalisée invalides (format JJ/MM/AAAA).")
            return False
        return self.date_from.get_iso(), self.date_to.get_iso()

    def _too_long(self, sections, date_range):
        """Un PDF de plusieurs centaines de pages : confirmer d'abord."""
        n = db.count_short_stays(*date_range) if "short_stays" in sections else 0
        pages = n // pdf_exporter.ROWS_PER_PAGE
        return pages > 100 and not uc.confirm(
            "Rapport très long",
            f"Cette période contient {n} réservations, soit environ {pages} pages. La création peut prendre "
            "plusieurs minutes.\n\nPour un long historique, le classeur Excel est plus pratique. Continuer ?",
        )

    def _print(self):
        """Impression directe du rapport PDF, quel que soit le format coché."""
        sections = {code for code, var in self.section_vars.items() if var.get()}
        if not sections:
            uc.warn("Export", "Sélectionnez au moins un contenu à inclure.")
            return
        date_range = self._date_range()
        if date_range is False or self._too_long(sections, date_range):
            return
        if uc.print_pdf("Impression du rapport", lambda path: pdf_exporter.export_pdf(
                path, sections=sections, date_from=date_range[0], date_to=date_range[1])):
            self.destroy()

    def _generate(self):
        sections = {code for code, var in self.section_vars.items() if var.get()}
        if not sections:
            uc.warn("Export", "Sélectionnez au moins un contenu à inclure.")
            return
        date_range = self._date_range()
        if date_range is False:
            return
        date_from, date_to = date_range
        fmt = self.format_var.get()
        if fmt != "xlsx" and self._too_long(sections, date_range):
            return

        stamp = datetime.now().strftime("%Y-%m-%d")
        created = []
        try:
            if fmt in ("pdf", "both"):
                path = filedialog.asksaveasfilename(
                    title="Enregistrer le rapport PDF", defaultextension=".pdf",
                    initialfile=f"Rapport Arcantis {stamp}.pdf",
                    filetypes=[("Document PDF", "*.pdf")],
                )
                if not path:
                    return
                pdf_exporter.export_pdf(path, sections=sections, date_from=date_from, date_to=date_to)
                created.append(path)
            if fmt in ("xlsx", "both"):
                path = filedialog.asksaveasfilename(
                    title="Enregistrer le classeur Excel", defaultextension=".xlsx",
                    initialfile=f"Export Arcantis {stamp}.xlsx",
                    filetypes=[("Classeur Excel", "*.xlsx")],
                )
                if not path:
                    if not created:
                        return
                else:
                    exporter.export_workbook(path, sections=sections, date_from=date_from, date_to=date_to)
                    created.append(path)
        except Exception as exc:  # noqa: BLE001 - on veut afficher l'erreur à l'utilisateur
            uc.error("Export", f"Échec de l'export :\n{exc}")
            return

        if created:
            uc.info("Export terminé", "Fichier(s) créé(s) :\n" + "\n".join(created))
            self.destroy()
