"""Onglet 'Accueil' : indicateurs du jour."""
import tkinter as tk
from tkinter import ttk

import calculations as calc
import db
import ui_common as uc
import ui_handover


class DashboardFrame(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self._build()
        self.refresh()

    def _build(self):
        header = ttk.Frame(self)
        header.pack(fill="x", padx=16, pady=(16, 8))
        ttk.Label(header, text="Tableau de bord", font=uc.FONT_TITLE).pack(side="left")

        date_fr = ttk.Frame(header)
        date_fr.pack(side="right")
        ttk.Label(date_fr, text="Date :").pack(side="left")
        self.date_field = uc.DateField(date_fr, initial=uc.today_display())
        self.date_field.pack(side="left", padx=(4, 8))
        ttk.Button(date_fr, text="Actualiser", command=self.refresh).pack(side="left")

        self.handover = ui_handover.HandoverFrame(self)
        self.handover.pack(fill="x", padx=16, pady=(0, 6))

        self.kpi_frame = ttk.Frame(self)
        self.kpi_frame.pack(fill="x", padx=10, pady=8)

        uc.section_title(self, "Logements par état").pack(anchor="w", padx=16, pady=(8, 6))
        self.status_frame = ttk.Frame(self)
        self.status_frame.pack(fill="x", padx=16)

        uc.section_title(self, "Arrivées / départs du jour").pack(anchor="w", padx=16, pady=(10, 6))
        columns = ("type", "room", "client", "phone", "channel")
        headers = ["", "Logt", "Client", "Téléphone", "Canal"]
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=8, selectmode="none")
        for c, h in zip(columns, headers):
            self.tree.heading(c, text=h)
        self.tree.column("type", width=90, anchor="center")
        self.tree.column("room", width=60, anchor="center")
        self.tree.column("client", width=220)
        self.tree.column("phone", width=120)
        self.tree.column("channel", width=120)
        uc.pack_with_scrollbar(self.tree, padx=16, pady=(0, 10))
        self.tree.tag_configure("arrivee", foreground="#16a34a")
        self.tree.tag_configure("depart", foreground="#dc2626")
        uc.enable_row_hover(self.tree)

    def refresh(self):
        # Garantit un état des logements toujours à jour avec les
        # réservations, même sans modification explicite (ex. une arrivée
        # ou un départ du jour qui survient pendant que le programme
        # reste ouvert).
        calc.sync_all_rooms_occupancy()
        self.handover.refresh()
        for w in self.kpi_frame.winfo_children():
            w.destroy()
        for w in self.status_frame.winfo_children():
            w.destroy()
        for row in self.tree.get_children():
            self.tree.delete(row)

        if not self.date_field.is_valid():
            return
        ref_iso = self.date_field.get_iso()
        ref_date = calc.parse_date(ref_iso)

        short_stays = db.list_short_stays(date_from=ref_iso, date_to=ref_iso)
        long_stays = db.list_long_stays(active_only=True)
        rooms = db.list_rooms()
        occ = calc.occupancy_snapshot(rooms)
        recap = calc.daily_recap(ref_iso, short_stays)

        # Une convention sans date d'arrivée saisie est considérée "déjà en place"
        # (comme dans le classeur d'origine), tant qu'elle reste active et que l'occupant n'est pas parti.
        occupied_long = sum(
            1 for ls in long_stays
            if (not ls["arrival"] or calc.parse_date(ls["arrival"]) <= ref_date)
            and (not ls["departure"] or calc.parse_date(ls["departure"]) > ref_date)
        )

        cards = [
            ("Taux d'occupation", uc.pct(occ["occupancy_rate"]), f"{occ['occupied']} / {occ['total_rooms']} logements", uc.COLOR_PRIMARY, "kpi_occupancy"),
            ("Arrivées du jour", str(recap["arrivals"]), "courts séjours", uc.COLOR_OK, "kpi_arrival"),
            ("Départs du jour", str(recap["departures"]), "courts séjours", uc.COLOR_DANGER, "kpi_departure"),
            ("Occupés - courts séjours", str(recap["occupied_short"]), None, uc.COLOR_PRIMARY_LIGHT, "kpi_short"),
            ("Occupés - longs séjours", str(occupied_long), "conventions actives", uc.COLOR_PRIMARY_LIGHT, "kpi_long"),
            ("Taxe de séjour (arrivées)", uc.euros(recap["taxe_arrivees_due"]), "due aujourd'hui", uc.COLOR_GOLD, "kpi_tax"),
        ]
        for label, value, sub, color, icon in cards:
            c = uc.kpi_card(self.kpi_frame, label, value, sub, accent=color, icon=icon)
            c.pack(side="left", padx=(0, 6), fill="both", expand=True)

        for i, (status, counts) in enumerate(sorted(occ["by_status"].items())):
            color = db.status_color(status)
            f = ttk.Frame(self.status_frame)
            f.grid(row=0, column=i, padx=(0, 16), sticky="w")
            dot = tk.Canvas(f, width=10, height=10, highlightthickness=0)
            dot.create_oval(0, 0, 10, 10, fill=color, outline=color)
            dot.pack(side="left", padx=(0, 6))
            ttk.Label(f, text=f"{status} : {counts['total']}").pack(side="left")

        for r in short_stays:
            a = calc.parse_date(r["arrival"])
            d = calc.parse_date(r["departure"])
            if a == ref_date:
                self.tree.insert("", "end", values=("Arrivée", r["room_no"] or "", r["client"], r["phone"] or "", r["channel"] or ""), tags=("arrivee",))
            if d == ref_date:
                self.tree.insert("", "end", values=("Départ", r["room_no"] or "", r["client"], r["phone"] or "", r["channel"] or ""), tags=("depart",))
        if not self.tree.get_children():
            self.tree.insert("", "end", values=("—", "", "Aucune arrivée ni départ ce jour-là", "", ""))
