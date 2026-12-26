"""Onglet 'Récapitulatifs' : recap journalier et recap mensuel."""
import tkinter as tk
from tkinter import ttk, filedialog

import calculations as calc
import db
import ui_common as uc

MONTH_NAMES = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre"]


class RecapsFrame(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)
        self.daily = DailyRecapFrame(nb)
        self.monthly = MonthlyRecapFrame(nb)
        nb.add(self.daily, text="Récap journalier")
        nb.add(self.monthly, text="Récap mensuel")

    def refresh(self):
        self.daily.refresh()
        self.monthly.refresh()


class DailyRecapFrame(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", padx=16, pady=16)
        ttk.Label(toolbar, text="Date :").pack(side="left")
        self.date_field = uc.DateField(toolbar, initial=uc.today_display())
        self.date_field.pack(side="left", padx=(4, 8))
        uc.accent_button(toolbar, "Calculer", self.refresh).pack(side="left")

        self.grid_frame = ttk.Frame(self)
        self.grid_frame.pack(fill="x", padx=16, pady=8)
        for col in range(4):
            self.grid_frame.grid_columnconfigure(col, weight=1, uniform="recap")
        self.refresh()

    def refresh(self):
        for w in self.grid_frame.winfo_children():
            w.destroy()
        if not self.date_field.is_valid():
            return
        recap = calc.daily_recap(self.date_field.get_iso())
        cards = [
            ("Arrivées", str(recap["arrivals"]), "courts séjours", uc.COLOR_OK, "kpi_arrival"),
            ("Départs", str(recap["departures"]), "courts séjours", uc.COLOR_DANGER, "kpi_departure"),
            ("Logements occupés", str(recap["occupied_short"]), "courts séjours", uc.COLOR_PRIMARY_LIGHT, "kpi_short"),
            ("CA hébergement", uc.euros(recap["ca_nuitee"]), "nuitée du jour", uc.COLOR_TEAL, "kpi_revenue"),
            ("Taxe de séjour", uc.euros(recap["taxe_nuitee"]), "nuitée du jour", uc.COLOR_GOLD, "kpi_tax"),
            ("CA réservations", uc.euros(recap["ca_arrivees"]), "arrivées ce jour", uc.COLOR_TEAL, "kpi_revenue"),
            ("Taxe de séjour due", uc.euros(recap["taxe_arrivees_due"]), "arrivées du jour", uc.COLOR_GOLD, "kpi_tax"),
        ]
        for i, (label, value, sub, color, icon) in enumerate(cards):
            c = uc.kpi_card(self.grid_frame, label, value, sub, accent=color, icon=icon)
            c.grid(row=i // 4, column=i % 4, sticky="nsew", padx=(0, 6), pady=(0, 6))


class MonthlyRecapFrame(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", padx=16, pady=16)
        ttk.Label(toolbar, text="Année :").pack(side="left")
        self.year_var = tk.StringVar(value=db.get_setting("year", "2026"))
        ttk.Entry(toolbar, textvariable=self.year_var, width=8).pack(side="left", padx=(4, 16))
        uc.accent_button(toolbar, "Calculer", self.refresh).pack(side="left")
        ttk.Button(toolbar, text="Déclaration taxe de séjour...", command=self._export_declaration).pack(
            side="right")

        columns = ("month", "reservations", "nights", "revenue", "tax_due", "tax_collected", "accom_collected")
        headers = ["Mois", "Résa.", "Nuitées", "CA hébergement", "Taxe due", "Taxe encaissée", "Hébergement encaissé"]
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=13)
        for c, h in zip(columns, headers):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=130, anchor="center" if c != "month" else "w")
        self.tree.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        self.tree.tag_configure("total", font=uc.FONT_BOLD)
        self.tree.tag_configure("odd", background="#F8FAFC")
        uc.enable_row_hover(self.tree)

        uc.section_title(self, "CA hébergement par mois").pack(anchor="w", padx=16, pady=(8, 0))
        self.chart = uc.BarChart(self, height=140)
        self.chart.pack(fill="x", padx=16, pady=(4, 16))

        self.refresh()

    def refresh(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        try:
            year = int(self.year_var.get())
        except ValueError:
            return
        short_stays = db.list_short_stays()
        totals = {"reservations": 0, "nights": 0, "revenue": 0.0, "tax_due": 0.0, "tax_collected": 0.0, "accom_collected": 0.0}
        revenue_by_month = []
        for m in range(1, 13):
            r = calc.monthly_recap(year, m, short_stays)
            for k in totals:
                totals[k] += r[k]
            revenue_by_month.append(r["revenue"])
            self.tree.insert("", "end", values=(
                MONTH_NAMES[m - 1], r["reservations"], r["nights"], uc.euros(r["revenue"]),
                uc.euros(r["tax_due"]), uc.euros(r["tax_collected"]), uc.euros(r["accom_collected"]),
            ), tags=("odd",) if m % 2 == 0 else ())
        self.tree.insert("", "end", values=(
            "Total année", totals["reservations"], totals["nights"], uc.euros(totals["revenue"]),
            uc.euros(totals["tax_due"]), uc.euros(totals["tax_collected"]), uc.euros(totals["accom_collected"]),
        ), tags=("total",))
        self.chart.set_data(
            [m[:1] for m in ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"]],
            revenue_by_month, color=uc.COLOR_TEAL, value_fmt=lambda v: f"{v:.0f}€" if v else "",
        )

    def _export_declaration(self):
        try:
            year = int(self.year_var.get())
        except ValueError:
            uc.warn("Déclaration", "Année invalide.")
            return
        path = filedialog.asksaveasfilename(
            title="Enregistrer la déclaration de taxe de séjour", defaultextension=".pdf",
            initialfile=f"Declaration taxe de sejour {year}.pdf", filetypes=[("Document PDF", "*.pdf")],
        )
        if not path:
            return
        try:
            import pdf_tourist_tax
            pdf_tourist_tax.export_tourist_tax_declaration(path, year)
        except Exception as exc:  # noqa: BLE001
            uc.error("Déclaration", f"Échec de la génération :\n{exc}")
            return
        uc.info("Document créé", f"Fichier créé :\n{path}")
