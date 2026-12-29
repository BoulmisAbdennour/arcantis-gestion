"""Onglet 'Paramètres' : infos générales, canaux, import / export."""
import os
import sqlite3
import tkinter as tk
from tkinter import ttk, filedialog
from datetime import datetime

import db
import importer
import ui_common as uc


class SettingsFrame(ttk.Frame):
    def __init__(self, parent, on_data_changed=None):
        super().__init__(parent)
        self.on_data_changed = on_data_changed or (lambda: None)
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)
        nb.add(GeneralFrame(nb, self.on_data_changed), text="Général")
        nb.add(ChannelsFrame(nb), text="Canaux de réservation")
        nb.add(InvoicingFrame(nb), text="Facturation")
        nb.add(RatesFrame(nb), text="Grille tarifaire")
        nb.add(StaffFrame(nb), text="Utilisateurs")
        nb.add(ActivityLogFrame(nb), text="Journal d'activité")
        nb.add(ImportExportFrame(nb, self.on_data_changed), text="Import / Export")
        nb.add(BackupFrame(nb, self.on_data_changed), text="Sauvegarde")


class GeneralFrame(ttk.Frame):
    def __init__(self, parent, on_data_changed=None):
        super().__init__(parent)
        self.on_data_changed = on_data_changed or (lambda: None)
        form = ttk.Frame(self, padding=20)
        form.pack(anchor="nw")

        self.v_name = tk.StringVar(value=db.get_setting("hotel_name", ""))
        self.v_tax = tk.StringVar(value=db.get_setting("tourist_tax_rate", "2.93"))
        self.v_year = tk.StringVar(value=db.get_setting("year", "2026"))
        self.v_units = tk.StringVar()
        self.bind("<Map>", lambda e: self.v_units.set(str(len(db.list_rooms()))))

        def row(label, var, width=30, readonly=False, note=None):
            fr = ttk.Frame(form)
            fr.pack(fill="x", pady=4)
            ttk.Label(fr, text=label, width=30, anchor="w").pack(side="left")
            e = ttk.Entry(fr, textvariable=var, width=width, state="disabled" if readonly else "normal")
            e.pack(side="left")
            if note:
                ttk.Label(fr, text=note, foreground=uc.COLOR_TEXT_MUTED).pack(side="left", padx=(10, 0))

        row("Nom de l'établissement", self.v_name, width=40)
        row(
            "Taxe de séjour (€ / personne / nuit)", self.v_tax, readonly=True,
            note="verrouillé — tarif fixé par la commune",
        )
        row("Année de suivi", self.v_year)
        row("Logements en vente", self.v_units, readonly=True, note="pour ouvrir un étage : Chambres > Étages en travaux")

        uc.accent_button(form, "Enregistrer", self._save).pack(anchor="w", pady=(12, 0))

    def _save(self):
        # La taxe de séjour est verrouillée (tarif fixé par la commune) : son champ est
        # désactivé et sa valeur n'est jamais réécrite ici, quoi qu'il arrive à l'interface.
        db.set_setting("hotel_name", self.v_name.get().strip())
        db.set_setting("year", self.v_year.get().strip() or "2026")
        self.on_data_changed()
        uc.info("Paramètres", "Enregistré.")


class ChannelsFrame(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        ttk.Label(
            self,
            text="Trois types de canal. Payant : prix du séjour + taxe de séjour. Gratuit : invité de la "
                 "direction, rien à payer, ni hébergement ni taxe, et pas de facture. Montant fixe : le client "
                 "paie seulement le montant convenu, taxe de séjour comprise.",
            foreground=uc.COLOR_TEXT_MUTED, justify="left", wraplength=760,
        ).pack(anchor="w", padx=16, pady=(14, 0))

        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", padx=16, pady=16)
        uc.accent_button(toolbar, "Ajouter / modifier...", self._edit).pack(side="left")
        ttk.Button(toolbar, text="Supprimer", command=self._delete).pack(side="left", padx=(8, 0))

        columns = ("name", "owner_free")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=12)
        self.tree.heading("name", text="Canal de réservation")
        self.tree.heading("owner_free", text="Type")
        self.tree.column("name", width=260)
        self.tree.column("owner_free", width=200, anchor="center")
        self.tree.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        self.tree.bind("<Double-1>", lambda e: self._edit())
        self.tree.tag_configure("owner_free", foreground=uc.COLOR_OWNER, font=uc.FONT_BOLD)
        self.refresh()

    def refresh(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        for c in db.list_channels():
            owner_free = bool(c["is_owner_free"])
            self.tree.insert(
                "", "end", iid=c["name"],
                values=(
                    c["name"],
                    "Gratuit" if owner_free else "Montant fixe" if c["is_fixed_total"] else "Payant",
                ),
                tags=("owner_free",) if owner_free or c["is_fixed_total"] else (),
            )

    def _edit(self):
        sel = self.tree.selection()
        current = sel[0] if sel else None
        win = tk.Toplevel(self)
        win.title("Canal de réservation")
        win.transient(self.winfo_toplevel())
        win.grab_set()
        form = ttk.Frame(win, padding=16)
        form.pack()
        name_var = tk.StringVar(value=current or "")
        type_var = tk.StringVar(value="Payant")
        if current:
            if db.channel_is_owner_free(current):
                type_var.set("Gratuit")
            elif db.channel_is_fixed_total(current):
                type_var.set("Montant fixe")
        ttk.Label(form, text="Nom du canal").grid(row=0, column=0, sticky="w")
        ttk.Entry(form, textvariable=name_var, width=28).grid(row=0, column=1, pady=4)
        ttk.Label(form, text="Type").grid(row=1, column=0, sticky="w")
        ttk.Combobox(form, values=["Payant", "Gratuit", "Montant fixe"], textvariable=type_var, width=25,
                     state="readonly").grid(row=1, column=1, pady=4)

        def save():
            name = name_var.get().strip()
            if not name:
                uc.warn("Canal", "Le nom est obligatoire.")
                return
            db.upsert_channel(name, is_owner_free=type_var.get() == "Gratuit",
                              is_fixed_total=type_var.get() == "Montant fixe")
            self.refresh()
            win.destroy()

        uc.accent_button(form, "Enregistrer", save).grid(row=3, column=0, columnspan=2, pady=(10, 0))
        uc.center_window(win, self.winfo_toplevel())

    def _delete(self):
        sel = self.tree.selection()
        if not sel:
            return
        name = sel[0]
        usage = db.channel_usage_count(name)
        if usage:
            message = (
                f"{usage} réservation(s) utilisent encore le canal « {name} ».\n"
                "Elles garderont son nom, mais il ne sera plus proposé dans la liste.\n"
                "S'il s'agit d'un canal gratuit ou à montant fixe, leurs montants seront recalculés comme payants.\n\n"
                "Supprimer quand même ?"
            )
        else:
            message = f"Supprimer le canal « {name} » ?"
        if uc.confirm("Supprimer", message):
            db.delete_channel(name)
            self.refresh()


class InvoicingFrame(ttk.Frame):
    """Informations légales de l'émetteur, reprises sur chaque facture PDF
    (voir pdf_invoice.py) : nom, adresse, SIRET/TVA, régime de TVA."""

    def __init__(self, parent):
        super().__init__(parent)
        form = ttk.Frame(self, padding=20)
        form.pack(anchor="nw", fill="x")

        uc.section_title(form, "Coordonnées de l'émetteur (en-tête de facture)").pack(anchor="w")
        ttk.Label(
            form,
            text="Reprises sur chaque facture PDF générée depuis l'onglet « Courts séjours ».",
            foreground=uc.COLOR_TEXT_MUTED,
        ).pack(anchor="w", pady=(2, 10))

        self.v_address = tk.StringVar(value=db.get_setting("hotel_address", ""))
        self.v_city = tk.StringVar(value=db.get_setting("hotel_city", ""))
        self.v_siret = tk.StringVar(value=db.get_setting("hotel_siret", ""))
        self.v_tva_number = tk.StringVar(value=db.get_setting("hotel_tva_number", ""))
        self.v_phone = tk.StringVar(value=db.get_setting("hotel_phone", ""))
        self.v_email = tk.StringVar(value=db.get_setting("hotel_email", ""))
        self.v_director = tk.StringVar(value=db.get_setting("hotel_director_name", ""))
        self.v_prefix = tk.StringVar(value=db.get_setting("invoice_prefix", "FAC"))
        self.v_vat_mode = tk.StringVar(
            value="Assujetti à la TVA" if db.get_setting("vat_mode", "franchise") == "assujetti" else "Franchise en base (TVA non applicable)"
        )
        self.v_vat_rate = tk.StringVar(value=db.get_setting("vat_rate", "10"))

        def row(label, widget_factory, width=40, note=None):
            fr = ttk.Frame(form)
            fr.pack(fill="x", pady=4)
            ttk.Label(fr, text=label, width=30, anchor="w").pack(side="left")
            widget_factory(fr).pack(side="left")
            if note:
                ttk.Label(fr, text=note, foreground=uc.COLOR_TEXT_MUTED).pack(side="left", padx=(10, 0))

        row("Adresse postale", lambda p: ttk.Entry(p, textvariable=self.v_address, width=50))
        row("Ville", lambda p: ttk.Entry(p, textvariable=self.v_city, width=30),
            note="pour le « Fait à ... » des factures et attestations")
        row("SIRET", lambda p: ttk.Entry(p, textvariable=self.v_siret, width=24))
        row("N° de TVA intracommunautaire", lambda p: ttk.Entry(p, textvariable=self.v_tva_number, width=24),
            note="laisser vide si non applicable")
        row("Téléphone", lambda p: ttk.Entry(p, textvariable=self.v_phone, width=24))
        row("Email (expéditeur des factures)", lambda p: ttk.Entry(p, textvariable=self.v_email, width=30))
        row("Nom du directeur / responsable", lambda p: ttk.Entry(p, textvariable=self.v_director, width=30),
            note="pour la signature des attestations d'hébergement")
        row("Préfixe de numérotation", lambda p: ttk.Entry(p, textvariable=self.v_prefix, width=10),
            note="ex. FAC-2026-0001")

        ttk.Separator(form).pack(fill="x", pady=14)
        uc.section_title(form, "Régime de TVA").pack(anchor="w")
        ttk.Label(
            form,
            text="Détermine la structure de la facture : montant HT + TVA + TTC si l'établissement est\n"
                 "assujetti, ou un montant unique avec la mention légale si en franchise en base (art. 293 B du CGI).",
            foreground=uc.COLOR_TEXT_MUTED, justify="left",
        ).pack(anchor="w", pady=(2, 8))
        row("Régime", lambda p: ttk.Combobox(
            p, values=["Franchise en base (TVA non applicable)", "Assujetti à la TVA"],
            textvariable=self.v_vat_mode, width=37, state="readonly",
        ))
        row("Taux de TVA hébergement (%)", lambda p: ttk.Entry(p, textvariable=self.v_vat_rate, width=10),
            note="ignoré si en franchise")

        uc.accent_button(form, "Enregistrer", self._save).pack(anchor="w", pady=(14, 0))

    def _save(self):
        try:
            float(self.v_vat_rate.get().replace(",", "."))
        except ValueError:
            uc.warn("Facturation", "Taux de TVA invalide.")
            return
        db.set_setting("hotel_address", self.v_address.get().strip())
        db.set_setting("hotel_city", self.v_city.get().strip())
        db.set_setting("hotel_siret", self.v_siret.get().strip())
        db.set_setting("hotel_tva_number", self.v_tva_number.get().strip())
        db.set_setting("hotel_phone", self.v_phone.get().strip())
        db.set_setting("hotel_email", self.v_email.get().strip())
        db.set_setting("hotel_director_name", self.v_director.get().strip())
        db.set_setting("invoice_prefix", self.v_prefix.get().strip() or "FAC")
        db.set_setting("vat_mode", "assujetti" if self.v_vat_mode.get() == "Assujetti à la TVA" else "franchise")
        db.set_setting("vat_rate", self.v_vat_rate.get().strip() or "10")
        uc.info("Facturation", "Enregistré.")


class RatesFrame(ttk.Frame):
    """Grille tarifaire saisonnière : suggère automatiquement un prix/nuit
    selon le type de logement et la date d'arrivée dans une nouvelle
    réservation (onglet Courts séjours), sans empêcher de le modifier au
    cas par cas."""

    def __init__(self, parent):
        super().__init__(parent)
        ttk.Label(
            self,
            text="Définissez des périodes avec un prix par nuit selon le type de logement (ex. haute "
                 "saison, vacances scolaires). À la création d'une réservation, le prix correspondant à la "
                 "date d'arrivée est proposé automatiquement — toujours modifiable au cas par cas.",
            foreground=uc.COLOR_TEXT_MUTED, justify="left", wraplength=760,
        ).pack(anchor="w", padx=16, pady=(14, 0))

        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", padx=16, pady=16)
        uc.accent_button(toolbar, "Ajouter / modifier...", self._edit).pack(side="left")
        ttk.Button(toolbar, text="Supprimer", command=self._delete).pack(side="left", padx=(8, 0))

        columns = ("type", "from", "to", "price", "label")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=12)
        for col, label, width in (
            ("type", "Type de logement", 140), ("from", "Du", 110), ("to", "Au", 110),
            ("price", "Prix / nuit", 110), ("label", "Libellé", 240),
        ):
            self.tree.heading(col, text=label)
            self.tree.column(col, width=width, anchor="center" if col != "label" else "w")
        self.tree.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        self.tree.bind("<Double-1>", lambda e: self._edit())
        self.refresh()

    def refresh(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        for r in db.list_seasonal_rates():
            self.tree.insert(
                "", "end", iid=str(r["id"]),
                values=(
                    r["room_type"], uc.iso_to_display(r["date_from"]), uc.iso_to_display(r["date_to"]),
                    uc.euros(r["nightly_price"]), r["label"] or "",
                ),
            )

    def _selected_id(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _edit(self):
        id_ = self._selected_id()
        current = None
        if id_ is not None:
            current = next((r for r in db.list_seasonal_rates() if r["id"] == id_), None)

        win = tk.Toplevel(self)
        win.title("Période tarifaire")
        win.transient(self.winfo_toplevel())
        win.grab_set()
        form = ttk.Frame(win, padding=16)
        form.pack()

        types = [r["code"] for r in db.list_room_types()]
        type_var = tk.StringVar(value=current["room_type"] if current else (types[0] if types else ""))
        price_var = tk.StringVar(value=f"{current['nightly_price']:.2f}".replace(".", ",") if current else "")
        label_var = tk.StringVar(value=current["label"] if current else "")

        ttk.Label(form, text="Type de logement").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Combobox(form, textvariable=type_var, values=types, state="readonly", width=26).grid(row=0, column=1, pady=4)
        ttk.Label(form, text="Du").grid(row=1, column=0, sticky="w", pady=4)
        from_field = uc.DateField(form)
        from_field.set_iso(current["date_from"] if current else None)
        from_field.grid(row=1, column=1, sticky="w", pady=4)
        ttk.Label(form, text="Au").grid(row=2, column=0, sticky="w", pady=4)
        to_field = uc.DateField(form)
        to_field.set_iso(current["date_to"] if current else None)
        to_field.grid(row=2, column=1, sticky="w", pady=4)
        ttk.Label(form, text="Prix / nuit (€)").grid(row=3, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=price_var, width=28).grid(row=3, column=1, pady=4)
        ttk.Label(form, text="Libellé (optionnel)").grid(row=4, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=label_var, width=28).grid(row=4, column=1, pady=4)

        def save():
            if not type_var.get():
                uc.warn("Période tarifaire", "Choisissez un type de logement.")
                return
            if not from_field.is_valid() or not to_field.is_valid():
                uc.warn("Période tarifaire", "Dates invalides.")
                return
            date_from, date_to = from_field.get_iso(), to_field.get_iso()
            if date_from > date_to:
                uc.warn("Période tarifaire", "La date de fin doit être après la date de début.")
                return
            try:
                price = float(price_var.get().replace(",", "."))
            except ValueError:
                uc.warn("Période tarifaire", "Prix invalide.")
                return
            db.upsert_seasonal_rate(id_, type_var.get(), date_from, date_to, price, label_var.get().strip())
            self.refresh()
            win.destroy()

        uc.accent_button(form, "Enregistrer", save).grid(row=5, column=0, columnspan=2, pady=(10, 0))
        uc.center_window(win, self.winfo_toplevel())

    def _delete(self):
        id_ = self._selected_id()
        if id_ is None:
            uc.warn("Période tarifaire", "Sélectionnez d'abord une période.")
            return
        if uc.confirm("Supprimer", "Supprimer cette période tarifaire ?"):
            db.delete_seasonal_rate(id_)
            self.refresh()


class StaffFrame(ttk.Frame):
    """Comptes simples (nom + code PIN), facultatifs : ils ne servent qu'à
    savoir qui a fait quoi (journal d'activité, ménage), pas à restreindre
    l'accès au programme."""

    def __init__(self, parent):
        super().__init__(parent)
        ttk.Label(
            self,
            text="Facultatif : tant qu'aucun utilisateur n'est créé ici, le programme démarre sans rien "
                 "demander. Dès qu'au moins un utilisateur existe, une fenêtre d'identification (nom + code "
                 "PIN) s'affiche au démarrage, pour savoir qui a fait quoi dans le journal d'activité.",
            foreground=uc.COLOR_TEXT_MUTED, justify="left", wraplength=760,
        ).pack(anchor="w", padx=16, pady=(14, 0))

        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", padx=16, pady=16)
        uc.accent_button(toolbar, "Ajouter / modifier...", self._edit).pack(side="left")
        ttk.Button(toolbar, text="Supprimer", command=self._delete).pack(side="left", padx=(8, 0))

        columns = ("name", "active")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=12)
        self.tree.heading("name", text="Nom")
        self.tree.heading("active", text="Statut")
        self.tree.column("name", width=240)
        self.tree.column("active", width=160, anchor="center")
        self.tree.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        self.tree.bind("<Double-1>", lambda e: self._edit())
        self.refresh()

    def refresh(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        for s in db.list_staff():
            self.tree.insert(
                "", "end", iid=str(s["id"]),
                values=(s["name"], "Actif" if s["active"] else "Désactivé"),
            )

    def _selected(self):
        sel = self.tree.selection()
        if not sel:
            return None
        id_ = int(sel[0])
        return next((s for s in db.list_staff() if s["id"] == id_), None)

    def _edit(self):
        current = self._selected()
        win = tk.Toplevel(self)
        win.title("Utilisateur")
        win.transient(self.winfo_toplevel())
        win.grab_set()
        form = ttk.Frame(win, padding=16)
        form.pack()

        name_var = tk.StringVar(value=current["name"] if current else "")
        pin_var = tk.StringVar(value=current["pin"] if current else "")
        active_var = tk.BooleanVar(value=bool(current["active"]) if current else True)

        ttk.Label(form, text="Nom").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=name_var, width=28).grid(row=0, column=1, pady=4)
        ttk.Label(form, text="Code PIN").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=pin_var, width=28, show="*").grid(row=1, column=1, pady=4)
        ttk.Checkbutton(form, text="Actif (peut se connecter)", variable=active_var).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))

        def save():
            name = name_var.get().strip()
            pin = pin_var.get().strip()
            if not name:
                uc.warn("Utilisateur", "Le nom est obligatoire.")
                return
            if not pin:
                uc.warn("Utilisateur", "Le code PIN est obligatoire.")
                return
            db.upsert_staff(name, pin, active_var.get(), id_=current["id"] if current else None)
            self.refresh()
            win.destroy()

        uc.accent_button(form, "Enregistrer", save).grid(row=3, column=0, columnspan=2, pady=(10, 0))
        uc.center_window(win, self.winfo_toplevel())

    def _delete(self):
        current = self._selected()
        if current is None:
            uc.warn("Utilisateur", "Sélectionnez d'abord un utilisateur.")
            return
        if uc.confirm("Supprimer", f"Supprimer l'utilisateur « {current['name']} » ?"):
            db.delete_staff(current["id"])
            self.refresh()


class ActivityLogFrame(ttk.Frame):
    """Historique en lecture seule des actions sensibles (prix modifié,
    réservation supprimée, statut de chambre changé...), avec l'auteur
    quand il s'est identifié au démarrage."""

    def __init__(self, parent):
        super().__init__(parent)
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", padx=16, pady=16)
        ttk.Button(toolbar, text="Actualiser", command=self.refresh).pack(side="left")

        columns = ("when", "user", "action", "details")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=16)
        self.tree.heading("when", text="Quand")
        self.tree.heading("user", text="Qui")
        self.tree.heading("action", text="Action")
        self.tree.heading("details", text="Détails")
        self.tree.column("when", width=140, anchor="center")
        self.tree.column("user", width=140, anchor="w")
        self.tree.column("action", width=200, anchor="w")
        self.tree.column("details", width=400, anchor="w")
        self.tree.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        self.refresh()

    def refresh(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        for entry in db.list_activity_log():
            self.tree.insert(
                "", "end",
                values=(entry["created_at"], entry["user"] or "—", entry["action"], entry["details"] or ""),
            )


class ImportExportFrame(ttk.Frame):
    def __init__(self, parent, on_data_changed):
        super().__init__(parent)
        self.on_data_changed = on_data_changed
        inner = ttk.Frame(self, padding=20)
        inner.pack(anchor="nw", fill="x")

        uc.section_title(inner, "Importer depuis un classeur Excel").pack(anchor="w")
        ttk.Label(
            inner,
            text="Relit un fichier .xlsx (onglets Logements, État chambres, Paramètres,\n"
                 "Courts séjours, Longs séjours) et ajoute ses données dans le programme.",
            foreground=uc.COLOR_TEXT_MUTED, justify="left",
        ).pack(anchor="w", pady=(2, 8))
        ttk.Button(inner, text="Choisir un fichier Excel à importer...", command=self._import).pack(anchor="w")

        ttk.Separator(inner).pack(fill="x", pady=16)

        uc.section_title(inner, "Exporter un rapport").pack(anchor="w")
        ttk.Label(
            inner,
            text="Choisissez le format (PDF et/ou Excel), le contenu (chambres, séjours, récapitulatif) et\n"
                 "la période avant de générer le fichier — prêt à imprimer ou à transmettre à la direction.",
            foreground=uc.COLOR_TEXT_MUTED, justify="left",
        ).pack(anchor="w", pady=(2, 8))
        uc.accent_button(inner, "Exporter un rapport...", self._export_dialog).pack(anchor="w")

    def _import(self):
        path = filedialog.askopenfilename(title="Choisir un classeur Excel", filetypes=[("Classeur Excel", "*.xlsx")])
        if not path:
            return
        try:
            summary = importer.import_workbook(path)
        except Exception as exc:  # noqa: BLE001 - on veut afficher l'erreur à l'utilisateur
            uc.error("Import", f"Échec de l'import :\n{exc}")
            return
        self.on_data_changed()
        uc.info("Import terminé", "\n".join(summary) if summary else "Rien n'a été importé.")

    def _export_dialog(self):
        import ui_export
        ui_export.ExportOptionsDialog(self)


class BackupFrame(ttk.Frame):
    def __init__(self, parent, on_data_changed):
        super().__init__(parent)
        self.on_data_changed = on_data_changed
        inner = ttk.Frame(self, padding=20)
        inner.pack(anchor="nw", fill="x")

        uc.section_title(inner, "Sauvegarde de la base de données").pack(anchor="w")
        ttk.Label(
            inner, text=f"Fichier actuel : {db.db_path()}",
            foreground=uc.COLOR_TEXT_MUTED,
        ).pack(anchor="w", pady=(2, 8))
        ttk.Button(inner, text="Enregistrer une copie de sauvegarde...", command=self._backup).pack(anchor="w")
        ttk.Button(inner, text="Restaurer une sauvegarde...", command=self._restore).pack(anchor="w", pady=(8, 0))

        ttk.Separator(inner).pack(fill="x", pady=16)
        uc.section_title(inner, "Sauvegarde automatique quotidienne").pack(anchor="w")
        default_folder = os.path.join(db.app_dir(), "Sauvegardes")
        ttk.Label(
            inner,
            text="À chaque premier lancement du jour, une copie de la base est créée automatiquement "
                 "dans ce dossier (les 30 copies les plus récentes sont conservées) :",
            foreground=uc.COLOR_TEXT_MUTED, justify="left", wraplength=640,
        ).pack(anchor="w", pady=(2, 8))
        self.v_backup_folder = tk.StringVar(value=db.get_setting("backup_folder", "") or default_folder)
        folder_row = ttk.Frame(inner)
        folder_row.pack(fill="x")
        ttk.Entry(folder_row, textvariable=self.v_backup_folder, width=55).pack(side="left")
        ttk.Button(folder_row, text="Parcourir...", command=self._choose_backup_folder).pack(side="left", padx=(8, 0))
        ttk.Button(folder_row, text="Enregistrer ce dossier", command=self._save_backup_folder).pack(side="left", padx=(8, 0))

        ttk.Label(
            inner,
            text="Deuxième copie hors du PC (clé USB, autre disque), faite à l'ouverture et à la fermeture du "
                 "programme. C'est elle qui protège vos données si le PC tombe en panne ou est volé :",
            foreground=uc.COLOR_TEXT_MUTED, justify="left", wraplength=640,
        ).pack(anchor="w", pady=(12, 8))
        self.v_external = tk.StringVar(value=db.get_setting("external_backup_folder", ""))
        ext_row = ttk.Frame(inner)
        ext_row.pack(fill="x")
        ttk.Entry(ext_row, textvariable=self.v_external, width=55, state="readonly").pack(side="left")
        ttk.Button(ext_row, text="Choisir...", command=self._choose_external).pack(side="left", padx=(8, 0))
        ttk.Button(ext_row, text="Désactiver", command=lambda: self._set_external("")).pack(side="left", padx=(8, 0))

    def _choose_backup_folder(self):
        path = filedialog.askdirectory(title="Dossier de sauvegarde automatique")
        if path:
            self.v_backup_folder.set(path)

    def _save_backup_folder(self):
        db.set_setting("backup_folder", self.v_backup_folder.get().strip())
        uc.info("Sauvegarde automatique", "Dossier enregistré.")

    def _choose_external(self):
        path = filedialog.askdirectory(title="Clé USB ou autre disque")
        if not path:
            return
        if db.same_disk(path) and not uc.confirm(
            "Même disque",
            "Ce dossier est sur le même disque que le programme : en cas de panne du PC, cette copie serait "
            "perdue aussi.\n\nL'utiliser quand même ?",
        ):
            return
        self._set_external(path)

    def _set_external(self, path):
        previous = db.get_setting("external_backup_folder", ""), db.get_setting("last_external_backup", "")
        db.set_setting("external_backup_folder", path)
        db.set_setting("last_external_backup", "")
        if path and not db.external_backup():
            db.set_setting("external_backup_folder", previous[0])
            db.set_setting("last_external_backup", previous[1])
            uc.error("Sauvegarde hors du PC", f"Impossible d'écrire dans ce dossier :\n{path}")
            return
        self.v_external.set(path)
        self.on_data_changed()
        uc.info("Sauvegarde hors du PC", f"Première copie faite dans :\n{path}" if path else "Désactivée.")

    def _backup(self):
        path = filedialog.asksaveasfilename(
            title="Enregistrer une copie de la base", defaultextension=".db",
            initialfile=f"arcantis_sauvegarde_{datetime.now().strftime('%Y-%m-%d_%Hh%M')}.db",
            filetypes=[("Base de données", "*.db")],
        )
        if not path:
            return
        try:
            db.manual_backup(path)
        except (OSError, ValueError, sqlite3.Error) as exc:
            uc.error("Sauvegarde", f"Échec de la sauvegarde :\n{exc}")
            return
        uc.info("Sauvegarde terminée", f"Copie enregistrée :\n{path}")

    def _restore(self):
        path = filedialog.askopenfilename(
            title="Choisir une sauvegarde", initialdir=os.path.join(db.app_dir(), "Sauvegardes"),
            filetypes=[("Base de données", "*.db")],
        )
        if not path:
            return
        when = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%d/%m/%Y à %H:%M")
        if not uc.confirm(
            "Restaurer une sauvegarde",
            f"Remplacer toutes les données actuelles par celles de ce fichier ?\n\n{path}\n(du {when})\n\n"
            "Tout ce qui a été saisi depuis cette date disparaîtra de l'écran. Une copie des données "
            "actuelles est faite juste avant, dans le dossier « Sauvegardes ».",
        ):
            return
        try:
            safety = db.restore_database(path)
        except (OSError, ValueError, sqlite3.Error) as exc:
            uc.error("Restauration", f"La restauration n'a pas pu se terminer :\n{exc}")
            return
        uc.info("Restauration terminée",
                f"Le programme va se fermer : relancez-le.\n\nVos données d'avant sont dans :\n{safety}")
        self.winfo_toplevel().destroy()
