"""Plan des étages : choisir un logement pour une réservation, ou consulter."""
import tkinter as tk
from datetime import date, timedelta
from tkinter import ttk

import calculations as calc
import db
import floors
import ui_common as uc

COLUMNS = 6
LEVELS = {
    "free": (uc.COLOR_OK, uc.COLOR_OK_BG),
    "warn": (uc.COLOR_WARN, uc.COLOR_WARN_BG),
    "taken": (uc.COLOR_DANGER, uc.COLOR_DANGER_BG),
}


def room_summary(room_no, availability=None):
    """Une ligne sous le champ Logement : étage, type et disponibilité."""
    room = db.get_room(room_no) if room_no else None
    if room is None:
        return ("", uc.COLOR_TEXT_MUTED) if not room_no else ("Logement inconnu", uc.COLOR_DANGER)
    types = {t["code"]: t["label"] for t in db.list_room_types()}
    parts = [floors.floor_label(floors.floor_of(room_no)), types.get(room["type"], room["type"])]
    if room["pmr"]:
        parts.append("PMR")
    color = uc.COLOR_TEXT_MUTED
    if availability and room_no in availability:
        level, text, _detail = availability[room_no]
        parts.append(text)
        color = LEVELS[level][0]
    return " · ".join(parts), color


class RoomPicker(tk.Toplevel):
    """on_pick(n°, arrivée ISO, départ ISO) reçoit le logement choisi et les
    dates, qui peuvent être corrigées ici. Sans on_pick : simple consultation,
    on_open(n°) est alors appelé au double-clic."""

    def __init__(self, parent, arrival=None, departure=None, current=None, on_pick=None, on_open=None,
                 exclude_short=None, exclude_long=None, open_ended=False):
        super().__init__(parent)
        self.on_pick, self.on_open = on_pick, on_open
        self.exclude = {"exclude_short": exclude_short, "exclude_long": exclude_long}
        self.open_ended = open_ended
        self.selected = None
        self.initial = current or None
        self.title("Choisir un logement" if on_pick else "Plan des étages")
        self.transient(parent.winfo_toplevel())
        self.configure(bg=uc.COLOR_BG)
        self.types = {t["code"]: t["label"] for t in db.list_room_types()}

        arrival = arrival or date.today().isoformat()
        if not departure and not open_ended:
            departure = (calc.parse_date(arrival) + timedelta(days=1)).isoformat()

        # Les actions sont placées en premier, en bas : toujours visibles.
        bottom = ttk.Frame(self, padding=(16, 8, 16, 14))
        bottom.pack(side="bottom", fill="x")
        self.detail = tk.Label(bottom, bg=uc.COLOR_BG, fg=uc.COLOR_TEXT, font=uc.FONT_NORMAL, anchor="w",
                               justify="left", wraplength=640)
        self.detail.pack(side="left", fill="x", expand=True)
        ttk.Button(bottom, text="Fermer", command=self.destroy).pack(side="right")
        self.choose = uc.accent_button(bottom, "Choisir ce logement" if on_pick else "Ouvrir la fiche", self._confirm)
        self.choose.pack(side="right", padx=(0, 8))

        top = ttk.Frame(self, padding=(16, 14, 16, 6))
        top.pack(fill="x")
        ttk.Label(top, text="Du" if not open_ended else "À partir du").pack(side="left")
        self.arr = uc.DateField(top, initial=uc.iso_to_display(arrival), width=11)
        self.arr.pack(side="left", padx=(6, 12))
        ttk.Label(top, text="au").pack(side="left")
        self.dep = uc.DateField(top, initial=uc.iso_to_display(departure) if departure else "", width=11)
        self.dep.pack(side="left", padx=(6, 12))
        self.nights = ttk.Label(top, font=uc.FONT_BOLD)
        self.nights.pack(side="left")

        filters = ttk.Frame(self, padding=(16, 0, 16, 6))
        filters.pack(fill="x")
        ttk.Label(filters, text="Type :").pack(side="left")
        self.v_type = tk.StringVar(value="Tous")
        box = ttk.Combobox(filters, values=["Tous"] + list(self.types.values()), textvariable=self.v_type,
                           state="readonly", width=12)
        box.pack(side="left", padx=(6, 16))
        box.bind("<<ComboboxSelected>>", lambda e: self._draw())
        self.v_free = tk.BooleanVar(value=False)
        ttk.Checkbutton(filters, text="Disponibles seulement", variable=self.v_free,
                        command=self._draw).pack(side="left", padx=(0, 16))
        self.v_pmr = tk.BooleanVar(value=False)
        ttk.Checkbutton(filters, text="Accessibles PMR", variable=self.v_pmr, command=self._draw).pack(side="left")
        for level, text in (("taken", "Pris"), ("warn", "À vérifier"), ("free", "Disponible")):
            uc.status_badge(filters, text, LEVELS[level][0], bg=uc.COLOR_BG).pack(side="right", padx=(12, 0))

        self.tabs = tk.Frame(self, bg=uc.COLOR_BG)
        self.tabs.pack(fill="x", padx=16, pady=(4, 0))
        self.grid_frame = tk.Frame(self, bg=uc.COLOR_BG, width=1000, height=440)
        self.grid_frame.pack(fill="both", expand=True, padx=12, pady=(8, 0))
        self.grid_frame.grid_propagate(False)
        for c in range(COLUMNS):
            self.grid_frame.grid_columnconfigure(c, weight=1, uniform="room")

        self.floor = floors.floor_of(current) if current and db.get_room(current) else "auto"
        self._job = None
        for field in (self.arr, self.dep):
            field.var.trace_add("write", lambda *a: self._later())
        self.bind("<Escape>", lambda e: self.destroy())
        self.reload()
        uc.center_window(self, parent.winfo_toplevel())
        self.grab_set()

    # ------------------------------------------------------------- données
    def _later(self):
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after(300, self.reload)

    def _dates(self):
        """(arrivée, départ) ISO, ou None si la période n'est pas valable."""
        if not self.arr.is_valid() or not self.dep.is_valid(required=not self.open_ended):
            return None
        a, d = self.arr.get_iso(), self.dep.get_iso() or None
        return None if d and d <= a else (a, d)

    def reload(self):
        self._job = None
        dates = self._dates()
        if dates is None:
            self.nights.configure(text="Dates à corriger", foreground=uc.COLOR_DANGER)
            self.availability = None
        else:
            n = calc.nights_between(*dates) if dates[1] else None
            self.nights.configure(text=f"{n} nuit(s)" if n else "sans date de départ", foreground=uc.COLOR_TEXT)
            self.availability = calc.rooms_availability(*dates, **self.exclude)
        self.groups = floors.group_by_floor(db.list_rooms())
        if self.floor == "auto" or self.floor not in [f for f, _ in self.groups]:
            free = [f for f, rooms in self.groups if self._count_free(rooms)]
            self.floor = free[0] if free else self.groups[0][0] if self.groups else None
        self._draw()

    def _count_free(self, rooms):
        if self.availability is None:
            return 0
        return sum(1 for r in rooms if self._matches(r) and self.availability[r["room_no"]][0] == "free")

    def _matches(self, room):
        wanted = self.v_type.get()
        return ((wanted == "Tous" or self.types.get(room["type"], room["type"]) == wanted)
                and (not self.v_pmr.get() or room["pmr"]))

    # ----------------------------------------------------------- affichage
    def _show_floor(self, floor):
        self.floor = floor
        self._draw()

    def _draw(self):
        for w in self.tabs.winfo_children() + self.grid_frame.winfo_children():
            w.destroy()
        self.cards = {}
        keep, self.selected = self.selected or self.initial, None
        for floor, rooms in self.groups:
            active = floor == self.floor
            n = self._count_free(rooms)
            tk.Button(
                self.tabs, text=f"{floors.floor_label(floor)}\n{n} disponible(s)", font=uc.FONT_BOLD if active else uc.FONT_NORMAL,
                bg=uc.COLOR_PRIMARY if active else uc.COLOR_CARD, fg="#FFFFFF" if active else uc.COLOR_TEXT,
                activebackground=uc.COLOR_PRIMARY_DARK if active else uc.COLOR_BORDER_ACCENT,
                activeforeground="#FFFFFF" if active else uc.COLOR_TEXT, relief="flat", bd=0, padx=12, pady=6,
                highlightthickness=1, highlightbackground=uc.COLOR_BORDER, cursor="hand2",
                command=lambda f=floor: self._show_floor(f),
            ).pack(side="left", padx=(0, 6))

        rooms = [r for r in dict(self.groups).get(self.floor, []) if self._matches(r)]
        if self.v_free.get() and self.availability is not None:
            rooms = [r for r in rooms if self.availability[r["room_no"]][0] == "free"]
        for i, room in enumerate(rooms):
            self._card(room).grid(row=i // COLUMNS, column=i % COLUMNS, sticky="nsew", padx=4, pady=4)
        if not rooms:
            text = ("Aucun logement ne correspond à ces filtres sur cet étage." if self.groups
                    else "Aucun logement enregistré.")
            tk.Label(self.grid_frame, text=text, bg=uc.COLOR_BG, fg=uc.COLOR_TEXT_MUTED,
                     font=uc.FONT_NORMAL).grid(row=0, column=0, columnspan=COLUMNS, pady=40)
        if keep in self.cards:
            self._select(keep)
        else:
            self._update_detail()

    def _card(self, room):
        no = room["room_no"]
        level, text, detail = (self.availability or {}).get(no, ("warn", "Dates à corriger", ""))
        color, tint = LEVELS[level]
        card = tk.Frame(self.grid_frame, bg=uc.COLOR_CARD, highlightbackground=uc.COLOR_BORDER, highlightthickness=2,
                        cursor="hand2")
        tk.Frame(card, bg=color, width=5).pack(side="left", fill="y")
        body = tk.Frame(card, bg=uc.COLOR_CARD)
        body.pack(side="left", fill="both", expand=True, padx=8, pady=5)
        head = tk.Frame(body, bg=uc.COLOR_CARD)
        head.pack(fill="x")
        tk.Label(head, text=no, bg=uc.COLOR_CARD, fg=uc.COLOR_TEXT, font=uc.FONT_TITLE).pack(side="left")
        kind = self.types.get(room["type"], room["type"]) + (" · PMR" if room["pmr"] else "")
        tk.Label(head, text=kind, bg=uc.COLOR_CARD, fg=uc.COLOR_TEXT_MUTED, font=uc.FONT_SMALL).pack(side="right")
        tk.Label(body, text=text, bg=tint, fg=uc.shade(color, -0.25), font=uc.FONT_BOLD, anchor="w", padx=5).pack(fill="x")
        # width=1 : un nom long est coupé au lieu d'élargir la carte ; le
        # texte entier est affiché en bas quand on clique.
        tk.Label(body, text=detail or f"Aujourd'hui : {room['status'].lower()}", bg=uc.COLOR_CARD,
                 fg=uc.COLOR_TEXT_MUTED, font=uc.FONT_SMALL, anchor="w", width=1).pack(fill="x", pady=(2, 0))

        def bind(widget):
            widget.bind("<Button-1>", lambda e: self._select(no))
            widget.bind("<Double-1>", lambda e: (self._select(no), self._confirm()))
            for child in widget.winfo_children():
                bind(child)
        bind(card)
        self.cards[no] = card
        return card

    def _select(self, room_no):
        if self.selected in self.cards:
            self.cards[self.selected].configure(highlightbackground=uc.COLOR_BORDER)
        self.selected = self.initial = room_no
        self.cards[room_no].configure(highlightbackground=uc.COLOR_PRIMARY)
        self._update_detail()

    def _update_detail(self):
        level = "taken"
        if self.selected is None:
            self.detail.configure(text="Cliquez sur un logement." if self.on_pick else
                                  "Cliquez sur un logement pour voir son état, double-cliquez pour ouvrir sa fiche.",
                                  fg=uc.COLOR_TEXT_MUTED)
        else:
            room = db.get_room(self.selected)
            text = f"Logement {self.selected} — aujourd'hui : {room['status']}"
            if room["occupant"]:
                text += f" ({room['occupant']})"
            if self.availability:
                level, state, detail = self.availability[self.selected]
                text += f"\nSur la période : {state}" + (f", {detail}" if detail else "")
            if room["surface_m2"]:
                text += f"  ·  {room['surface_m2']:.1f} m²".replace(".", ",")
            self.detail.configure(text=text, fg=uc.COLOR_TEXT)
        ok = self.selected is not None and (not self.on_pick or level != "taken")
        self.choose.configure(state="normal" if ok else "disabled",
                              bg=uc.COLOR_PRIMARY if ok else uc.shade(uc.COLOR_PRIMARY, 0.45))

    def _confirm(self):
        if self.selected is None:
            return
        if not self.on_pick:
            if self.on_open:
                self.on_open(self.selected)
            return
        dates = self._dates()
        if dates is None:
            uc.warn("Choisir un logement", "Corrigez d'abord les dates : le départ doit être après l'arrivée.")
            return
        # Relu ici : les dates ont pu changer juste avant le clic.
        level, state, detail = calc.rooms_availability(*dates, **self.exclude)[self.selected]
        if level == "taken":
            uc.warn("Logement déjà pris", f"Le logement {self.selected} n'est pas disponible sur cette période :\n{detail}")
            return
        if level == "warn" and not uc.confirm(
            "Logement à vérifier", f"Logement {self.selected} : {state} ({detail}).\n\nLe choisir quand même ?",
        ):
            return
        room_no = self.selected
        self.destroy()
        self.on_pick(room_no, *dates)
