"""Onglet 'Courts séjours' : liste des réservations + formulaire d'ajout/modif."""
import calendar
import os
import subprocess
import sys
import tempfile
import urllib.parse
import webbrowser
import tkinter as tk
from datetime import date
from tkinter import filedialog, ttk

import calculations as calc
import db
import session
import ui_common as uc


class ShortStaysFrame(ttk.Frame):
    def __init__(self, parent, on_data_changed=None):
        super().__init__(parent)
        self.on_data_changed = on_data_changed
        self._build()
        self.refresh()

    def _notify_changed(self):
        """Rafraîchit cet onglet ainsi que Chambres / Accueil, puisqu'une
        réservation peut changer l'état d'un logement (voir _save)."""
        if self.on_data_changed:
            self.on_data_changed()
        else:
            self.refresh()

    def _build(self):
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", padx=10, pady=(10, 4))

        ttk.Label(toolbar, text="Rechercher :").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *a: self.refresh())
        ttk.Entry(toolbar, textvariable=self.search_var, width=22).pack(side="left", padx=(4, 16))

        uc.accent_button(toolbar, "Nouvelle réservation...", self._add, icon="btn_plus").pack(side="right")
        ttk.Button(toolbar, text="Modifier...", command=self._edit_selected).pack(side="right", padx=(0, 8))
        ttk.Button(toolbar, text="Supprimer", command=self._delete_selected).pack(side="right", padx=(0, 8))
        ttk.Button(toolbar, text="Facture...", command=self._invoice_selected).pack(side="right", padx=(0, 8))
        ttk.Button(toolbar, text="Registre de police...", command=self._police_register).pack(side="right", padx=(0, 8))

        columns = ("arrival", "departure", "nights", "room", "client", "channel", "price", "total", "collected", "balance", "status")
        headers = ["Arrivée", "Départ", "Nuits", "Logt", "Client", "Canal", "Prix/nuit", "Total dû", "Encaissé", "Reste dû", "Statut"]
        self.tree = ttk.Treeview(self, columns=columns, show="headings", selectmode="browse")
        widths = [90, 90, 50, 60, 170, 110, 80, 90, 90, 90, 150]
        for c, h, w in zip(columns, headers, widths):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor="center" if c not in ("client", "channel", "status") else "w")
        self.tree.pack(fill="both", expand=True, padx=10, pady=(0, 4))
        self.tree.bind("<Double-1>", lambda e: self._edit_selected())
        self.tree.tag_configure("solde", foreground=uc.COLOR_OK)
        self.tree.tag_configure("partiel", foreground=uc.COLOR_WARN)
        self.tree.tag_configure("du", foreground=uc.COLOR_DANGER)
        self.tree.tag_configure("owner", foreground=uc.COLOR_OWNER)
        self.tree.tag_configure("odd", background="#F8FAFC")
        uc.enable_row_hover(self.tree)

        self.summary_var = tk.StringVar()
        ttk.Label(self, textvariable=self.summary_var, font=uc.FONT_BOLD).pack(anchor="w", padx=10, pady=(0, 10))

    def refresh(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        search = self.search_var.get().strip() or None
        rows = db.list_short_stays(search=search)
        n, total_due, total_balance = 0, 0.0, 0.0
        for idx, r in enumerate(rows):
            t = calc.short_stay_totals(r)
            n += 1
            total_due += t["total_due"]
            total_balance += t["balance_due"]
            if t["is_owner_free"]:
                tag = "owner"
            elif t["status"] == "Soldé":
                tag = "solde"
            else:
                tag = "partiel" if t["status"] == "Partiellement encaissé" else "du"
            price_display = uc.euros(t["effective_nightly_price"]) + (" (moy.)" if t["price_is_average"] else "")
            self.tree.insert(
                "", "end", iid=str(r["id"]),
                values=(
                    uc.iso_to_display(r["arrival"]), uc.iso_to_display(r["departure"]), t["nights"],
                    r["room_no"] or "", r["client"], r["channel"] or "",
                    price_display, uc.euros(t["total_due"]), uc.euros(t["total_collected"]),
                    uc.euros(t["balance_due"]), t["status"],
                ),
                tags=(tag, "odd") if idx % 2 else (tag,),
            )
        self.summary_var.set(f"{n} réservation(s)  ·  Total dû : {uc.euros(total_due)}  ·  Reste à encaisser : {uc.euros(total_balance)}")

    def _selected_id(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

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
        row = db.get_short_stay(id_)
        if uc.confirm("Supprimer", f"Supprimer la réservation de {row['client']} ({uc.iso_to_display(row['arrival'])}) ?"):
            db.log_action(
                session.current_user(), "Réservation : suppression",
                f"{row['client']} — logement {row['room_no'] or '—'}, arrivée {uc.iso_to_display(row['arrival'])}",
            )
            db.delete_short_stay(id_)
            if row["room_no"]:
                calc.sync_room_occupancy(row["room_no"])
            self._notify_changed()

    def _invoice_selected(self):
        id_ = self._selected_id()
        if id_ is None:
            uc.warn("Facture", "Sélectionnez d'abord une réservation.")
            return
        InvoiceActionDialog(self, db.get_short_stay(id_))

    def _police_register(self):
        PoliceRegisterDialog(self)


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
        uc.accent_button(btns, "Générer...", self._generate).pack(side="right", padx=(0, 8))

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
    pour un séjour « Propriétaire (gratuit) ») et propose de l'enregistrer,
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
                text="Canal « Propriétaire (gratuit) » : aucune facture n'est émise, seulement\n"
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
        fd, path = tempfile.mkstemp(suffix=".pdf", prefix="arcantis_")
        os.close(fd)
        try:
            self._generate(path)
        except Exception as exc:  # noqa: BLE001
            uc.error("Impression", f"Échec de la génération :\n{exc}")
            return
        try:
            if sys.platform.startswith("win"):
                os.startfile(path, "print")  # noqa: S606 - verbe standard Windows
            elif sys.platform == "darwin":
                subprocess.run(["lp", path], check=False)
            else:
                subprocess.run(["xdg-open", path], check=False)
        except OSError as exc:
            uc.error(
                "Impression",
                f"Impossible de lancer l'impression automatiquement.\nLe fichier a bien été créé ici :\n{path}\n\n{exc}",
            )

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
            ttk.Label(fr, text=label, width=20, anchor="w", wraplength=wraplength).pack(side="left")
            widget = widget_factory(fr)
            widget.pack(side="left", fill="x", expand=True)
            fr.pack(fill="x", pady=3)
            return widget

        def date_row(parent, label, field):
            fr = ttk.Frame(parent)
            ttk.Label(fr, text=label, width=20, anchor="w").pack(side="left")
            fr.pack(fill="x", pady=3)
            field.master_row = fr
            return fr

        text_row(left, "N° réservation", lambda p: ttk.Entry(p, textvariable=self.v_resno, width=24))

        bdate_row = ttk.Frame(left)
        ttk.Label(bdate_row, text="Date de réservation", width=20, anchor="w").pack(side="left")
        self.bdate_field = uc.DateField(bdate_row, initial=self.v_bdate.get())
        self.bdate_field.pack(side="left")
        bdate_row.pack(fill="x", pady=3)

        text_row(left, "Logement", lambda p: ttk.Combobox(p, values=rooms, textvariable=self.v_room, width=21))
        text_row(left, "Client", lambda p: ttk.Entry(p, textvariable=self.v_client, width=24))
        text_row(left, "Téléphone", lambda p: ttk.Entry(p, textvariable=self.v_phone, width=24))
        text_row(left, "Email (pour la facture)", lambda p: ttk.Entry(p, textvariable=self.v_email, width=24))
        text_row(
            left, "Adresse (pour la facture)", lambda p: ttk.Entry(p, textvariable=self.v_address, width=24),
            wraplength=140,
        )
        text_row(
            left, "Nationalité (registre de police)", lambda p: ttk.Entry(p, textvariable=self.v_nationality, width=24),
            wraplength=140,
        )
        bdate_c_row = ttk.Frame(left)
        ttk.Label(bdate_c_row, text="Date de naissance", width=20, anchor="w", wraplength=140).pack(side="left")
        self.birthdate_field = uc.DateField(bdate_c_row, initial=uc.iso_to_display(g.get("client_birthdate")) if g.get("client_birthdate") else "")
        self.birthdate_field.pack(side="left")
        bdate_c_row.pack(fill="x", pady=3)
        text_row(
            left, "N° pièce d'identité (registre de police)",
            lambda p: ttk.Entry(p, textvariable=self.v_id_number, width=24), wraplength=140,
        )
        text_row(left, "Canal de réservation", lambda p: ttk.Combobox(p, values=channels, textvariable=self.v_channel, width=21, state="readonly"))

        arr_row = ttk.Frame(left)
        ttk.Label(arr_row, text="Date d'arrivée", width=20, anchor="w").pack(side="left")
        self.arr_field = uc.DateField(arr_row, initial=uc.iso_to_display(g.get("arrival")) if g.get("arrival") else uc.today_display())
        self.arr_field.pack(side="left")
        arr_row.pack(fill="x", pady=3)

        dep_row = ttk.Frame(left)
        ttk.Label(dep_row, text="Date de départ", width=20, anchor="w").pack(side="left")
        self.dep_field = uc.DateField(dep_row, initial=uc.iso_to_display(g.get("departure")) if g.get("departure") else "")
        self.dep_field.pack(side="left")
        dep_row.pack(fill="x", pady=3)

        text_row(left, "Nombre de personnes", lambda p: ttk.Entry(p, textvariable=self.v_guests, width=24))
        text_row(left, "Dont exonérés (mineurs)", lambda p: ttk.Entry(p, textvariable=self.v_exempt, width=24))
        self.price_entry = text_row(left, "Prix de la nuitée (€)", lambda p: ttk.Entry(p, textvariable=self.v_price, width=24))
        text_row(
            left, "Montant hébergement total (si prix différent par nuit)",
            lambda p: ttk.Entry(p, textvariable=self.v_accom_override, width=24),
            wraplength=140,
        )
        text_row(left, "Observations", lambda p: ttk.Entry(p, textvariable=self.v_notes, width=24))

        ttk.Separator(left, orient="horizontal").pack(fill="x", pady=8)
        text_row(left, "Mode paiement hébergement", lambda p: ttk.Combobox(p, values=pay_modes, textvariable=self.v_pay_accom, width=21))
        text_row(left, "Hébergement encaissé (€)", lambda p: ttk.Entry(p, textvariable=self.v_accom_coll, width=24))
        text_row(left, "Mode paiement taxe", lambda p: ttk.Combobox(p, values=pay_modes, textvariable=self.v_pay_tax, width=21))
        text_row(left, "Taxe de séjour encaissée (€)", lambda p: ttk.Entry(p, textvariable=self.v_tax_coll, width=24))

        # ---- panneau de calcul (lecture seule) -----------------------
        right.configure(width=260)
        ttk.Label(right, text="Calcul automatique", font=uc.FONT_BOLD).pack(anchor="w", pady=(0, 8))
        self.owner_notice = ttk.Label(
            right, text="Canal « Propriétaire (gratuit) » : hébergement forcé à 0 €, sans commission.",
            foreground=uc.COLOR_OWNER, font=uc.FONT_SMALL, wraplength=230, justify="left",
        )
        self.repeat_notice = ttk.Label(
            right, text="", foreground=uc.COLOR_PRIMARY, font=uc.FONT_SMALL, wraplength=230, justify="left",
        )
        self.calc_labels = {}
        for key, label in [
            ("nights", "Nuits"), ("accommodation_amount", "Montant hébergement"),
            ("tourist_tax_due", "Taxe de séjour due"), ("total_due", "Total dû"),
            ("commission_amount", "Commission canal"), ("net_expected_accom", "Net attendu hébergement"),
            ("total_collected", "Total encaissé"), ("balance_due", "Reste à encaisser"),
            ("status", "Statut"),
        ]:
            fr = ttk.Frame(right)
            fr.pack(fill="x", pady=2)
            ttk.Label(fr, text=label + " :", width=22, anchor="w").pack(side="left")
            val = ttk.Label(fr, text="—", font=uc.FONT_BOLD)
            val.pack(side="left")
            self.calc_labels[key] = val

        self.bottom = ttk.Frame(self, padding=(16, 0, 16, 16))
        self.bottom.pack(fill="x")
        if not self.is_new:
            ttk.Button(self.bottom, text="Supprimer", command=self._delete).pack(side="left")
        ttk.Button(self.bottom, text="Annuler", command=self.destroy).pack(side="right")
        uc.accent_button(self.bottom, "Enregistrer", self._save).pack(side="right", padx=(0, 8))

        for var in (self.v_guests, self.v_exempt, self.v_price, self.v_accom_override, self.v_channel, self.v_accom_coll, self.v_tax_coll):
            var.trace_add("write", lambda *a: self._recalc())
        self.arr_field.var.trace_add("write", lambda *a: self._recalc())
        self.dep_field.var.trace_add("write", lambda *a: self._recalc())

        def _toggle_price_field(*a):
            # Le prix/nuit saisi est ignoré tant qu'un montant hébergement
            # total est renseigné : désactiver le champ évite toute
            # confusion sur celui des deux qui compte réellement. Même chose
            # si le canal choisi est « Propriétaire (gratuit) » : le prix est
            # alors toujours ramené à 0, quoi qu'il soit saisi ici.
            owner_free = db.channel_is_owner_free(self.v_channel.get())
            disabled = owner_free or bool(self.v_accom_override.get().strip())
            self.price_entry.configure(state="disabled" if disabled else "normal")
        self.v_accom_override.trace_add("write", _toggle_price_field)
        self.v_channel.trace_add("write", _toggle_price_field)
        _toggle_price_field()

        self._suggested_price = None
        if self.is_new:
            self.v_room.trace_add("write", lambda *a: self._suggest_seasonal_rate())
            self.arr_field.var.trace_add("write", lambda *a: self._suggest_seasonal_rate())
        self.v_phone.trace_add("write", lambda *a: self._check_repeat_guest())
        self.v_email.trace_add("write", lambda *a: self._check_repeat_guest())

        self._recalc()
        self._check_repeat_guest()
        uc.center_window(self, parent.winfo_toplevel())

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
        self.calc_labels["commission_amount"].configure(text=uc.euros(t["commission_amount"]) + f"  ({uc.pct(t['commission_pct']*100)})")
        self.calc_labels["net_expected_accom"].configure(text=uc.euros(t["net_expected_accom"]))
        self.calc_labels["total_collected"].configure(text=uc.euros(t["total_collected"]))
        if t["is_owner_free"]:
            color = uc.COLOR_OWNER
        elif t["status"] == "Soldé":
            color = uc.COLOR_OK
        elif t["status"] == "Partiellement encaissé":
            color = uc.COLOR_WARN
        else:
            color = uc.COLOR_DANGER
        self.calc_labels["balance_due"].configure(text=uc.euros(t["balance_due"]), foreground=color)
        self.calc_labels["status"].configure(text=t["status"], foreground=color)
        if t["is_owner_free"]:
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
            (self.v_accom_override, "Montant hébergement total"),
            (self.v_accom_coll, "Hébergement encaissé"),
            (self.v_tax_coll, "Taxe de séjour encaissée"),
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
            uc.warn("Réservation", "Choisissez un canal de réservation (utilisé pour calculer la commission).")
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

        room_no = self.v_room.get().strip() or None
        if room_no and room_no not in self.known_rooms:
            if not uc.confirm(
                "Logement inconnu",
                f"Le logement « {room_no} » ne figure pas dans la liste des 42 logements.\n"
                "Il s'agit peut-être d'une erreur de saisie.\n\nEnregistrer quand même ?",
            ):
                return
        if room_no:
            exclude_id = None if self.is_new else self.row["id"]
            conflicts = db.overlapping_short_stays(
                room_no, self.arr_field.get_iso(), self.dep_field.get_iso(), exclude_id=exclude_id
            )
            if conflicts:
                names = "\n".join(
                    f"- {c['client']} ({uc.iso_to_display(c['arrival'])} → {uc.iso_to_display(c['departure'])})"
                    for c in conflicts
                )
                if not uc.confirm(
                    "Chevauchement de réservation",
                    f"Le logement {room_no} est déjà réservé sur une période qui chevauche celle-ci :\n\n"
                    f"{names}\n\nEnregistrer quand même ?",
                ):
                    return

        d = self._current_dict()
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
        if uc.confirm("Supprimer", f"Supprimer la réservation de {self.row['client']} ?"):
            db.log_action(
                session.current_user(), "Réservation : suppression",
                f"{self.row['client']} — logement {self.row['room_no'] or '—'}",
            )
            db.delete_short_stay(self.row["id"])
            self.on_saved()
            self.destroy()
