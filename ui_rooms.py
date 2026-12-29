"""Onglet 'Chambres' : état des logements, modifiable en un clic."""
import tkinter as tk
from tkinter import ttk, simpledialog

import calculations as calc
import db
import floors
import session
import ui_common as uc
from ui_floors import FloorsDialog
from ui_housekeeping import HousekeepingDialog
from ui_room_picker import RoomPicker


class RoomsFrame(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self._build()
        self.refresh()

    def _build(self):
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", padx=10, pady=(10, 4))

        ttk.Label(toolbar, text="Rechercher :").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *a: self.refresh())
        ttk.Entry(toolbar, textvariable=self.search_var, width=20).pack(side="left", padx=(4, 16))

        ttk.Label(toolbar, text="État :").pack(side="left")
        self.status_filter = tk.StringVar(value="Tous")
        statuses = ["Tous"] + [r["code"] for r in db.list_room_statuses()]
        cb = ttk.Combobox(toolbar, values=statuses, textvariable=self.status_filter, width=18, state="readonly")
        cb.pack(side="left", padx=(4, 16))
        cb.bind("<<ComboboxSelected>>", lambda e: self.refresh())

        ttk.Label(toolbar, text="Étage :").pack(side="left")
        self.floor_filter = tk.StringVar(value="Tous")
        self.floor_box = ttk.Combobox(toolbar, values=["Tous"], textvariable=self.floor_filter, width=12, state="readonly")
        self.floor_box.pack(side="left", padx=(4, 0))
        self.floor_box.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        uc.accent_button(toolbar, "Changer l'état...", self._edit_selected).pack(side="right")

        actions = ttk.Frame(self)
        actions.pack(fill="x", padx=10, pady=(0, 6))
        ttk.Button(actions, text="Plan des étages...", command=self._open_plan).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Ménage...", command=lambda: HousekeepingDialog(self, on_saved=self.refresh)).pack(
            side="left", padx=(0, 8))
        ttk.Button(actions, text="Étages en travaux...", command=lambda: FloorsDialog(self, on_saved=self.refresh)).pack(
            side="left", padx=(0, 8))
        ttk.Button(actions, text="Ajouter un logement...", command=self._add_room).pack(side="left")

        self.staff_frame = ttk.Frame(self)
        self.staff_frame.pack(fill="x", padx=10, pady=(0, 6))

        columns = ("room", "floor", "type", "surface", "status", "occupant", "comment", "updated")
        headers = ["Logement", "Étage", "Type", "Surface", "État", "Occupant / client", "Commentaire", "Mis à jour"]
        self.tree = ttk.Treeview(self, columns=columns, show="headings", selectmode="browse")
        for c, h in zip(columns, headers):
            self.tree.heading(c, text=h)
        self.tree.column("room", width=80, anchor="center")
        self.tree.column("floor", width=80, anchor="center")
        self.tree.column("type", width=80, anchor="center")
        self.tree.column("surface", width=80, anchor="e")
        self.tree.column("status", width=120, anchor="center")
        self.tree.column("occupant", width=220)
        self.tree.column("comment", width=220)
        self.tree.column("updated", width=100, anchor="center")
        uc.pack_with_scrollbar(self.tree, padx=10, pady=(0, 4))
        self.tree.bind("<Double-1>", lambda e: self._edit_selected())

        for st in db.list_room_statuses():
            self.tree.tag_configure(st["code"], background=self._light(st["color"]))
        uc.enable_row_hover(self.tree, hover_bg="#DBEAFE")

        self.summary_var = tk.StringVar()
        ttk.Label(self, textvariable=self.summary_var, font=uc.FONT_BOLD).pack(anchor="w", padx=10, pady=(0, 10))

    @staticmethod
    def _light(hexcolor):
        hexcolor = hexcolor.lstrip("#")
        r, g, b = (int(hexcolor[i:i + 2], 16) for i in (0, 2, 4))
        r = int(r + (255 - r) * 0.82)
        g = int(g + (255 - g) * 0.82)
        b = int(b + (255 - b) * 0.82)
        return f"#{r:02x}{g:02x}{b:02x}"

    def refresh(self):
        # Garantit un état toujours à jour avec les réservations, même sans
        # modification explicite (ex. une arrivée ou un départ du jour qui
        # survient pendant que le programme reste ouvert).
        calc.sync_all_rooms_occupancy()
        self._refresh_staff_rooms()
        for row in self.tree.get_children():
            self.tree.delete(row)
        search = self.search_var.get().strip().lower()
        status_f = self.status_filter.get()
        rooms = db.list_rooms()
        labels = [floors.floor_label(f) for f, _ in floors.group_by_floor(rooms)]
        self.floor_box.configure(values=["Tous"] + labels)
        if self.floor_filter.get() not in labels:
            self.floor_filter.set("Tous")
        floor_f = self.floor_filter.get()
        if floor_f != "Tous":
            rooms = [r for r in rooms if floors.floor_label(floors.floor_of(r["room_no"])) == floor_f]
        counts = {}
        for r in rooms:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
            if status_f != "Tous" and r["status"] != status_f:
                continue
            hay = " ".join(str(x or "") for x in (r["room_no"], r["occupant"], r["comment"])).lower()
            if search and search not in hay:
                continue
            surf = f"{r['surface_m2']:.1f} m²" if r["surface_m2"] else ""
            self.tree.insert(
                "", "end", iid=r["room_no"],
                values=(r["room_no"], floors.floor_label(floors.floor_of(r["room_no"])),
                        r["type"] + (" · PMR" if r["pmr"] else ""), surf, r["status"], r["occupant"] or "", r["comment"] or "",
                        uc.iso_to_display((r["status_updated"] or "")[:10])),
                tags=(r["status"],),
            )
        total = len(rooms)
        parts = [f"{total} logements"] + [f"{k} : {v}" for k, v in sorted(counts.items())]
        self.summary_var.set("  ·  ".join(parts))

    def _refresh_staff_rooms(self):
        """Bandeau des chambres du personnel, à part des logements loués."""
        for w in self.staff_frame.winfo_children():
            w.destroy()
        for room in db.list_staff_rooms():
            card = uc.card(self.staff_frame)
            card.pack(fill="x", pady=(0, 4))
            tk.Frame(card, bg=db.status_color(room["status"]), width=4).pack(side="left", fill="y")
            text = tk.Frame(card, bg=uc.COLOR_CARD)
            text.pack(side="left", padx=10, pady=6)
            tk.Label(text, text=f"Chambre du personnel {room['room_no']}", bg=uc.COLOR_CARD, fg=uc.COLOR_TEXT,
                     font=uc.FONT_BOLD).pack(anchor="w")
            state = calc.staff_room_text(room)
            if room["comment"]:
                state += f"  ·  {room['comment']}"
            tk.Label(text, text=state, bg=uc.COLOR_CARD, fg=uc.COLOR_TEXT_MUTED, font=uc.FONT_NORMAL).pack(anchor="w")
            no = room["room_no"]
            for label, command in (
                ("Modifier...", lambda n=no: RoomEditDialog(self, db.get_room(n), on_saved=self.refresh)),
                ("Ménage fait", lambda n=no: self._set_staff_room(n, "Libre et propre")),
                ("À nettoyer", lambda n=no: self._set_staff_room(n, "Libre et sale")),
                ("Quelqu'un y dort...", self._staff_sleeps_command(no)),
            ):
                ttk.Button(card, text=label, command=command).pack(side="right", padx=(0, 8), pady=6)

    def _staff_sleeps_command(self, room_no):
        def ask():
            name = simpledialog.askstring(
                f"Chambre {room_no}", "Qui dort dans la chambre cette nuit ?",
                initialvalue=session.current_user() or "", parent=self,
            )
            if name is not None:
                self._set_staff_room(room_no, "Occupée", name.strip() or "Personnel")
        return ask

    def _set_staff_room(self, room_no, status, occupant=None):
        room = db.get_room(room_no)
        if status == "Libre et sale":
            occupant = room["occupant"]
        db.update_room_status(room_no, status, occupant, room["comment"])
        if status == "Libre et propre":
            db.mark_room_cleaned(room_no, session.current_user())
        db.log_action(
            session.current_user(), "Chambre du personnel",
            f"{room_no} : {room['status']} → {status}" + (f" ({occupant})" if occupant else ""),
        )
        self.refresh()

    def _edit_selected(self):
        sel = self.tree.selection()
        if not sel:
            uc.warn("Chambres", "Sélectionnez d'abord un logement dans la liste.")
            return
        room_no = sel[0]
        room = db.get_room(room_no)
        RoomEditDialog(self, room, on_saved=self.refresh)

    def _add_room(self):
        RoomEditDialog(self, None, on_saved=self.refresh)

    def _open_plan(self):
        def edit(room_no):
            RoomEditDialog(plan, db.get_room(room_no), on_saved=lambda: (self.refresh(), plan.reload()))
        plan = RoomPicker(self, on_open=edit)


class RoomEditDialog(tk.Toplevel):
    def __init__(self, parent, room, on_saved):
        super().__init__(parent)
        self.on_saved = on_saved
        self.room = room
        self.is_new = room is None
        self.title("Nouveau logement" if self.is_new else f"Logement {room['room_no']}")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        form = ttk.Frame(self, padding=16)
        form.pack(fill="both", expand=True)

        self.room_no_var = tk.StringVar(value=room["room_no"] if room else "")
        self.type_var = tk.StringVar(value=room["type"] if room else "ST")
        self.surface_var = tk.StringVar(value=str(room["surface_m2"]) if room and room["surface_m2"] else "")
        self.status_var = tk.StringVar(value=room["status"] if room else "Libre et propre")
        self.occupant_var = tk.StringVar(value=room["occupant"] if room else "")
        self.comment_var = tk.StringVar(value=room["comment"] if room else "")

        row = 0
        ttk.Label(form, text="N° logement").grid(row=row, column=0, sticky="w", pady=4)
        e = ttk.Entry(form, textvariable=self.room_no_var, width=28)
        if not self.is_new:
            e.configure(state="disabled")
        e.grid(row=row, column=1, sticky="w"); row += 1

        ttk.Label(form, text="Type").grid(row=row, column=0, sticky="w", pady=4)
        types = [t["code"] for t in db.list_room_types()]
        ttk.Combobox(form, values=types, textvariable=self.type_var, width=25, state="readonly").grid(row=row, column=1, sticky="w"); row += 1

        ttk.Label(form, text="Surface (m²)").grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=self.surface_var, width=28).grid(row=row, column=1, sticky="w"); row += 1

        ttk.Label(form, text="État").grid(row=row, column=0, sticky="w", pady=4)
        statuses = [s["code"] for s in db.list_room_statuses()]
        ttk.Combobox(form, values=statuses, textvariable=self.status_var, width=25, state="readonly").grid(row=row, column=1, sticky="w"); row += 1

        ttk.Label(form, text="Occupant / client").grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=self.occupant_var, width=28).grid(row=row, column=1, sticky="w"); row += 1

        ttk.Label(form, text="Commentaire").grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=self.comment_var, width=28).grid(row=row, column=1, sticky="w"); row += 1

        self.pmr_var = tk.BooleanVar(value=bool(room and room["pmr"]))
        ttk.Checkbutton(
            form, text="Accessible aux personnes à mobilité réduite (PMR)", variable=self.pmr_var,
        ).grid(row=row, column=0, columnspan=2, sticky="w", pady=(4, 0)); row += 1

        self.staff_var = tk.BooleanVar(value=bool(room and room["is_staff"]))
        ttk.Checkbutton(
            form, text="Chambre du personnel (jamais louée, ménage uniquement)", variable=self.staff_var,
        ).grid(row=row, column=0, columnspan=2, sticky="w", pady=4); row += 1

        if room and room["cleaned_at"]:
            who = room["cleaned_by"] or "—"
            ttk.Label(
                form, text=f"Dernier ménage : {who}, le {uc.iso_to_display(room['cleaned_at'][:10])}",
                foreground=uc.COLOR_TEXT_MUTED,
            ).grid(row=row, column=0, columnspan=2, sticky="w", pady=(0, 6)); row += 1

        btns = ttk.Frame(form)
        btns.grid(row=row, column=0, columnspan=2, pady=(12, 0), sticky="e")
        if not self.is_new:
            ttk.Button(btns, text="Supprimer", command=self._delete).pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="Annuler", command=self.destroy).pack(side="left", padx=(0, 8))
        uc.accent_button(btns, "Enregistrer", self._save).pack(side="left")

        uc.center_window(self, parent.winfo_toplevel())

    def _save(self):
        room_no = self.room_no_var.get().strip()
        if not room_no:
            uc.warn("Logement", "Le numéro de logement est obligatoire.")
            return
        if self.is_new and db.get_room(room_no) is not None:
            uc.warn(
                "Logement",
                f"Le logement « {room_no} » existe déjà.\n"
                "Modifiez-le depuis la liste plutôt que d'en créer un nouveau avec le même numéro.",
            )
            return
        try:
            surf = float(self.surface_var.get().replace(",", ".")) if self.surface_var.get().strip() else None
        except ValueError:
            uc.warn("Logement", "Surface invalide.")
            return
        is_staff = self.staff_var.get()
        if is_staff and not (self.room and self.room["is_staff"]) and db.room_has_active_stays(room_no):
            uc.warn(
                "Logement",
                f"Le logement {room_no} a une réservation ou une convention en cours ou à venir : "
                "il ne peut pas devenir une chambre du personnel.",
            )
            return
        owner = self.room["owner"] if self.room else None
        old_status = self.room["status"] if self.room else None
        new_status = self.status_var.get()
        occupant = self.occupant_var.get().strip() or None
        old_occupant = (self.room["occupant"] or None) if self.room else None
        if new_status.startswith("Libre") and old_status != new_status and occupant == old_occupant and not is_staff:
            occupant = None  # le nom du client parti ne reste pas affiché
        same_state = not self.is_new and (new_status, occupant) == (old_status, old_occupant)
        db.upsert_room(room_no, self.type_var.get(), surf, owner)
        db.set_room_staff(room_no, is_staff)
        db.set_room_pmr(room_no, self.pmr_var.get())
        # Corriger un commentaire ne compte ni comme un changement d'état, ni
        # comme un ménage.
        db.update_room_status(
            room_no, new_status, occupant, self.comment_var.get().strip() or None,
            updated_at=self.room["status_updated"] if same_state else None,
            auto_synced=same_state and bool(self.room["auto_synced"]),
        )
        if new_status == "Libre et propre" and old_status != new_status:
            db.mark_room_cleaned(room_no, session.current_user())
        if old_status != new_status:
            db.log_action(
                session.current_user(), "Chambre : changement d'état",
                f"{room_no} : {old_status or '—'} → {new_status}",
            )
        self.on_saved()
        self.destroy()
        if is_staff or old_status == new_status:
            return
        room = db.get_room(room_no)
        if old_status == "Occupée" and new_status.startswith("Libre") and room["status"] == "Occupée":
            uc.warn(
                "Logement",
                f"Le logement {room_no} reste « Occupée » : le séjour de {room['occupant']} est toujours en cours.\n\n"
                "Si le client est parti plus tôt, modifiez la date de départ dans sa réservation "
                "(ou sa convention) : le logement passera seul en « Libre et sale ».",
            )
        elif new_status == "HS" and db.room_has_active_stays(room_no):
            uc.warn(
                "Logement",
                f"Le logement {room_no} est hors service, mais il a une réservation ou une convention en cours "
                "ou à venir.\n\nPensez à changer le client de logement. L'état « HS » restera affiché tant que "
                "vous ne le changez pas.",
            )

    def _delete(self):
        if db.room_has_active_stays(self.room["room_no"]):
            uc.warn(
                "Supprimer",
                f"Le logement {self.room['room_no']} a une réservation ou une convention en cours ou à venir : "
                "déplacez-la d'abord dans un autre logement.",
            )
            return
        if uc.confirm("Supprimer", f"Supprimer le logement {self.room['room_no']} ?\nCeci ne supprime pas son historique de réservations."):
            db.log_action(session.current_user(), "Chambre : suppression", self.room["room_no"])
            db.delete_room(self.room["room_no"])
            self.on_saved()
            self.destroy()
