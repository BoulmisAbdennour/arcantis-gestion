"""Ménage : imprimer la feuille de la femme de chambre, puis noter ce qui est fait."""
import tkinter as tk
from datetime import datetime
from tkinter import ttk

import calculations as calc
import db
import floors
import pdf_housekeeping
import session
import ui_common as uc

CHECKED, UNCHECKED = "☑", "☐"


class HousekeepingDialog(tk.Toplevel):
    def __init__(self, parent, on_saved):
        super().__init__(parent)
        self.on_saved = on_saved
        self.title("Ménage")
        self.transient(parent.winfo_toplevel())
        calc.sync_all_rooms_occupancy()

        who = ttk.Frame(self, padding=(16, 16, 16, 8))
        who.pack(fill="x")
        ttk.Label(who, text="Femme de chambre :").pack(side="left")
        self.v_name = tk.StringVar(value=db.get_setting("housekeeper_name", ""))
        ttk.Entry(who, textvariable=self.v_name, width=30).pack(side="left", padx=(8, 0))

        ttk.Button(self, text="Fermer", command=self.destroy).pack(side="bottom", anchor="e", padx=16, pady=(0, 14))
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        self.print_tab, self.done_tab = ttk.Frame(nb, padding=16), ttk.Frame(nb, padding=16)
        nb.add(self.print_tab, text="1. Imprimer la feuille")
        nb.add(self.done_tab, text="2. Noter les chambres faites")
        self._build_print()
        self._build_done()
        uc.center_window(self, parent.winfo_toplevel())
        self.grab_set()

    # ------------------------------------------------------------ feuille
    def _build_print(self):
        f = self.print_tab
        uc.section_title(f, "Étages").pack(anchor="w")
        self.floor_vars = {}
        box = ttk.Frame(f)
        box.pack(anchor="w", pady=(8, 14))
        for i, (floor, rooms) in enumerate(floors.group_by_floor(db.list_rooms())):
            n = sum(1 for r in rooms if r["status"] == "Libre et sale")
            var = self.floor_vars[floor] = tk.BooleanVar(value=True)
            ttk.Checkbutton(box, text=f"{floors.floor_label(floor)} ({n} à nettoyer)", variable=var).grid(
                row=i // 3, column=i % 3, sticky="w", padx=(0, 18), pady=2)
        uc.section_title(f, "Options").pack(anchor="w")
        self.v_stay = tk.BooleanVar(value=db.get_setting("housekeeping_stayovers") == "1")
        ttk.Checkbutton(f, text="Ajouter les chambres occupées (recouches)", variable=self.v_stay).pack(anchor="w", pady=(8, 0))
        self.v_split = tk.BooleanVar(value=db.get_setting("housekeeping_split") == "1")
        ttk.Checkbutton(f, text="Une feuille signée par étage (plusieurs personnes)",
                        variable=self.v_split).pack(anchor="w", pady=(4, 16))
        btns = ttk.Frame(f)
        btns.pack(anchor="w")
        uc.accent_button(btns, "Imprimer", lambda: self._produce(uc.print_pdf)).pack(side="left")
        ttk.Button(btns, text="Enregistrer le PDF...", command=lambda: self._produce(
            lambda title, gen: uc.save_pdf(title, gen, f"Feuille menage {datetime.now():%Y-%m-%d}.pdf"),
        )).pack(side="left", padx=8)

    def _produce(self, action):
        chosen = [f for f, v in self.floor_vars.items() if v.get()]
        if not chosen:
            uc.warn("Ménage", "Cochez au moins un étage.")
            return
        self._remember()
        name, stay, split = self.v_name.get(), self.v_stay.get(), self.v_split.get()
        action("Feuille de ménage", lambda path: pdf_housekeeping.export_housekeeping(
            path, housekeeper=name, include_stayovers=stay, only_floors=chosen, page_per_floor=split))

    def _remember(self):
        for key, value in (("housekeeper_name", self.v_name.get().strip()),
                           ("housekeeping_stayovers", "1" if self.v_stay.get() else "0"),
                           ("housekeeping_split", "1" if self.v_split.get() else "0")):
            if db.get_setting(key) != value:
                db.set_setting(key, value)

    # ------------------------------------------------------------- retour
    def _build_done(self):
        f = self.done_tab
        ttk.Label(f, text="D'après la feuille rendue : cochez les chambres terminées, elles passeront en « Libre et propre ».",
                  foreground=uc.COLOR_TEXT_MUTED).pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(row, text="Tout cocher", command=lambda: self._check_all(True)).pack(side="left")
        ttk.Button(row, text="Tout décocher", command=lambda: self._check_all(False)).pack(side="left", padx=6)
        self.done_btn = uc.accent_button(row, "Ménage fait", self._mark_done)
        self.done_btn.pack(side="right")
        self.tree = ttk.Treeview(f, columns=("check", "floor", "room", "info"), show="headings", height=10, selectmode="none")
        for c, h, w in (("check", "", 40), ("floor", "Étage", 120), ("room", "Chambre", 80), ("info", "", 300)):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor="w" if c in ("floor", "info") else "center")
        uc.pack_with_scrollbar(self.tree, pady=(8, 0))
        self.tree.tag_configure("urgent", foreground=uc.COLOR_DANGER)
        self.tree.bind("<Button-1>", self._click)
        self.checked = set()
        self._fill_done()

    def _fill_done(self):
        self.tree.delete(*self.tree.get_children())
        for floor, items in pdf_housekeeping.housekeeping_rooms():
            for i in items:
                no = i["room"]["room_no"]
                info = "Arrivée aujourd'hui" if i["arrival"] else i["note"]
                self.tree.insert("", "end", iid=no, values=("", floors.floor_label(floor), no, info),
                                 tags=("urgent",) if i["arrival"] else ())
        for r in db.list_staff_rooms():
            if r["status"] == "Libre et sale":
                self.tree.insert("", "end", iid=r["room_no"], values=("", "Personnel", r["room_no"], calc.staff_room_text(r)))
        self._show_checks()

    def _show_checks(self):
        self.checked &= set(self.tree.get_children())
        for no in self.tree.get_children():
            self.tree.set(no, "check", CHECKED if no in self.checked else UNCHECKED)
        n = len(self.checked)
        self.done_btn.configure(text=f"Ménage fait ({n})" if n else "Ménage fait", state="normal" if n else "disabled",
                                bg=uc.COLOR_PRIMARY if n else uc.shade(uc.COLOR_PRIMARY, 0.45))

    def _click(self, event):
        no = self.tree.identify_row(event.y)
        if no:
            self.checked ^= {no}
            self._show_checks()

    def _check_all(self, on):
        self.checked = set(self.tree.get_children()) if on else set()
        self._show_checks()

    def _mark_done(self):
        self._remember()
        name = self.v_name.get().strip() or session.current_user()
        done = sorted(self.checked)
        for no in done:
            db.update_room_status(no, "Libre et propre", None, db.get_room(no)["comment"])
            db.mark_room_cleaned(no, name)
        db.log_action(session.current_user(), "Ménage fait", f"{name or '—'} : {', '.join(done)}")
        self.on_saved()
        self._fill_done()
