"""Ouvrir à la vente les chambres d'un étage dont les travaux sont finis."""
import tkinter as tk
from tkinter import ttk

import db
import floors
import session
import ui_common as uc

CHECKED, UNCHECKED = "☑", "☐"
TITLE = "Étages en travaux"


class FloorsDialog(tk.Toplevel):
    def __init__(self, parent, on_saved):
        super().__init__(parent)
        self.on_saved = on_saved
        self.title(TITLE)
        self.transient(parent.winfo_toplevel())
        self.types = {t["code"]: t["label"] for t in db.list_room_types()}
        self.kind = {}      # type choisi pour chaque chambre pas encore ouverte
        self.checked = set()

        bottom = ttk.Frame(self, padding=(16, 8, 16, 16))
        bottom.pack(side="bottom", fill="x")
        ttk.Button(bottom, text="Fermer", command=self.destroy).pack(side="right")
        self.open_btn = uc.accent_button(bottom, "Ouvrir à la vente", self._open)
        self.open_btn.pack(side="right", padx=(0, 8))
        self.close_btn = ttk.Button(bottom, text="Remettre en travaux...", command=self._close)
        self.close_btn.pack(side="left")

        outer = ttk.Frame(self, padding=(16, 16, 16, 0))
        outer.pack(fill="both", expand=True)
        ttk.Label(
            outer, text="Quand les travaux d'un étage sont finis, choisissez-le, vérifiez les chambres cochées, puis "
                        "« Ouvrir à la vente » : elles deviennent réservables tout de suite.",
            foreground=uc.COLOR_TEXT_MUTED, wraplength=700, justify="left",
        ).pack(anchor="w", pady=(0, 10))

        side = ttk.Frame(outer)
        side.pack(side="left", fill="y", padx=(0, 16))
        self.floor_buttons = {}
        for floor in floors.PLANNED_FLOORS:
            b = tk.Button(side, relief="flat", bd=0, padx=14, pady=8, width=22, anchor="w", justify="left",
                          cursor="hand2", highlightthickness=1, highlightbackground=uc.COLOR_BORDER,
                          command=lambda f=floor: self._show(f))
            b.pack(fill="x", pady=(0, 6))
            self.floor_buttons[floor] = b

        main = ttk.Frame(outer)
        main.pack(side="left", fill="both", expand=True)
        tools = ttk.Frame(main)
        tools.pack(fill="x", pady=(0, 6))
        ttk.Button(tools, text="Tout cocher", command=lambda: self._check_all(True)).pack(side="left")
        ttk.Button(tools, text="Tout décocher", command=lambda: self._check_all(False)).pack(side="left", padx=(6, 16))
        ttk.Label(tools, text="Type des chambres cochées :").pack(side="left")
        for code, label in self.types.items():
            ttk.Button(tools, text=label, command=lambda c=code: self._set_type(c)).pack(side="left", padx=(6, 0))

        self.tree = ttk.Treeview(main, columns=("check", "room", "type", "pmr", "state"), show="headings",
                                 height=13, selectmode="none")
        for c, h, w in (("check", "", 40), ("room", "Chambre", 80), ("type", "Type", 100), ("pmr", "PMR", 60),
                        ("state", "Situation", 230)):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor="w" if c == "state" else "center")
        uc.pack_with_scrollbar(self.tree)
        self.tree.tag_configure("open", foreground=uc.COLOR_OK)
        self.tree.tag_configure("staff", foreground=uc.COLOR_TEXT_MUTED)
        self.tree.bind("<Button-1>", self._click)

        state_row = ttk.Frame(main)
        state_row.pack(fill="x", pady=(8, 0))
        ttk.Label(state_row, text="État à l'ouverture :").pack(side="left")
        self.v_status = tk.StringVar(value="Libre et sale")
        ttk.Radiobutton(state_row, text="À nettoyer (après travaux)", value="Libre et sale",
                        variable=self.v_status).pack(side="left", padx=(8, 0))
        ttk.Radiobutton(state_row, text="Déjà propre", value="Libre et propre",
                        variable=self.v_status).pack(side="left", padx=(12, 0))

        state = floors.planned_state()
        self._show(next((f for f in floors.PLANNED_FLOORS if state[f]["closed"]), floors.PLANNED_FLOORS[0]))
        uc.center_window(self, parent.winfo_toplevel())
        self.grab_set()

    def _show(self, floor):
        self.floor = floor
        self.checked = set(floors.planned_state()[floor]["closed"])
        self._draw()

    def _draw(self):
        state = floors.planned_state()
        for floor, button in self.floor_buttons.items():
            s, active = state[floor], floor == self.floor
            n_open, n_closed = len(s["open"]), len(s["closed"])
            text = ("Ouvert à la vente" if not n_closed else "En travaux" if not n_open else "Ouvert en partie")
            button.configure(
                text=f"{floors.floor_label(floor)}\n{text} ({n_open}/{n_open + n_closed})",
                font=uc.FONT_BOLD if active else uc.FONT_NORMAL,
                bg=uc.COLOR_PRIMARY if active else uc.COLOR_CARD, fg="#FFFFFF" if active else uc.COLOR_TEXT,
                activebackground=uc.COLOR_PRIMARY_DARK if active else uc.COLOR_BORDER_ACCENT,
                activeforeground="#FFFFFF" if active else uc.COLOR_TEXT,
            )
        self.tree.delete(*self.tree.get_children())
        s = state[self.floor]
        rooms = {r["room_no"]: r for r in db.list_rooms() + db.list_staff_rooms()}
        for no in sorted(s["open"] + s["closed"] + s["staff"]):
            room = rooms.get(no)
            if no in s["closed"]:
                values = (CHECKED if no in self.checked else UNCHECKED, no,
                          self.types.get(self.kind.get(no, "ST"), "ST"), "Oui" if floors.PLANNED[no]["pmr"] else "",
                          "En travaux")
                tag = "closed"
            else:
                tag = "open" if no in s["open"] else "staff"
                values = (CHECKED if no in self.checked else UNCHECKED if tag == "open" else "", no,
                          self.types.get(room["type"], room["type"]), "Oui" if room["pmr"] else "",
                          f"En vente — {room['status']}" if tag == "open" else "Chambre du personnel, jamais louée")
            self.tree.insert("", "end", iid=no, values=values, tags=(tag,))
        self.to_open = sorted(self.checked & set(s["closed"]))
        self.to_close = sorted(self.checked & set(s["open"]))
        n = len(self.to_open)
        self.open_btn.configure(text=f"Ouvrir {n} chambre(s) à la vente" if n else "Ouvrir à la vente",
                                state="normal" if n else "disabled",
                                bg=uc.COLOR_PRIMARY if n else uc.shade(uc.COLOR_PRIMARY, 0.45))
        self.close_btn.configure(state="normal" if self.to_close else "disabled")

    def _click(self, event):
        no = self.tree.identify_row(event.y)
        if not no or "staff" in self.tree.item(no, "tags"):
            return
        self.checked ^= {no}
        self._draw()

    def _check_all(self, on):
        s = floors.planned_state()[self.floor]
        self.checked = set(s["closed"] or s["open"]) if on else set()
        self._draw()

    def _set_type(self, code):
        if self.to_close:
            uc.warn(TITLE, "Le type d'une chambre déjà en vente se change dans sa fiche (onglet Chambres).")
        for no in self.to_open:
            self.kind[no] = code
        self._draw()

    def _open(self):
        label, status = floors.floor_label(self.floor), self.v_status.get()
        chosen = [(no, self.kind.get(no, "ST"), floors.PLANNED[no]["pmr"]) for no in self.to_open]
        counts = {}
        for _no, code, _pmr in chosen:
            counts[self.types.get(code, code)] = counts.get(self.types.get(code, code), 0) + 1
        if not uc.confirm(
            "Ouvrir à la vente",
            f"{label} : ajouter {len(chosen)} chambre(s) aux logements disponibles ?\n\n"
            + "\n".join(f"- {n} × {t}" for t, n in counts.items())
            + f"\n- État de départ : {status}\n\nVous pourrez les remettre en travaux si besoin.",
        ):
            return
        n = db.open_rooms(chosen, status)
        db.log_action(session.current_user(), "Étage : ouverture à la vente",
                      f"{label} — {n} chambre(s) : {', '.join(no for no, _, _ in chosen)}")
        self.checked = set()
        self.on_saved()
        self._draw()
        uc.info("Ouvert à la vente", f"{label} : {n} chambre(s) ajoutée(s). Elles sont réservables dès maintenant.")

    def _close(self):
        busy = [no for no in self.to_close if db.room_has_active_stays(no)]
        if busy:
            uc.warn(TITLE, "Ces chambres ont une réservation ou une convention en cours ou à venir :\n"
                           f"{', '.join(busy)}\n\nDéplacez d'abord les clients dans d'autres chambres.")
            return
        if not uc.confirm(
            "Remettre en travaux",
            f"Retirer {len(self.to_close)} chambre(s) de la vente ?\n{', '.join(self.to_close)}\n\n"
            "Les réservations passées sont conservées. Le type et le commentaire de ces chambres seront à ressaisir "
            "à leur réouverture.",
        ):
            return
        for no in self.to_close:
            db.delete_room(no)
        db.log_action(session.current_user(), "Étage : remise en travaux",
                      f"{floors.floor_label(self.floor)} — {', '.join(self.to_close)}")
        self.checked = set()
        self.on_saved()
        self._draw()
