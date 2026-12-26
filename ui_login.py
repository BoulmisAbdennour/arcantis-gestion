"""Identification optionnelle au démarrage : permet de savoir qui a fait
quoi (journal d'activité, ménage) quand plusieurs réceptionnistes
utilisent le même poste. Reste facultatif : tant qu'aucun utilisateur
n'est créé dans Paramètres > Utilisateurs, l'application démarre
directement sans rien demander."""
import tkinter as tk
from tkinter import ttk

import db
import session
import ui_common as uc


class LoginDialog(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Identification")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._skip)

        outer = ttk.Frame(self, padding=20)
        outer.pack(fill="both", expand=True)

        ttk.Label(outer, text="Qui êtes-vous ?", font=uc.FONT_SECTION).pack(anchor="w")
        ttk.Label(
            outer, text="Pour savoir qui a fait quoi dans le journal d'activité.",
            foreground=uc.COLOR_TEXT_MUTED,
        ).pack(anchor="w", pady=(2, 14))

        names = [r["name"] for r in db.list_staff(active_only=True)]
        self.name_var = tk.StringVar(value=names[0] if names else "")
        combo = ttk.Combobox(outer, textvariable=self.name_var, values=names, state="readonly", width=28)
        combo.pack(fill="x", pady=(0, 10))

        ttk.Label(outer, text="Code PIN").pack(anchor="w")
        self.pin_var = tk.StringVar()
        pin_entry = ttk.Entry(outer, textvariable=self.pin_var, show="*", width=28)
        pin_entry.pack(fill="x", pady=(2, 4))
        pin_entry.bind("<Return>", lambda e: self._login())

        self.error_label = ttk.Label(outer, text="", foreground=uc.COLOR_DANGER)
        self.error_label.pack(anchor="w", pady=(0, 10))

        btns = ttk.Frame(outer)
        btns.pack(fill="x", pady=(6, 0))
        ttk.Button(btns, text="Continuer sans identification", command=self._skip).pack(side="left")
        uc.accent_button(btns, "Se connecter", self._login).pack(side="right")

        uc.center_window(self, parent)
        combo.focus_set()

    def _login(self):
        name = self.name_var.get().strip()
        pin = self.pin_var.get().strip()
        if not name:
            self.error_label.configure(text="Choisissez votre nom.")
            return
        if not db.verify_staff_pin(name, pin):
            self.error_label.configure(text="Code PIN incorrect.")
            self.pin_var.set("")
            return
        session.set_current_user(name)
        self.destroy()

    def _skip(self):
        self.destroy()


def maybe_show_login(parent):
    """Affiche la fenêtre d'identification seulement si du personnel a été
    enregistré (sinon l'application reste utilisable sans rien demander)."""
    if db.list_staff(active_only=True):
        parent.wait_window(LoginDialog(parent))
