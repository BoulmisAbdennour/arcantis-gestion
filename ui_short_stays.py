"""Onglet 'Courts séjours' : liste des réservations + formulaire d'ajout/modif."""
import calendar
import os
import subprocess
import sys
import tempfile
import urllib.parse
import webbrowser
import tkinter as tk
from datetime import date, timedelta
from tkinter import filedialog, ttk

import calculations as calc
import db
import session
import ui_common as uc
from ui_room_picker import RoomPicker, room_summary


# Lignes chargées par section ("Afficher plus" en ajoute autant) : la liste
# reste rapide même avec plusieurs années de réservations.
PAGE = 150

WEEKDAYS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]

CANCEL_REASONS = [
    "Annulé par le client", "Client non présenté (no-show)", "Annulé par la plateforme",
    "Annulé par la résidence", "Paiement refusé", "Autre",
]


def confirm_and_delete(row):
    """Suppression définitive, après confirmation. Retourne True si faite."""
    invoice = db.get_invoice_for_stay(row["id"])
    if invoice:
        uc.warn(
            "Supprimer",
            f"La facture {invoice['invoice_no']} a été émise pour cette réservation : elle ne peut plus être "
            "supprimée, car la numérotation des factures doit rester continue.\n\n"
            "Si le client n'est pas venu, utilisez « Annuler la réservation... ».",
        )
        return False
    if not uc.confirm(
        "Supprimer",
        f"Supprimer définitivement la réservation de {row['client']} ({uc.iso_to_display(row['arrival'])}) ?\n\n"
        "La suppression sert aux erreurs de saisie. Si le client a annulé, répondez Non et utilisez "
        "« Annuler la réservation... » pour en garder la trace.",
    ):
        return False
    db.log_action(
        session.current_user(), "Réservation : suppression",
        f"{row['client']} — logement {row['room_no'] or '—'}, arrivée {uc.iso_to_display(row['arrival'])}",
    )
    db.delete_short_stay(row["id"])
    if row["room_no"]:
        calc.sync_room_occupancy(row["room_no"])
    return True


def overlap_text(conflicts):
    """Réservations et conventions (longs séjours) en conflit, en clair."""
    return "\n".join(
        f"- {c['occupant']} (long séjour, "
        + (f"départ le {uc.iso_to_display(c['departure'])})" if c["departure"] else "sans date de départ)")
        if "occupant" in c.keys() else
        f"- {c['client']} ({uc.iso_to_display(c['arrival'])} → {uc.iso_to_display(c['departure'])})"
        for c in conflicts
    )


class ShortStaysFrame(ttk.Frame):
    def __init__(self, parent, on_data_changed=None):
        super().__init__(parent)
        self.on_data_changed = on_data_changed
        self._build()
        # Rempli à l'ouverture de l'onglet (voir App.refresh_current_tab).

    def _notify_changed(self):
        """Rafraîchit cet onglet ainsi que Chambres / Accueil, puisqu'une
        réservation peut changer l'état d'un logement (voir _save)."""
        if self.on_data_changed:
            self.on_data_changed()
        else:
            self.refresh()

    def _build(self):
        # Jour affiché en tête de liste ; None = toujours aujourd'hui, même si
        # le programme reste ouvert après minuit.
        self.day = None
        self.limit = PAGE
        day_bar = uc.card(self)
        day_bar.pack(fill="x", padx=10, pady=(10, 0))
        ttk.Button(day_bar, text="‹ Veille", command=lambda: self._move_day(-1)).pack(side="left", padx=(8, 4), pady=6)
        self.day_label = tk.Label(day_bar, bg=uc.COLOR_CARD, fg=uc.COLOR_PRIMARY, font=uc.FONT_SECTION, width=30)
        self.day_label.pack(side="left")
        ttk.Button(day_bar, text="Lendemain ›", command=lambda: self._move_day(1)).pack(side="left", padx=4)
        ttk.Button(day_bar, text="Aujourd'hui", command=self._go_today).pack(side="left", padx=(4, 16))
        ttk.Label(day_bar, text="Aller au :", background=uc.COLOR_CARD).pack(side="left")
        self.v_goto = tk.StringVar()
        goto = ttk.Entry(day_bar, textvariable=self.v_goto, width=11)
        goto.pack(side="left", padx=(4, 16))
        goto.bind("<Return>", lambda e: self._go_to())
        self.day_summary = tk.Label(day_bar, bg=uc.COLOR_CARD, fg=uc.COLOR_TEXT, font=uc.FONT_BOLD)
        self.day_summary.pack(side="left")

        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", padx=10, pady=(8, 4))

        ttk.Label(toolbar, text="Rechercher :").pack(side="left")
        self.search_var = tk.StringVar()
        self._search_job = None
        self.search_var.trace_add("write", lambda *a: self._search_later())
        ttk.Entry(toolbar, textvariable=self.search_var, width=22).pack(side="left", padx=(4, 16))

        ttk.Label(toolbar, text="Afficher :").pack(side="left")
        self.view_var = tk.StringVar(value="Toutes")
        view = ttk.Combobox(toolbar, values=["Toutes", "Ce jour", "À venir", "Passées", "À encaisser", "Annulées"], textvariable=self.view_var,
                            width=10, state="readonly")
        view.pack(side="left", padx=(4, 0))
        view.bind("<<ComboboxSelected>>", lambda e: self._reset_limit())

        uc.accent_button(toolbar, "Nouvelle réservation...", self._add, icon="btn_plus").pack(side="right")
        ttk.Button(toolbar, text="Registre de police...", command=self._police_register).pack(side="right", padx=(0, 8))

        actions = ttk.Frame(self)
        actions.pack(fill="x", padx=10, pady=(0, 4))
        ttk.Label(actions, text="Réservation sélectionnée :", foreground=uc.COLOR_TEXT_MUTED).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Modifier...", command=self._edit_selected).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Facture...", command=self._invoice_selected).pack(side="left", padx=(0, 8))
        self.cancel_btn = ttk.Button(actions, text="Annuler la réservation...", command=self._toggle_cancel_selected)
        self.cancel_btn.pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Supprimer", command=self._delete_selected).pack(side="left")

        columns = ("day", "arrival", "departure", "nights", "room", "client", "channel", "price", "total", "collected", "balance", "status")
        headers = ["Ce jour", "Arrivée", "Départ", "Nuits", "Logt", "Client", "Canal", "Prix/nuit", "Total dû", "Encaissé", "Reste dû", "Statut"]
        self.tree = ttk.Treeview(self, columns=columns, show="headings", selectmode="browse")
        widths = [110, 90, 90, 50, 50, 155, 170, 80, 80, 80, 80, 145]
        for c, h, w in zip(columns, headers, widths):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor="center" if c not in ("day", "client", "channel", "status") else "w")
        uc.pack_with_scrollbar(self.tree, padx=10, pady=(0, 4))
        self.tree.bind("<Double-1>", lambda e: self._edit_selected() if self._selected_id() else None)
        self.tree.bind("<ButtonRelease-1>", self._on_click)
        self.tree.tag_configure("more", foreground=uc.COLOR_PRIMARY, font=uc.FONT_BOLD)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._update_cancel_button())
        self.tree.tag_configure("solde", foreground=uc.COLOR_OK)
        self.tree.tag_configure("partiel", foreground=uc.COLOR_WARN)
        self.tree.tag_configure("du", foreground=uc.COLOR_DANGER)
        self.tree.tag_configure("owner", foreground=uc.COLOR_OWNER)
        self.tree.tag_configure("annulee", foreground="#9CA3AF", font=uc.FONT_STRIKE)
        self.tree.tag_configure("odd", background="#F8FAFC")
        self.tree.tag_configure("today", background="#FEF9E7")
        self.tree.tag_configure("group", background=uc.COLOR_BORDER_ACCENT, foreground=uc.COLOR_PRIMARY_DARK,
                                font=uc.FONT_BOLD)
        uc.enable_row_hover(self.tree)

        self.summary_var = tk.StringVar()
        ttk.Label(self, textvariable=self.summary_var, font=uc.FONT_BOLD).pack(anchor="w", padx=10, pady=(0, 10))

    def _search_later(self):
        """Attend la fin de la frappe plutôt que de chercher à chaque lettre."""
        if self._search_job:
            self.after_cancel(self._search_job)
        self._search_job = self.after(250, self._search_now)

    def _search_now(self):
        self._search_job = None
        self._reset_limit()

    def _move_day(self, delta):
        day = (self.day or date.today()) + timedelta(days=delta)
        self.day = None if day == date.today() else day
        self.refresh()
        self.tree.yview_moveto(0)

    def _go_to(self):
        day = uc.parse_date_str(self.v_goto.get())
        if day is None:
            uc.warn("Courts séjours", "Date invalide (format JJ/MM/AAAA).")
            return
        self.v_goto.set("")
        self.day = None if day == date.today() else day
        self._reset_limit()
        self.tree.yview_moveto(0)

    def _go_today(self):
        self.day = None
        self.refresh()
        self.tree.yview_moveto(0)

    def refresh(self):
        selected = self.tree.selection()
        scroll = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        day = self.day or date.today()
        iso = day.isoformat()
        is_today = day == date.today()
        search = self.search_var.get().strip() or None
        view = self.view_var.get()

        day_rows, _ = db.short_stays_view("day", iso)
        groups = calc.group_stays_by_day(day_rows, day)
        self.day_label.configure(
            text=("Aujourd'hui, " if is_today else "") + f"{WEEKDAYS[day.weekday()].lower() if is_today else WEEKDAYS[day.weekday()]} {calc.fmt_date(day)}")
        self.day_summary.configure(
            text=f"{len(groups['arrivals'])} arrivée(s)  ·  {len(groups['departures'])} départ(s)  ·  "
                 f"{len(groups['present'])} déjà présent(s)")

        stats = {"n": 0, "cancelled": 0, "kept": 0.0, "due": 0.0, "balance": 0.0}
        if view == "À encaisser":
            rows = [r for r in db.list_unpaid_candidates(iso, search) if calc.short_stay_totals(r)["balance_due"] > 0.009]
            self._insert_section("unpaid", "À ENCAISSER", [(r, "") for r in rows[:self.limit]], len(rows), stats)
            if len(rows) > self.limit:  # les totaux portent sur tous, même non affichés
                totals = [calc.short_stay_totals(r) for r in rows]
                stats.update(n=len(rows), due=sum(t["total_due"] for t in totals),
                             balance=sum(t["balance_due"] for t in totals))
        else:
            if search:
                groups = calc.group_stays_by_day(db.short_stays_view("day", iso, search)[0], day)
            if view in ("Toutes", "Ce jour"):
                rows = [(r, label) for key, label in
                        (("arrivals", "Arrivée"), ("departures", "Départ"), ("present", "Présent")) for r in groups[key]]
                self._insert_section("today", "AUJOURD'HUI" if is_today else "CE JOUR", rows, len(rows), stats)
            for name, key, title in (("À venir", "upcoming", "À VENIR"), ("Passées", "past", "PASSÉES"),
                                     ("Annulées", "cancelled", "ANNULÉES")):
                if view not in ("Toutes", name):
                    continue
                rows, total = db.short_stays_view(key, iso, search, limit=self.limit)
                if rows:
                    self._insert_section(key, title, [(r, "") for r in rows], total, stats)

        parts = []
        if view != "Annulées":
            parts += [f"{stats['n']} réservation(s)", f"Total dû : {uc.euros(stats['due'])}",
                      f"Reste à encaisser : {uc.euros(stats['balance'])}"]
        if stats["cancelled"] or view == "Annulées":
            parts.append(f"{stats['cancelled']} annulée(s)"
                         + (f" — {uc.euros(stats['kept'])} conservés" if stats["kept"] else ""))
        self.summary_var.set("  ·  ".join(parts))

        kept_selection = [i for i in selected if self.tree.exists(i)]
        if kept_selection:
            self.tree.selection_set(kept_selection)
        self.tree.yview_moveto(scroll)
        self._update_cancel_button()

    def _insert_section(self, key, title, rows, total, stats):
        count = f"{total} séjour(s)" if total == len(rows) else f"{len(rows)} sur {total}"
        self.tree.insert("", "end", iid=f"group-{key}", tags=("group",), values=(title, count) + ("",) * 10)
        for idx, (r, label) in enumerate(rows):
            t = calc.short_stay_totals(r)
            if r["cancelled"]:
                stats["cancelled"] += 1
                stats["kept"] += t["total_collected"]
                tag = "annulee"
            else:
                stats["n"] += 1
                stats["due"] += t["total_due"]
                stats["balance"] += t["balance_due"]
                if t["is_owner_free"]:
                    tag = "owner"
                elif t["status"] == "Soldé":
                    tag = "solde"
                else:
                    tag = "partiel" if t["status"] == "Partiellement encaissé" else "du"
            self._insert_row(r, t, label, (tag, "today" if key == "today" else "odd" if idx % 2 else "even"))
        if total > len(rows):
            self.tree.insert("", "end", iid=f"more-{key}", tags=("more",),
                             values=("Afficher plus", "▼") + ("",) * 3 + (f"{total - len(rows)} autres",) + ("",) * 6)

    def _show_more(self):
        self.limit += PAGE
        self.refresh()

    def _on_click(self, event):
        row = self.tree.identify_row(event.y)
        if row.startswith("more-"):
            self.after_idle(self._show_more)

    def _reset_limit(self):
        self.limit = PAGE
        self.refresh()

    def _insert_row(self, r, t, label, tags):
        price = ("≈ " if t["price_is_average"] else "") + uc.euros(t["effective_nightly_price"])
        self.tree.insert(
            "", "end", iid=str(r["id"]), tags=tags,
            values=(
                label, uc.iso_to_display(r["arrival"]), uc.iso_to_display(r["departure"]), t["nights"],
                r["room_no"] or "", r["client"], r["channel"] or "",
                price, uc.euros(t["total_due"]), uc.euros(t["total_collected"]),
                uc.euros(t["balance_due"]), t["status"],
            ),
        )

    def _update_cancel_button(self):
        id_ = self._selected_id()
        row = db.get_short_stay(id_) if id_ is not None else None
        self.cancel_btn.configure(
            text="Rétablir la réservation" if row and row["cancelled"] else "Annuler la réservation..."
        )

    def _toggle_cancel_selected(self):
        id_ = self._selected_id()
        if id_ is None:
            uc.warn("Courts séjours", "Sélectionnez d'abord une réservation.")
            return
        row = db.get_short_stay(id_)
        if not row["cancelled"]:
            CancelDialog(self, row, on_saved=self._notify_changed)
            return
        message = f"Rétablir la réservation de {row['client']} ({uc.iso_to_display(row['arrival'])}) ?"
        conflicts = db.overlapping_short_stays(row["room_no"], row["arrival"], row["departure"], exclude_id=id_)
        conflicts += db.overlapping_long_stays(row["room_no"], row["arrival"], row["departure"])
        if conflicts:
            message += (f"\n\nAttention, le logement {row['room_no']} a été réservé entre-temps :\n"
                        + overlap_text(conflicts))
        if uc.confirm("Rétablir", message):
            db.restore_short_stay(id_)
            db.log_action(
                session.current_user(), "Réservation : rétablie",
                f"{row['client']} — logement {row['room_no'] or '—'}, arrivée {uc.iso_to_display(row['arrival'])}",
            )
            if row["room_no"]:
                calc.sync_room_occupancy(row["room_no"])
            self._notify_changed()

    def _selected_id(self):
        sel = self.tree.selection()  # les titres de groupe ne sont pas des réservations
        return int(sel[0]) if sel and sel[0].isdigit() else None

    def _add(self):
        ShortStayDialog(self, None, on_saved=self._notify_changed)

    def _edit_selected(self):
        id_ = self._selected_id()
        if id_ is None:
            uc.warn("Courts séjours", "Sélectionnez d'abord une réservation.")
            return
        ShortStayDialog(self, db.get_short_stay(id_), on_saved=self._notify_changed)

    def _delete_selected(self):
        id_ = self._selected_id()
        if id_ is None:
            uc.warn("Courts séjours", "Sélectionnez d'abord une réservation.")
            return
        if confirm_and_delete(db.get_short_stay(id_)):
            self._notify_changed()

    def _invoice_selected(self):
        id_ = self._selected_id()
        if id_ is None:
            uc.warn("Facture", "Sélectionnez d'abord une réservation.")
            return
        row = db.get_short_stay(id_)
        if row["cancelled"]:
            uc.warn("Facture", "Cette réservation est annulée : aucune facture ne peut être émise.")
            return
        InvoiceActionDialog(self, row)

    def _police_register(self):
        PoliceRegisterDialog(self)


class CancelDialog(tk.Toplevel):
    """Annule une réservation en gardant sa trace : date, motif, et montant
    éventuellement conservé."""

    def __init__(self, parent, row, on_saved):
        super().__init__(parent)
        self.row = row
        self.on_saved = on_saved
        self.collected = (row["accom_collected"] or 0) + (row["tax_collected"] or 0)
        self.title("Annuler la réservation")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        outer = ttk.Frame(self, padding=18)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text=row["client"], font=uc.FONT_BOLD).pack(anchor="w")
        ttk.Label(
            outer,
            text=f"Logement {row['room_no'] or '—'}  ·  {calc.fmt_date(row['arrival'])} → {calc.fmt_date(row['departure'])}"
                 f"\nDéjà encaissé : {uc.euros(self.collected)}",
            foreground=uc.COLOR_TEXT_MUTED, justify="left",
        ).pack(anchor="w", pady=(4, 12))

        invoice = db.get_invoice_for_stay(row["id"])
        if invoice:
            ttk.Label(
                outer,
                text=f"La facture {invoice['invoice_no']} a déjà été émise : un avoir est à établir avec votre comptable.",
                foreground=uc.COLOR_DANGER, wraplength=430, justify="left",
            ).pack(anchor="w", pady=(0, 12))

        def line(label):
            fr = ttk.Frame(outer)
            fr.pack(fill="x", pady=3)
            ttk.Label(fr, text=label, width=22, anchor="w").pack(side="left")
            return fr

        fr = line("Date d'annulation")
        self.date_field = uc.DateField(fr, initial=uc.today_display())
        self.date_field.pack(side="left")

        self.v_reason = tk.StringVar(value=CANCEL_REASONS[0])
        ttk.Combobox(line("Motif"), values=CANCEL_REASONS, textvariable=self.v_reason, width=30).pack(side="left")

        # Rien n'est supposé si de l'argent a été encaissé : la réception doit
        # dire ce qui est gardé et ce qui est remboursé.
        self.v_kept = tk.StringVar(value="" if self.collected else "0")
        ttk.Entry(line("Montant conservé (€)"), textvariable=self.v_kept, width=12).pack(side="left")
        self.refund_label = ttk.Label(outer, foreground=uc.COLOR_TEXT_MUTED, wraplength=430, justify="left")
        self.refund_label.pack(anchor="w", pady=(4, 0))
        self.v_kept.trace_add("write", lambda *a: self._show_refund())
        self._show_refund()

        btns = ttk.Frame(outer)
        btns.pack(fill="x", pady=(16, 0))
        ttk.Button(btns, text="Ne rien changer", command=self.destroy).pack(side="right")
        uc.accent_button(btns, "Confirmer l'annulation", self._save, kind="danger").pack(side="right", padx=(0, 8))
        uc.center_window(self, parent.winfo_toplevel())

    def _kept(self):
        try:
            value = float(self.v_kept.get().strip().replace(",", "."))
        except ValueError:
            return None
        return value if 0 <= value < float("inf") else None

    def _show_refund(self):
        kept = self._kept()
        if kept is None:
            text = "Indiquez le montant que la résidence garde (0 si tout est remboursé)."
        elif kept < self.collected:
            text = f"À rembourser au client : {uc.euros(self.collected - kept)}"
        else:
            text = "Aucun remboursement à faire."
        self.refund_label.configure(text=text)

    def _save(self):
        kept = self._kept()
        if kept is None:
            uc.warn("Annulation", "Indiquez le montant conservé (0 si tout est remboursé).")
            return
        if not self.date_field.is_valid():
            uc.warn("Annulation", "Date d'annulation invalide (format JJ/MM/AAAA).")
            return
        reason = self.v_reason.get().strip()
        db.cancel_short_stay(self.row["id"], self.date_field.get_iso(), reason, kept)
        db.log_action(
            session.current_user(), "Réservation : annulation",
            f"{self.row['client']} — logement {self.row['room_no'] or '—'}, "
            f"arrivée {uc.iso_to_display(self.row['arrival'])} — {reason or 'sans motif'}, conservé {uc.euros(kept)}",
        )
        if self.row["room_no"]:
            calc.sync_room_occupancy(self.row["room_no"])
        self.on_saved()
        self.destroy()


class PoliceRegisterDialog(tk.Toplevel):
    """Registre des voyageurs : export PDF des clients sur une période,
    avec nationalité / date de naissance / n° de pièce quand renseignés."""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("Registre de police")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        outer = ttk.Frame(self, padding=18)
        outer.pack(fill="both", expand=True)
        uc.section_title(outer, "Période (arrivées / séjours concernés)").pack(anchor="w")

        self.period_var = tk.StringVar(value="month")
        period_fr = ttk.Frame(outer)
        period_fr.pack(anchor="w", pady=(6, 10))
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
        btns.pack(fill="x", pady=(10, 0))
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
            uc.warn("Registre de police", "Dates invalides (format JJ/MM/AAAA).")
            return False
        return self.date_from.get_iso(), self.date_to.get_iso()

    def _print(self):
        date_range = self._date_range()
        if date_range is False:
            return
        import pdf_police_register
        if uc.print_pdf("Registre de police",
                        lambda path: pdf_police_register.export_police_register(path, *date_range)):
            self.destroy()

    def _generate(self):
        date_range = self._date_range()
        if date_range is False:
            return
        path = filedialog.asksaveasfilename(
            title="Enregistrer le registre", defaultextension=".pdf",
            initialfile="Registre de police.pdf", filetypes=[("Document PDF", "*.pdf")],
        )
        if not path:
            return
        try:
            import pdf_police_register
            pdf_police_register.export_police_register(path, *date_range)
        except Exception as exc:  # noqa: BLE001
            uc.error("Registre de police", f"Échec de la génération :\n{exc}")
            return
        uc.info("Document créé", f"Fichier créé :\n{path}")
        self.destroy()


class InvoiceActionDialog(tk.Toplevel):
    """Génère la facture (ou l'attestation de mise à disposition gracieuse
    pour un invité de la direction) et propose de l'enregistrer,
    de l'imprimer, ou de préparer un email avec le PDF prêt à joindre."""

    def __init__(self, parent, row):
        super().__init__(parent)
        self.row = row
        self.totals = calc.short_stay_totals(row)
        is_owner = self.totals["is_owner_free"]
        self.doc_word = "attestation" if is_owner else "facture"
        self.title("Attestation de mise à disposition" if is_owner else "Facture")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        outer = ttk.Frame(self, padding=18)
        outer.pack(fill="both", expand=True)

        ttk.Label(outer, text=row["client"], font=uc.FONT_BOLD).pack(anchor="w")
        amount_txt = uc.euros(self.totals["total_due"]) + ("  (gracieux)" if is_owner else "")
        ttk.Label(
            outer,
            text=f"Logement {row['room_no'] or '—'}  ·  {calc.fmt_date(row['arrival'])} → {calc.fmt_date(row['departure'])}\n"
                 f"Montant : {amount_txt}",
            foreground=uc.COLOR_TEXT_MUTED, justify="left",
        ).pack(anchor="w", pady=(4, 12))

        if is_owner:
            ttk.Label(
                outer,
                text="Invité de la direction : aucune facture n'est émise, seulement\n"
                     "une attestation de mise à disposition gracieuse (0 €).",
                foreground=uc.COLOR_OWNER, justify="left",
            ).pack(anchor="w", pady=(0, 12))
        if not row["client_email"]:
            ttk.Label(
                outer,
                text="Astuce : renseignez l'email du client dans la réservation pour préremplir l'envoi.",
                foreground=uc.COLOR_TEXT_MUTED, font=uc.FONT_SMALL,
            ).pack(anchor="w", pady=(0, 10))

        btns = ttk.Frame(outer)
        btns.pack(fill="x", pady=(4, 0))
        ttk.Button(btns, text="Fermer", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="Imprimer...", command=self._print).pack(side="right", padx=(0, 8))
        uc.accent_button(btns, "Envoyer par email...", self._email).pack(side="right", padx=(0, 8))
        ttk.Button(btns, text="Enregistrer le PDF...", command=self._save_pdf).pack(side="left")

        uc.center_window(self, parent.winfo_toplevel())

    def _generate(self, path):
        import pdf_invoice
        pdf_invoice.export_invoice(path, self.row["id"])

    def _default_name(self):
        word = "Attestation" if self.totals["is_owner_free"] else "Facture"
        date_part = (calc.fmt_date(self.row["arrival"]) or "").replace("/", "-")
        return f"{word} {self.row['client']} {date_part}.pdf"

    def _save_pdf(self):
        path = filedialog.asksaveasfilename(
            title=f"Enregistrer l'{self.doc_word}", defaultextension=".pdf",
            initialfile=self._default_name(), filetypes=[("Document PDF", "*.pdf")],
        )
        if not path:
            return None
        try:
            self._generate(path)
        except Exception as exc:  # noqa: BLE001
            uc.error("Facture", f"Échec de la génération :\n{exc}")
            return None
        uc.info("Document créé", f"Fichier créé :\n{path}")
        return path

    def _print(self):
        uc.print_pdf("Impression", self._generate)

    def _email(self):
        fd, path = tempfile.mkstemp(suffix=".pdf", prefix="arcantis_")
        os.close(fd)
        try:
            self._generate(path)
        except Exception as exc:  # noqa: BLE001
            uc.error("Email", f"Échec de la génération :\n{exc}")
            return

        hotel_name = db.get_setting("hotel_name", db.APP_NAME)
        to = self.row["client_email"] or ""
        subject = f"Votre {self.doc_word} — {hotel_name}"
        body = (
            f"Bonjour {self.row['client']},\n\n"
            f"Veuillez trouver ci-joint votre {self.doc_word}.\n\n"
            f"Cordialement,\n{hotel_name}"
        )
        mailto = "mailto:" + urllib.parse.quote(to) + "?subject=" + urllib.parse.quote(subject) + \
                 "&body=" + urllib.parse.quote(body)
        webbrowser.open(mailto)
        try:
            if sys.platform.startswith("win"):
                subprocess.run(["explorer", "/select,", path], check=False)
            elif sys.platform == "darwin":
                subprocess.run(["open", "-R", path], check=False)
            else:
                subprocess.run(["xdg-open", os.path.dirname(path)], check=False)
        except OSError:
            pass
        uc.info(
            "Email préparé",
            "Votre logiciel de messagerie habituel s'est ouvert, avec le destinataire, l'objet et le message "
            "déjà remplis.\n\nPar sécurité, les emails ne peuvent pas joindre un fichier automatiquement : le "
            "dossier contenant le PDF vient de s'ouvrir, pensez à le glisser dans l'email avant de l'envoyer.\n\n"
            f"Fichier :\n{path}",
        )


class ShortStayDialog(tk.Toplevel):
    def __init__(self, parent, row, on_saved):
        super().__init__(parent)
        self.row = row
        self.is_new = row is None
        self.on_saved = on_saved
        self.title("Nouvelle réservation courts séjours" if self.is_new else f"Réservation #{row['id']}")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        outer = ttk.Frame(self, padding=16)
        outer.pack(fill="both", expand=True)

        left = ttk.Frame(outer)
        left.pack(side="left", fill="y", padx=(0, 20))
        right = ttk.Frame(outer)
        right.pack(side="left", fill="y")
        identity = ttk.Frame(right)  # placé sous le calcul, en fin de construction

        g = dict(row) if row else {}
        rooms = [r["room_no"] for r in db.list_rooms()]
        self.known_rooms = set(rooms)
        channels = [c["name"] for c in db.list_channels()]
        pay_modes = [p["name"] for p in db.list_payment_modes()]

        self.v_resno = tk.StringVar(value=g.get("reservation_no") or "")
        self.v_bdate = tk.StringVar(value=uc.iso_to_display(g.get("booking_date")) if g else uc.today_display())
        self.v_room = tk.StringVar(value=g.get("room_no") or "")
        self.v_client = tk.StringVar(value=g.get("client") or "")
        self.v_phone = tk.StringVar(value=g.get("phone") or "")
        self.v_email = tk.StringVar(value=g.get("client_email") or "")
        self.v_address = tk.StringVar(value=g.get("client_address") or "")
        self.v_nationality = tk.StringVar(value=g.get("client_nationality") or "")
        self.v_id_number = tk.StringVar(value=g.get("client_id_number") or "")
        self.v_channel = tk.StringVar(value=g.get("channel") or "")
        self.v_guests = tk.StringVar(value=str(g.get("guests")) if g.get("guests") is not None else "1")
        self.v_exempt = tk.StringVar(value=str(g.get("guests_exempt")) if g.get("guests_exempt") is not None else "0")
        self.v_price = tk.StringVar(value=str(g.get("nightly_price")) if g.get("nightly_price") is not None else "0")
        self.v_accom_override = tk.StringVar(
            value=str(g.get("accommodation_amount_override"))
            if g.get("accommodation_amount_override") is not None else ""
        )
        self.v_pay_accom = tk.StringVar(value=g.get("payment_mode_accom") or "")
        self.v_accom_coll = tk.StringVar(value=str(g.get("accom_collected")) if g.get("accom_collected") is not None else "0")
        self.v_pay_tax = tk.StringVar(value=g.get("payment_mode_tax") or "")
        self.v_tax_coll = tk.StringVar(value=str(g.get("tax_collected")) if g.get("tax_collected") is not None else "0")
        self.v_notes = tk.StringVar(value=g.get("notes") or "")

        def text_row(parent, label, widget_factory, wraplength=None):
            fr = ttk.Frame(parent)
            ttk.Label(fr, text=label, width=23, anchor="w", wraplength=wraplength).pack(side="left")
            widget = widget_factory(fr)
            widget.pack(side="left", fill="x", expand=True)
            fr.pack(fill="x", pady=3)
            return widget

        def date_row(parent, label, field):
            fr = ttk.Frame(parent)
            ttk.Label(fr, text=label, width=23, anchor="w").pack(side="left")
            fr.pack(fill="x", pady=3)
            field.master_row = fr
            return fr

        text_row(left, "N° réservation", lambda p: ttk.Entry(p, textvariable=self.v_resno, width=24))

        bdate_row = ttk.Frame(left)
        ttk.Label(bdate_row, text="Date de réservation", width=23, anchor="w").pack(side="left")
        self.bdate_field = uc.DateField(bdate_row, initial=self.v_bdate.get())
        self.bdate_field.pack(side="left")
        bdate_row.pack(fill="x", pady=3)

        def room_field(p):
            fr = ttk.Frame(p)
            uc.accent_button(fr, "Choisir...", self._pick_room).pack(side="right", padx=(6, 0))
            ttk.Combobox(fr, values=rooms, textvariable=self.v_room, width=8).pack(side="left", fill="x", expand=True)
            return fr
        text_row(left, "Logement", room_field)
        self.room_info = ttk.Label(left, font=uc.FONT_SMALL)
        self.room_info.pack(anchor="e")
        text_row(left, "Client", lambda p: ttk.Entry(p, textvariable=self.v_client, width=24))
        text_row(left, "Téléphone", lambda p: ttk.Entry(p, textvariable=self.v_phone, width=24))
        text_row(left, "Email (pour la facture)", lambda p: ttk.Entry(p, textvariable=self.v_email, width=24))
        text_row(
            left, "Adresse (pour la facture)", lambda p: ttk.Entry(p, textvariable=self.v_address, width=24),
            wraplength=140,
        )
        text_row(
            identity, "Nationalité", lambda p: ttk.Entry(p, textvariable=self.v_nationality, width=24),
            wraplength=140,
        )
        bdate_c_row = ttk.Frame(identity)
        ttk.Label(bdate_c_row, text="Date de naissance", width=23, anchor="w", wraplength=140).pack(side="left")
        self.birthdate_field = uc.DateField(bdate_c_row, initial=uc.iso_to_display(g.get("client_birthdate")) if g.get("client_birthdate") else "")
        self.birthdate_field.pack(side="left")
        bdate_c_row.pack(fill="x", pady=3)
        text_row(
            identity, "N° pièce d'identité",
            lambda p: ttk.Entry(p, textvariable=self.v_id_number, width=24), wraplength=140,
        )
        text_row(left, "Canal de réservation", lambda p: ttk.Combobox(p, values=channels, textvariable=self.v_channel, width=21, state="readonly"))

        arr_row = ttk.Frame(left)
        ttk.Label(arr_row, text="Date d'arrivée", width=23, anchor="w").pack(side="left")
        self.arr_field = uc.DateField(arr_row, initial=uc.iso_to_display(g.get("arrival")) if g.get("arrival") else uc.today_display())
        self.arr_field.pack(side="left")
        arr_row.pack(fill="x", pady=3)

        dep_row = ttk.Frame(left)
        ttk.Label(dep_row, text="Date de départ", width=23, anchor="w").pack(side="left")
        self.dep_field = uc.DateField(dep_row, initial=uc.iso_to_display(g.get("departure")) if g.get("departure") else "")
        self.dep_field.pack(side="left")
        dep_row.pack(fill="x", pady=3)

        text_row(left, "Nombre de personnes", lambda p: ttk.Entry(p, textvariable=self.v_guests, width=24))
        text_row(left, "Dont exonérés (mineurs)", lambda p: ttk.Entry(p, textvariable=self.v_exempt, width=24))
        self.price_entry = text_row(left, "Prix de la nuitée (€)", lambda p: ttk.Entry(p, textvariable=self.v_price, width=24))
        text_row(
            left, "OU montant total reçu",
            lambda p: ttk.Entry(p, textvariable=self.v_accom_override, width=24),
            wraplength=140,
        )
        text_row(left, "Observations", lambda p: ttk.Entry(p, textvariable=self.v_notes, width=24))

        # Encaissements dans la colonne de droite : la fenêtre reste assez
        # basse pour que "Enregistrer" soit visible sur un petit écran.
        ttk.Label(right, text="Encaissements", font=uc.FONT_BOLD).pack(anchor="w", pady=(0, 8))
        text_row(right, "Mode paiement héberg.", lambda p: ttk.Combobox(p, values=pay_modes, textvariable=self.v_pay_accom, width=21))
        text_row(right, "Hébergement reçu (€)", lambda p: ttk.Entry(p, textvariable=self.v_accom_coll, width=24))
        text_row(right, "Mode paiement taxe", lambda p: ttk.Combobox(p, values=pay_modes, textvariable=self.v_pay_tax, width=21))
        text_row(right, "Taxe de séjour reçue (€)", lambda p: ttk.Entry(p, textvariable=self.v_tax_coll, width=24))
        ttk.Button(right, text="Tout est réglé", command=self._mark_paid).pack(anchor="e", pady=(4, 0))
        ttk.Separator(right, orient="horizontal").pack(fill="x", pady=12)

        # ---- panneau de calcul (lecture seule) -----------------------
        if g.get("cancelled"):
            ttk.Label(
                right,
                text=f"Réservation annulée le {uc.iso_to_display(g.get('cancelled_at'))}"
                     + (f" — {g['cancel_reason']}" if g.get("cancel_reason") else ""),
                foreground=uc.COLOR_DANGER, font=uc.FONT_BOLD, wraplength=320, justify="left",
            ).pack(anchor="w", pady=(0, 8))
        ttk.Label(right, text="Calcul automatique", font=uc.FONT_BOLD).pack(anchor="w", pady=(0, 8))
        self.owner_notice = ttk.Label(
            right, text="",
            foreground=uc.COLOR_OWNER, font=uc.FONT_SMALL, wraplength=410, justify="left",
        )
        self.repeat_notice = ttk.Label(
            right, text="", foreground=uc.COLOR_PRIMARY, font=uc.FONT_SMALL, wraplength=230, justify="left",
        )
        self.calc_labels = {}
        for key, label in [
            ("nights", "Nuits"), ("accommodation_amount", "Montant hébergement"),
            ("tourist_tax_due", "Taxe de séjour due"), ("total_due", "Total dû"),
            ("total_collected", "Total encaissé"), ("balance_due", "Reste à encaisser"),
            ("status", "Statut"),
        ]:
            fr = ttk.Frame(right)
            fr.pack(fill="x", pady=2)
            ttk.Label(fr, text=label + " :", width=22, anchor="w").pack(side="left")
            val = ttk.Label(fr, text="—", font=uc.FONT_BOLD)
            val.pack(side="left")
            self.calc_labels[key] = val

        ttk.Separator(right, orient="horizontal").pack(fill="x", pady=12)
        ttk.Label(right, text="Facture et registre de police", font=uc.FONT_BOLD).pack(anchor="w", pady=(0, 4))
        identity.pack(fill="x")

        self.bottom = ttk.Frame(self, padding=(16, 0, 16, 16))
        self.bottom.pack(fill="x")
        if not self.is_new:
            ttk.Button(self.bottom, text="Supprimer", command=self._delete).pack(side="left")
        ttk.Button(self.bottom, text="Fermer sans enregistrer", command=self.destroy).pack(side="right")
        uc.accent_button(self.bottom, "Enregistrer", self._save).pack(side="right", padx=(0, 8))

        for var in (self.v_guests, self.v_exempt, self.v_price, self.v_accom_override, self.v_channel, self.v_accom_coll, self.v_tax_coll):
            var.trace_add("write", lambda *a: self._recalc())
        self.arr_field.var.trace_add("write", lambda *a: self._recalc())
        self.dep_field.var.trace_add("write", lambda *a: self._recalc())

        def _toggle_price_field(*a):
            # Le prix/nuit saisi est ignoré tant qu'un montant hébergement
            # total est renseigné : désactiver le champ évite toute
            # confusion sur celui des deux qui compte réellement. Même chose
            # si le canal est celui des invités de la direction (rien à payer)
            # ou d'un montant fixe (seul le montant total compte).
            channel = self.v_channel.get()
            disabled = (db.channel_is_owner_free(channel) or db.channel_is_fixed_total(channel)
                        or bool(self.v_accom_override.get().strip()))
            self.price_entry.configure(state="disabled" if disabled else "normal")
        self.v_accom_override.trace_add("write", _toggle_price_field)
        self.v_channel.trace_add("write", _toggle_price_field)
        _toggle_price_field()

        self._room_job = None
        for var in (self.v_room, self.arr_field.var, self.dep_field.var):
            var.trace_add("write", lambda *a: self._room_info_later())
        self._show_room_info()

        self._suggested_price = None
        if self.is_new:
            self.v_room.trace_add("write", lambda *a: self._suggest_seasonal_rate())
            self.arr_field.var.trace_add("write", lambda *a: self._suggest_seasonal_rate())
        self.v_phone.trace_add("write", lambda *a: self._check_repeat_guest())
        self.v_email.trace_add("write", lambda *a: self._check_repeat_guest())

        self._recalc()
        self._check_repeat_guest()
        uc.center_window(self, parent.winfo_toplevel())

    def _pick_room(self):
        def picked(room_no, arrival, departure):
            self.arr_field.set_iso(arrival)
            self.dep_field.set_iso(departure)
            self.v_room.set(room_no)
            self.grab_set()
        picker = RoomPicker(
            self, self.arr_field.get_iso(), self.dep_field.get_iso(), current=self.v_room.get().strip(),
            on_pick=picked, exclude_short=None if self.is_new else self.row["id"],
        )
        self.wait_window(picker)
        if self.winfo_exists():
            self.grab_set()

    def _room_info_later(self):
        if self._room_job:
            self.after_cancel(self._room_job)
        self._room_job = self.after(250, self._show_room_info)

    def _show_room_info(self):
        self._room_job = None
        a, d = self.arr_field.get_iso(), self.dep_field.get_iso()
        availability = calc.rooms_availability(a, d, exclude_short=None if self.is_new else self.row["id"]) \
            if a and d and a < d and self.v_room.get().strip() else None
        text, color = room_summary(self.v_room.get().strip(), availability)
        self.room_info.configure(text=text or "Bouton « Choisir... » : plan des étages", foreground=color)

    def _mark_paid(self):
        """Recopie les montants dus dans les montants reçus."""
        d = self._current_dict()
        if not d["arrival"] or not d["departure"]:
            uc.warn("Réservation", "Indiquez d'abord les dates d'arrivée et de départ.")
            return
        t = calc.short_stay_totals({**d, "cancelled": 0})
        self.v_accom_coll.set(f"{t['accommodation_amount']:.2f}")
        self.v_tax_coll.set(f"{t['tourist_tax_due']:.2f}")

    def _suggest_seasonal_rate(self):
        """Pré-remplit le prix/nuit d'après la grille tarifaire (Paramètres
        > Grille tarifaire), seulement pour une nouvelle réservation et
        seulement si le prix n'a pas déjà été modifié à la main."""
        room = db.get_room(self.v_room.get().strip())
        arrival_iso = self.arr_field.get_iso()
        if not room or not arrival_iso:
            return
        rate = db.find_seasonal_rate(room["type"], arrival_iso)
        if rate is None:
            return
        current = self.v_price.get().strip()
        if current in ("", "0") or current == (f"{self._suggested_price:.2f}" if self._suggested_price is not None else None):
            self._suggested_price = rate["nightly_price"]
            self.v_price.set(f"{rate['nightly_price']:.2f}")

    def _check_repeat_guest(self):
        exclude_id = None if self.is_new else self.row["id"]
        info = db.find_repeat_guest(self.v_phone.get(), self.v_email.get(), exclude_id=exclude_id)
        if info is None:
            self.repeat_notice.configure(text="")
            self.repeat_notice.pack_forget()
            return
        count, last_arrival = info
        self.repeat_notice.configure(
            text=f"Client fidèle : {count} séjour(s) précédent(s), dernier le {calc.fmt_date(last_arrival)}."
        )
        self.repeat_notice.pack(anchor="w", pady=(0, 8), before=self.calc_labels["nights"].master)

    def _current_dict(self):
        def f(v, default=0.0):
            try:
                return float(str(v).replace(",", "."))
            except (TypeError, ValueError):
                return default

        override_raw = self.v_accom_override.get().strip()
        return {
            "arrival": self.arr_field.get_iso(),
            "departure": self.dep_field.get_iso(),
            "channel": self.v_channel.get(),
            "guests": int(f(self.v_guests.get(), 1)),
            "guests_exempt": int(f(self.v_exempt.get(), 0)),
            "nightly_price": f(self.v_price.get()),
            "accommodation_amount_override": f(override_raw) if override_raw else None,
            "accom_collected": f(self.v_accom_coll.get()),
            "tax_collected": f(self.v_tax_coll.get()),
            "cancelled": self.row["cancelled"] if self.row else 0,
            "cancel_kept_amount": self.row["cancel_kept_amount"] if self.row else 0,
        }

    def _recalc(self):
        d = self._current_dict()
        if not d["arrival"] or not d["departure"]:
            for lbl in self.calc_labels.values():
                lbl.configure(text="—")
            return
        t = calc.short_stay_totals(d)
        self.calc_labels["nights"].configure(text=str(t["nights"]))
        accom_text = uc.euros(t["accommodation_amount"])
        if t["price_is_average"]:
            accom_text += f"  (≈ {uc.euros(t['effective_nightly_price'])}/nuit)"
        self.calc_labels["accommodation_amount"].configure(text=accom_text)
        self.calc_labels["tourist_tax_due"].configure(text=uc.euros(t["tourist_tax_due"]))
        self.calc_labels["total_due"].configure(text=uc.euros(t["total_due"]))
        self.calc_labels["total_collected"].configure(text=uc.euros(t["total_collected"]))
        if d["cancelled"]:
            color = uc.COLOR_TEXT_MUTED
        elif t["is_owner_free"]:
            color = uc.COLOR_OWNER
        elif t["status"] == "Soldé":
            color = uc.COLOR_OK
        elif t["status"] == "Partiellement encaissé":
            color = uc.COLOR_WARN
        else:
            color = uc.COLOR_DANGER
        self.calc_labels["balance_due"].configure(text=uc.euros(t["balance_due"]), foreground=color)
        self.calc_labels["status"].configure(text=t["status"], foreground=color)
        if t["is_owner_free"] or t["is_fixed_total"]:
            self.owner_notice.configure(
                text="Invité de la direction : rien à payer, ni hébergement ni taxe de séjour." if t["is_owner_free"]
                else "Montant fixe : à taper dans « OU montant total reçu », taxe comprise.")
            self.owner_notice.pack(anchor="w", pady=(0, 8), before=self.calc_labels["nights"].master)
        else:
            self.owner_notice.pack_forget()

    def _invalid_numeric_field(self):
        """Renvoie le libellé du premier champ numérique mal saisi, ou None.
        Évite qu'une faute de frappe (ex. 'cent' au lieu de '100') soit
        silencieusement enregistrée comme 0 sans que personne ne s'en rende compte."""
        checks = [
            (self.v_guests, "Nombre de personnes"),
            (self.v_exempt, "Dont exonérés (mineurs)"),
            (self.v_price, "Prix de la nuitée"),
            (self.v_accom_override, "Montant total"),
            (self.v_accom_coll, "Hébergement reçu"),
            (self.v_tax_coll, "Taxe de séjour reçue"),
        ]
        for var, label in checks:
            raw = var.get().strip()
            if raw == "":
                continue
            try:
                float(raw.replace(",", "."))
            except ValueError:
                return label
        return None

    def _save(self):
        if not self.v_client.get().strip():
            uc.warn("Réservation", "Le nom du client est obligatoire.")
            return
        if not self.v_channel.get().strip():
            uc.warn("Réservation", "Choisissez un canal de réservation.")
            return
        if not self.arr_field.is_valid() or not self.dep_field.is_valid():
            uc.warn("Réservation", "Dates d'arrivée / départ invalides (format JJ/MM/AAAA).")
            return
        if self.arr_field.get_iso() >= self.dep_field.get_iso():
            uc.warn("Réservation", "La date de départ doit être après la date d'arrivée.")
            return
        bad_field = self._invalid_numeric_field()
        if bad_field:
            uc.warn("Réservation", f"Valeur numérique invalide pour « {bad_field} ».")
            return

        if db.channel_is_fixed_total(self.v_channel.get()) and not self.v_accom_override.get().strip():
            uc.warn("Réservation", "Indiquez le montant fixe convenu dans « OU montant total reçu ».")
            return

        room_no = self.v_room.get().strip() or None
        if room_no and db.is_staff_room(room_no):
            uc.warn("Réservation", f"Le logement {room_no} est réservé au personnel : il ne peut pas être loué.")
            return
        if room_no and room_no not in self.known_rooms:
            if not uc.confirm(
                "Logement inconnu",
                f"Le logement « {room_no} » ne figure pas dans la liste des logements.\n"
                "Il s'agit peut-être d'une erreur de saisie.\n\nEnregistrer quand même ?",
            ):
                return
        if room_no and not (self.row and self.row["cancelled"]):
            exclude_id = None if self.is_new else self.row["id"]
            conflicts = db.overlapping_short_stays(
                room_no, self.arr_field.get_iso(), self.dep_field.get_iso(), exclude_id=exclude_id
            ) + db.overlapping_long_stays(room_no, self.arr_field.get_iso(), self.dep_field.get_iso())
            if conflicts:
                if not uc.confirm(
                    "Chevauchement de réservation",
                    f"Le logement {room_no} est déjà réservé sur une période qui chevauche celle-ci :\n\n"
                    f"{overlap_text(conflicts)}\n\nEnregistrer quand même ?",
                ):
                    return

        d = self._current_dict()
        if db.channel_is_fixed_total(d["channel"]):
            # Le client règle un seul montant : la part de taxe est mise de
            # côté ici, pour que la déclaration de taxe de séjour soit juste.
            received = d["accom_collected"] + d["tax_collected"]
            d["tax_collected"] = min(received, calc.short_stay_totals({**d, "cancelled": 0})["tourist_tax_due"])
            d["accom_collected"] = round(received - d["tax_collected"], 2)
        d.update({
            "reservation_no": self.v_resno.get().strip(),
            "booking_date": self.bdate_field.get_iso(),
            "room_no": room_no,
            "client": self.v_client.get().strip(),
            "phone": self.v_phone.get().strip(),
            "client_email": self.v_email.get().strip(),
            "client_address": self.v_address.get().strip(),
            "client_nationality": self.v_nationality.get().strip(),
            "client_birthdate": self.birthdate_field.get_iso() if self.birthdate_field.is_valid(required=False) else None,
            "client_id_number": self.v_id_number.get().strip(),
            "payment_mode_accom": self.v_pay_accom.get().strip(),
            "collection_date": None,
            "payment_mode_tax": self.v_pay_tax.get().strip(),
            "notes": self.v_notes.get().strip(),
        })
        old_room_no = None if self.is_new else (self.row["room_no"] or None)
        if not self.is_new and (
            self.row["nightly_price"] != d["nightly_price"]
            or (self.row["accommodation_amount_override"] or None) != d["accommodation_amount_override"]
        ):
            db.log_action(
                session.current_user(), "Réservation : prix modifié",
                f"{self.row['client']} — {self.row['nightly_price']}€/nuit → {d['nightly_price']}€/nuit"
                + (f" (montant forcé : {d['accommodation_amount_override']}€)" if d["accommodation_amount_override"] else ""),
            )
        db.save_short_stay(d, id_=None if self.is_new else self.row["id"])

        if room_no:
            calc.sync_room_occupancy(room_no)
        if old_room_no and old_room_no != room_no:
            calc.sync_room_occupancy(old_room_no)

        self.on_saved()
        self.destroy()

    def _delete(self):
        if confirm_and_delete(self.row):
            self.on_saved()
            self.destroy()
