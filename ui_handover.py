"""Cahier de liaison : zone de notes partagées entre réceptionnistes, pour
signaler à toute l'équipe ce qui a changé pendant un service (panne,
client particulier, consigne de la direction...). Affiché bien en vue
sur l'onglet Accueil, puisque c'est le premier écran vu en prenant son
service."""
import tkinter as tk
from tkinter import ttk
from datetime import datetime

import db
import session
import ui_common as uc


def _relative(created_at):
    try:
        dt = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return created_at or ""
    delta = datetime.now() - dt
    if delta.days == 0 and delta.seconds < 3600:
        mins = max(delta.seconds // 60, 0)
        return "à l'instant" if mins == 0 else f"il y a {mins} min"
    if delta.days == 0:
        return dt.strftime("aujourd'hui %H:%M")
    if delta.days == 1:
        return dt.strftime("hier %H:%M")
    return dt.strftime("%d/%m/%Y %H:%M")


class HandoverFrame(tk.Frame):
    """Cahier de liaison : liste des dernières notes + formulaire d'ajout,
    toujours visible (pas caché derrière un bouton), pour que l'info
    circule entre les équipes qui se succèdent à la réception."""

    def __init__(self, parent, max_rows=30):
        super().__init__(parent, bg=uc.COLOR_CARD, highlightbackground=uc.COLOR_BORDER, highlightthickness=1)
        self.max_rows = max_rows

        head = tk.Frame(self, bg=uc.COLOR_CARD)
        head.pack(fill="x", padx=14, pady=(12, 6))
        bar = tk.Frame(head, bg=uc.COLOR_CORAL, width=4)
        bar.pack(side="left", fill="y", padx=(0, 8))
        tk.Label(
            head, text="Cahier de liaison — notes entre réceptionnistes", bg=uc.COLOR_CARD,
            fg=uc.COLOR_TEXT, font=uc.FONT_SECTION,
        ).pack(side="left", anchor="w")
        tk.Label(
            head, text="Visible par toute l'équipe — à lire en prenant son service",
            bg=uc.COLOR_CARD, fg=uc.COLOR_TEXT_MUTED, font=uc.FONT_SMALL,
        ).pack(side="left", padx=(10, 0))

        head_actions = tk.Frame(head, bg=uc.COLOR_CARD)
        head_actions.pack(side="right")

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=14, pady=(0, 10))

        columns = ("when", "author", "text")
        self.tree = ttk.Treeview(body, columns=columns, show="headings", height=3, selectmode="browse")
        self.tree.heading("when", text="Quand")
        self.tree.heading("author", text="Qui")
        self.tree.heading("text", text="Note")
        self.tree.column("when", width=120, anchor="center")
        self.tree.column("author", width=120, anchor="w")
        self.tree.column("text", width=560, anchor="w")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self._open_selected())
        uc.enable_row_hover(self.tree)

        scroll = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        scroll.pack(side="left", fill="y")
        self.tree.configure(yscrollcommand=scroll.set)

        form = ttk.Frame(self)
        form.pack(fill="x", padx=14, pady=(0, 12))
        ttk.Label(form, text="Qui :").pack(side="left")
        self.author_var = tk.StringVar(value=db.get_setting("last_note_author", ""))
        ttk.Entry(form, textvariable=self.author_var, width=16).pack(side="left", padx=(4, 12))
        ttk.Label(form, text="Note :").pack(side="left")
        self.text_var = tk.StringVar()
        entry = ttk.Entry(form, textvariable=self.text_var)
        entry.pack(side="left", fill="x", expand=True, padx=(4, 12))
        entry.bind("<Return>", lambda e: self._publish())
        uc.accent_button(form, "Publier", self._publish, kind="coral").pack(side="left")
        ttk.Button(head_actions, text="Supprimer", command=self._delete_selected).pack(side="right")
        ttk.Button(head_actions, text="Modifier...", command=self._open_selected).pack(side="right", padx=(0, 8))

        self.refresh()

    def refresh(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        for n in db.list_handover_notes(limit=self.max_rows):
            preview = " ".join(n["text"].split())
            if len(preview) > 90:
                preview = preview[:87] + "..."
            if n["edited_at"]:
                preview += "  (modifiée)"
            self.tree.insert(
                "", "end", iid=str(n["id"]),
                values=(_relative(n["created_at"]), n["author"] or "—", preview),
            )

    def _publish(self):
        text = self.text_var.get().strip()
        if not text:
            return
        author = self.author_var.get().strip()
        db.add_handover_note(author, text)
        db.set_setting("last_note_author", author)
        self.text_var.set("")
        self.refresh()

    def _selected_id(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _selected_note(self):
        id_ = self._selected_id()
        note = next((n for n in db.list_handover_notes(limit=self.max_rows) if n["id"] == id_), None)
        if note is None:
            uc.warn("Cahier de liaison", "Sélectionnez d'abord une note dans la liste.")
        return note

    def _open_selected(self):
        note = self._selected_note()
        if note is not None:
            NoteDialog(self, note, on_changed=self.refresh)

    def _delete_selected(self):
        note = self._selected_note()
        if note is not None and confirm_and_delete_note(note):
            self.refresh()


def confirm_and_delete_note(note):
    if not uc.confirm("Supprimer", f"Supprimer cette note du cahier de liaison ?\n\n{note['text'][:200]}"):
        return False
    db.log_action(session.current_user(), "Cahier de liaison : suppression",
                  f"{note['author'] or 'Anonyme'} : {note['text']}")
    db.delete_handover_note(note["id"])
    return True


class NoteDialog(tk.Toplevel):
    """Lire une note en entier, la modifier ou la supprimer."""

    def __init__(self, parent, note, on_changed):
        super().__init__(parent)
        self.note = note
        self.on_changed = on_changed
        self.title("Note du cahier de liaison")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        outer = ttk.Frame(self, padding=18)
        outer.pack(fill="both", expand=True)
        when = f"Écrite {_relative(note['created_at'])}"
        if note["edited_at"]:
            when += f", modifiée {_relative(note['edited_at'])}"
        ttk.Label(outer, text=when, foreground=uc.COLOR_TEXT_MUTED).pack(anchor="w")

        who = ttk.Frame(outer)
        who.pack(fill="x", pady=(10, 6))
        ttk.Label(who, text="Qui :").pack(side="left")
        self.author_var = tk.StringVar(value=note["author"] or "")
        ttk.Entry(who, textvariable=self.author_var, width=24).pack(side="left", padx=(6, 0))
        self.text = tk.Text(outer, width=58, height=8, wrap="word", font=uc.FONT_NORMAL, relief="solid", bd=1,
                            padx=8, pady=6)
        self.text.insert("1.0", note["text"])
        self.text.pack(fill="both", expand=True, pady=(0, 14))

        btns = ttk.Frame(outer)
        btns.pack(fill="x")
        ttk.Button(btns, text="Supprimer", command=self._delete).pack(side="left")
        ttk.Button(btns, text="Fermer sans enregistrer", command=self.destroy).pack(side="right")
        uc.accent_button(btns, "Enregistrer", self._save).pack(side="right", padx=(0, 8))
        uc.center_window(self, parent.winfo_toplevel())

    def _save(self):
        text = self.text.get("1.0", "end").strip()
        if not text:
            uc.warn("Cahier de liaison", "La note est vide. Pour l'enlever, utilisez « Supprimer ».")
            return
        author = self.author_var.get().strip()
        if (author, text) != (self.note["author"] or "", self.note["text"]):
            db.update_handover_note(self.note["id"], author, text)
            db.log_action(session.current_user(), "Cahier de liaison : modification",
                          f"Avant : {self.note['author'] or 'Anonyme'} : {self.note['text']}")
        self.on_changed()
        self.destroy()

    def _delete(self):
        if confirm_and_delete_note(self.note):
            self.on_changed()
            self.destroy()
