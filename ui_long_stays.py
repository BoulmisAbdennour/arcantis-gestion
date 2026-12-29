"""Onglet 'Longs séjours' : conventions d'hébergement + encaissements mensuels."""
import tkinter as tk
from datetime import date
from tkinter import filedialog, ttk

import calculations as calc
import db
import session
import ui_common as uc
from ui_room_picker import RoomPicker
from ui_short_stays import overlap_text

MONTH_NAMES = ["Janv.", "Févr.", "Mars", "Avr.", "Mai", "Juin", "Juil.", "Août", "Sept.", "Oct.", "Nov.", "Déc."]


class LongStaysFrame(ttk.Frame):
    def __init__(self, parent, on_data_changed=None):
        super().__init__(parent)
        self.on_data_changed = on_data_changed
        self._build()
        self.refresh()

    def _notify_changed(self):
        """Rafraîchit cet onglet ainsi que Chambres / Accueil, puisqu'une
        convention peut changer l'état d'un logement (voir _save)."""
        if self.on_data_changed:
            self.on_data_changed()
        else:
            self.refresh()

    def _build(self):
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", padx=10, pady=(10, 4))
        self.active_only_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(toolbar, text="Conventions actives uniquement", variable=self.active_only_var,
                        command=self.refresh).pack(side="left")

        uc.accent_button(toolbar, "Nouvelle convention...", self._add, icon="btn_plus").pack(side="right")
        ttk.Button(toolbar, text="Modifier / encaissements...", command=self._edit_selected).pack(side="right", padx=(0, 8))
        ttk.Button(toolbar, text="Supprimer", command=self._delete_selected).pack(side="right", padx=(0, 8))
        ttk.Button(toolbar, text="Attestation d'hébergement...", command=self._attestation_selected).pack(
            side="right", padx=(0, 8))

        columns = ("room", "occupant", "arrival", "rent", "charges", "total", "status")
        headers = ["Logt", "Occupant", "Arrivée", "Loyer", "Charges", "Total mensuel", "Statut"]
        self.tree = ttk.Treeview(self, columns=columns, show="headings", selectmode="browse")
        widths = [60, 220, 90, 90, 90, 110, 190]
        for c, h, w in zip(columns, headers, widths):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor="center" if c not in ("occupant",) else "w")
        self.tree.pack(fill="both", expand=True, padx=10, pady=(0, 4))
        self.tree.bind("<Double-1>", lambda e: self._edit_selected())
        self.tree.tag_configure("odd", background="#F8FAFC")
        uc.enable_row_hover(self.tree)

        self.summary_var = tk.StringVar()
        ttk.Label(self, textvariable=self.summary_var, font=uc.FONT_BOLD).pack(anchor="w", padx=10, pady=(0, 10))

    def refresh(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        rows = db.list_long_stays(active_only=self.active_only_var.get())
        total_month = 0.0
        for idx, r in enumerate(rows):
            total = calc.long_stay_total_monthly(r)
            total_month += total
            self.tree.insert(
                "", "end", iid=str(r["id"]),
                values=(r["room_no"] or "", r["occupant"], uc.iso_to_display(r["arrival"]),
                        uc.euros(r["monthly_rent"]), uc.euros(r["monthly_charges"]), uc.euros(total),
                        self._status_text(r)),
                tags=("odd",) if idx % 2 else (),
            )
        self.summary_var.set(f"{len(rows)} convention(s)  ·  Total loyers + charges / mois : {uc.euros(total_month)}")

    @staticmethod
    def _status_text(r):
        if not r["active"]:
            return f"Terminée le {uc.iso_to_display(r['departure'])}" if r["departure"] else "Terminée"
        if r["departure"]:
            return f"Départ le {uc.iso_to_display(r['departure'])}"
        end = calc.long_stay_expected_end(r)
        if end and end <= date.today():
            return f"À vérifier (fin le {calc.fmt_date(end)})"
        return "En cours"

    def _selected_id(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _add(self):
        LongStayDialog(self, None, on_saved=self._notify_changed)

    def _edit_selected(self):
        id_ = self._selected_id()
        if id_ is None:
            uc.warn("Longs séjours", "Sélectionnez d'abord une convention.")
            return
        LongStayDialog(self, db.get_long_stay(id_), on_saved=self._notify_changed)

    def _delete_selected(self):
        id_ = self._selected_id()
        if id_ is None:
            uc.warn("Longs séjours", "Sélectionnez d'abord une convention.")
            return
        row = db.get_long_stay(id_)
        if uc.confirm("Supprimer", f"Supprimer la convention de {row['occupant']} ?"):
            db.log_action(
                session.current_user(), "Convention : suppression",
                f"{row['occupant']} — logement {row['room_no'] or '—'}",
            )
            db.delete_long_stay(id_)
            if row["room_no"]:
                calc.sync_room_occupancy(row["room_no"])
            self._notify_changed()

    def _attestation_selected(self):
        id_ = self._selected_id()
        if id_ is None:
            uc.warn("Attestation", "Sélectionnez d'abord une convention.")
            return
        AttestationActionDialog(self, db.get_long_stay(id_))


class AttestationActionDialog(tk.Toplevel):
    """Génère l'attestation d'hébergement d'un long séjour, prête à
    imprimer puis à signer et tamponner (cachet) par le directeur —
    la signature et le cachet restent manuscrits, jamais générés ici."""

    def __init__(self, parent, row):
        super().__init__(parent)
        self.row = row
        self.title("Attestation d'hébergement")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        outer = ttk.Frame(self, padding=18)
        outer.pack(fill="both", expand=True)

        ttk.Label(outer, text=row["occupant"], font=uc.FONT_BOLD).pack(anchor="w")
        ttk.Label(
            outer,
            text=f"Logement {row['room_no'] or '—'}  ·  hébergé(e) depuis le "
                 f"{calc.fmt_date(row['arrival']) or 'date non renseignée'}",
            foreground=uc.COLOR_TEXT_MUTED, justify="left",
        ).pack(anchor="w", pady=(4, 12))

        if not db.get_setting("hotel_director_name", ""):
            ttk.Label(
                outer,
                text="Astuce : renseignez le nom du directeur dans Paramètres > Facturation\n"
                     "pour qu'il apparaisse déjà rempli sur le document.",
                foreground=uc.COLOR_OWNER, font=uc.FONT_SMALL, justify="left",
            ).pack(anchor="w", pady=(0, 10))

        ttk.Label(
            outer,
            text="Document prêt à imprimer : la signature et le cachet de l'établissement\n"
                 "restent à apposer à la main par le directeur / responsable.",
            foreground=uc.COLOR_TEXT_MUTED, justify="left",
        ).pack(anchor="w", pady=(0, 12))

        btns = ttk.Frame(outer)
        btns.pack(fill="x", pady=(4, 0))
        ttk.Button(btns, text="Fermer", command=self.destroy).pack(side="right")
        uc.accent_button(btns, "Imprimer...", self._print).pack(side="right", padx=(0, 8))
        ttk.Button(btns, text="Enregistrer le PDF...", command=self._save_pdf).pack(side="left")

        uc.center_window(self, parent.winfo_toplevel())

    def _generate(self, path):
        import pdf_attestation
        pdf_attestation.export_accommodation_attestation(path, self.row["id"])

    def _default_name(self):
        return f"Attestation hebergement {self.row['occupant']}.pdf"

    def _save_pdf(self):
        path = filedialog.asksaveasfilename(
            title="Enregistrer l'attestation", defaultextension=".pdf",
            initialfile=self._default_name(), filetypes=[("Document PDF", "*.pdf")],
        )
        if not path:
            return
        try:
            self._generate(path)
        except Exception as exc:  # noqa: BLE001
            uc.error("Attestation", f"Échec de la génération :\n{exc}")
            return
        uc.info("Document créé", f"Fichier créé :\n{path}")

    def _print(self):
        uc.print_pdf("Impression", self._generate)


class LongStayDialog(tk.Toplevel):
    def __init__(self, parent, row, on_saved):
        super().__init__(parent)
        self.row = row
        self.is_new = row is None
        self.on_saved = on_saved
        self.title("Nouvelle convention longs séjours" if self.is_new else f"Convention #{row['id']} - {row['occupant']}")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        g = dict(row) if row else {}
        rooms = [r["room_no"] for r in db.list_rooms()]
        self.known_rooms = set(rooms)
        channels = [c["name"] for c in db.list_channels()]
        pay_modes = [p["name"] for p in db.list_payment_modes()]

        outer = ttk.Frame(self, padding=16)
        outer.pack(fill="both", expand=True)
        left = ttk.Frame(outer)
        left.pack(side="left", fill="y", padx=(0, 20))
        right = ttk.Frame(outer)
        right.pack(side="left", fill="y")

        self.v_conv = tk.StringVar(value=g.get("convention_no") or "")
        self.v_room = tk.StringVar(value=g.get("room_no") or "")
        self.v_occupant = tk.StringVar(value=g.get("occupant") or "")
        self.v_channel = tk.StringVar(value=g.get("channel") or "")
        self.v_duration = tk.StringVar(value=str(g.get("duration_months")) if g.get("duration_months") else "")
        self.v_rent = tk.StringVar(value=str(g.get("monthly_rent")) if g.get("monthly_rent") is not None else "0")
        self.v_charges = tk.StringVar(value=str(g.get("monthly_charges")) if g.get("monthly_charges") is not None else "0")
        self.v_pay = tk.StringVar(value=g.get("payment_mode") or "")
        self.v_active = tk.BooleanVar(value=bool(g.get("active", 1)))
        self.v_notes = tk.StringVar(value=g.get("notes") or "")

        def text_row(parent, label, factory):
            fr = ttk.Frame(parent)
            ttk.Label(fr, text=label, width=20, anchor="w").pack(side="left")
            factory(fr).pack(side="left", fill="x", expand=True)
            fr.pack(fill="x", pady=3)

        text_row(left, "N° convention", lambda p: ttk.Entry(p, textvariable=self.v_conv, width=24))
        def room_field(p):
            fr = ttk.Frame(p)
            uc.accent_button(fr, "Choisir...", self._pick_room).pack(side="right", padx=(6, 0))
            ttk.Combobox(fr, values=rooms, textvariable=self.v_room, width=8).pack(side="left", fill="x", expand=True)
            return fr
        text_row(left, "Logement", room_field)
        text_row(left, "Occupant", lambda p: ttk.Entry(p, textvariable=self.v_occupant, width=24))
        text_row(left, "Canal / origine", lambda p: ttk.Combobox(p, values=channels, textvariable=self.v_channel, width=21))

        arr_row = ttk.Frame(left)
        ttk.Label(arr_row, text="Date d'arrivée", width=20, anchor="w").pack(side="left")
        self.arr_field = uc.DateField(arr_row, initial=uc.iso_to_display(g.get("arrival")) if g.get("arrival") else "")
        self.arr_field.pack(side="left")
        arr_row.pack(fill="x", pady=3)

        text_row(left, "Durée (mois)", lambda p: ttk.Entry(p, textvariable=self.v_duration, width=24))
        dep_row = ttk.Frame(left)
        ttk.Label(dep_row, text="Départ (si connu)", width=20, anchor="w").pack(side="left")
        self.dep_field = uc.DateField(dep_row, initial=uc.iso_to_display(g["departure"]) if g.get("departure") else "")
        self.dep_field.pack(side="left")
        dep_row.pack(fill="x", pady=3)
        text_row(left, "Loyer mensuel (€)", lambda p: ttk.Entry(p, textvariable=self.v_rent, width=24))
        text_row(left, "Charges mensuelles (€)", lambda p: ttk.Entry(p, textvariable=self.v_charges, width=24))
        text_row(left, "Mode de paiement", lambda p: ttk.Combobox(p, values=pay_modes, textvariable=self.v_pay, width=21))
        text_row(left, "Observations", lambda p: ttk.Entry(p, textvariable=self.v_notes, width=24))
        ttk.Checkbutton(left, text="Convention active", variable=self.v_active).pack(anchor="w", pady=(6, 0))

        # ---- grille des encaissements mensuels -----------------------
        ttk.Label(right, text="Encaissements mensuels", font=uc.FONT_BOLD).pack(anchor="w", pady=(0, 8))
        year = int(db.get_setting("year", "2026"))
        year_row = ttk.Frame(right)
        year_row.pack(anchor="w", pady=(0, 6))
        ttk.Label(year_row, text="Année", foreground=uc.COLOR_TEXT_MUTED).pack(side="left", padx=(0, 6))
        self.v_year = tk.StringVar(value=str(year))
        year_box = ttk.Combobox(year_row, values=[str(y) for y in (year - 1, year, year + 1)],
                                textvariable=self.v_year, width=6, state="readonly")
        year_box.pack(side="left")
        year_box.bind("<<ComboboxSelected>>", lambda e: self._show_year())
        paid = db.list_long_stay_payments(row["id"]) if row else {}
        # Les trois années sont en mémoire : changer d'année ne perd pas une
        # saisie non encore enregistrée.
        self.month_vars = {
            f"{y}-{m:02d}": tk.StringVar(value=str(paid[f"{y}-{m:02d}"]) if paid.get(f"{y}-{m:02d}") else "")
            for y in (year - 1, year, year + 1) for m in range(1, 13)
        }
        self.saved_months = {key: var.get() for key, var in self.month_vars.items()}
        self.month_entries = []
        grid = ttk.Frame(right)
        grid.pack(anchor="w")
        for i, name in enumerate(MONTH_NAMES):
            r, c = divmod(i, 3)
            fr = ttk.Frame(grid)
            fr.grid(row=r, column=c, padx=6, pady=3, sticky="w")
            ttk.Label(fr, text=name, width=6).pack(side="left")
            e = ttk.Entry(fr, width=8)
            e.pack(side="left")
            self.month_entries.append(e)
        self._show_year()

        self.bottom = ttk.Frame(self, padding=(16, 0, 16, 16))
        self.bottom.pack(fill="x")
        if not self.is_new:
            ttk.Button(self.bottom, text="Supprimer", command=self._delete).pack(side="left")
        ttk.Button(self.bottom, text="Annuler", command=self.destroy).pack(side="right")
        uc.accent_button(self.bottom, "Enregistrer", self._save).pack(side="right", padx=(0, 8))

        uc.center_window(self, parent.winfo_toplevel())

    def _pick_room(self):
        def picked(room_no, arrival, departure):
            self.v_room.set(room_no)
            self.arr_field.set_iso(arrival)
            self.dep_field.set_iso(departure)
        picker = RoomPicker(
            self, self.arr_field.get_iso(), self.dep_field.get_iso(), current=self.v_room.get().strip(),
            on_pick=picked, exclude_long=None if self.is_new else self.row["id"], open_ended=True,
        )
        self.wait_window(picker)
        if self.winfo_exists():
            self.grab_set()

    def _show_year(self):
        for m, entry in enumerate(self.month_entries, start=1):
            entry.configure(textvariable=self.month_vars[f"{self.v_year.get()}-{m:02d}"])

    def _save(self):
        if not self.v_occupant.get().strip():
            uc.warn("Convention", "Le nom de l'occupant est obligatoire.")
            return

        def f(v, default=0.0):
            try:
                return float(str(v).replace(",", "."))
            except (TypeError, ValueError):
                return default

        numeric_checks = [
            (self.v_duration, "Durée (mois)"), (self.v_rent, "Loyer mensuel"), (self.v_charges, "Charges mensuelles"),
        ] + [(var, f"Encaissement {MONTH_NAMES[int(key[5:]) - 1]} {key[:4]}") for key, var in self.month_vars.items()]
        for var, label in numeric_checks:
            raw = var.get().strip()
            if raw == "":
                continue
            try:
                float(raw.replace(",", "."))
            except ValueError:
                uc.warn("Convention", f"Valeur numérique invalide pour « {label} ».")
                return

        if not self.arr_field.is_valid(required=False) or not self.dep_field.is_valid(required=False):
            uc.warn("Convention", "Dates d'arrivée / départ invalides (format JJ/MM/AAAA).")
            return
        arrival, departure = self.arr_field.get_iso() or None, self.dep_field.get_iso() or None
        if arrival and departure and departure <= arrival:
            uc.warn("Convention", "La date de départ doit être après la date d'arrivée.")
            return
        today = date.today().isoformat()
        active = self.v_active.get()
        if active and departure and departure <= today:
            if self.row and not self.row["active"]:
                uc.warn("Convention", "Pour réactiver cette convention, effacez d'abord la date de départ.")
                return
            active = False

        room_no = self.v_room.get().strip() or None
        if room_no and db.is_staff_room(room_no):
            uc.warn("Convention", f"Le logement {room_no} est réservé au personnel : il ne peut pas être loué.")
            return
        if room_no and room_no not in self.known_rooms:
            if not uc.confirm(
                "Logement inconnu",
                f"Le logement « {room_no} » ne figure pas dans la liste des logements.\n"
                "Il s'agit peut-être d'une erreur de saisie.\n\nEnregistrer quand même ?",
            ):
                return

        changed = self.is_new or (room_no, arrival, departure, active) != (
            self.row["room_no"] or None, self.row["arrival"] or None, self.row["departure"] or None,
            bool(self.row["active"]),
        )
        if room_no and active and changed:
            start, end = max(arrival or today, today), departure or "9999-12-31"
            conflicts = db.overlapping_short_stays(room_no, start, end) + db.overlapping_long_stays(
                room_no, start, end, exclude_id=None if self.is_new else self.row["id"])
            if conflicts and not uc.confirm(
                "Logement déjà pris",
                f"Le logement {room_no} est déjà réservé sur cette période :\n\n"
                f"{overlap_text(conflicts)}\n\nEnregistrer quand même ?",
            ):
                return

        data = {
            "convention_no": self.v_conv.get().strip(),
            "room_no": room_no,
            "occupant": self.v_occupant.get().strip(),
            "channel": self.v_channel.get().strip(),
            "arrival": arrival,
            "duration_months": int(f(self.v_duration.get(), 0)) or None,
            "end_date": None if self.is_new else self.row["end_date"],
            "departure": departure,
            "monthly_rent": f(self.v_rent.get()),
            "monthly_charges": f(self.v_charges.get()),
            "payment_mode": self.v_pay.get().strip(),
            "active": 1 if active else 0,
            "notes": self.v_notes.get().strip(),
        }
        old_room_no = None if self.is_new else (self.row["room_no"] or None)
        new_id = db.save_long_stay(data, id_=None if self.is_new else self.row["id"])
        for month_key, var in self.month_vars.items():
            val = var.get().strip()
            if val == self.saved_months[month_key]:
                continue
            amount = f(val, 0.0) if val else 0.0
            db.set_long_stay_payment(new_id, month_key, amount)

        if room_no:
            calc.sync_room_occupancy(room_no)
        if old_room_no and old_room_no != room_no:
            calc.sync_room_occupancy(old_room_no)

        self.on_saved()
        self.destroy()

    def _delete(self):
        if uc.confirm("Supprimer", f"Supprimer la convention de {self.row['occupant']} ?"):
            db.log_action(
                session.current_user(), "Convention : suppression",
                f"{self.row['occupant']} — logement {self.row['room_no'] or '—'}",
            )
            db.delete_long_stay(self.row["id"])
            self.on_saved()
            self.destroy()
