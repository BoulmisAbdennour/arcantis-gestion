"""Arcantis Gestion - point d'entrée du programme.

Application de gestion hôtelière locale : courts séjours, longs séjours,
état des chambres, récapitulatifs. Tout est stocké dans un fichier
'arcantis.db' à côté du programme - aucune connexion réseau nécessaire.
"""
import os
import sys
import tkinter as tk
from datetime import datetime
from tkinter import ttk, filedialog

try:
    import sv_ttk
except ImportError:  # pragma: no cover - dégradation gracieuse si non installé
    sv_ttk = None

import calculations as calc
import db
import importer
import ui_common as uc
from ui_dashboard import DashboardFrame
from ui_rooms import RoomsFrame
from ui_short_stays import ShortStaysFrame
from ui_long_stays import LongStaysFrame
from ui_recaps import RecapsFrame
from ui_settings import SettingsFrame


def resource_path(relative):
    """Chemin d'un fichier de ressource (icône...), que le programme tourne
    depuis les sources ou soit figé en .exe par PyInstaller (--onefile)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.geometry("1280x820")
        self.minsize(1050, 680)
        self.configure(bg=uc.COLOR_BG)

        try:
            self.iconbitmap(resource_path(os.path.join("assets", "icon.ico")))
        except tk.TclError:
            pass

        uc.install_crash_handler(self)

        style = ttk.Style(self)
        if sv_ttk is not None:
            sv_ttk.set_theme("light")
        else:
            try:
                style.theme_use("clam")
            except tk.TclError:
                pass
        self._apply_style(style)

        if not db.lock_single_instance():
            self.withdraw()
            uc.warn(
                "Déjà ouvert",
                f"{db.APP_NAME} est déjà ouvert : cherchez sa fenêtre dans la barre des tâches.\n\n"
                "S'il n'y apparaît pas, attendez quelques secondes puis réessayez.",
            )
            self.destroy()
            sys.exit(0)

        try:
            first_time = db.init_db()
            db.maybe_auto_backup()
            db.external_backup()
            db.roll_year_if_needed()
        except Exception as exc:  # noqa: BLE001
            uc.error(
                "Impossible de démarrer",
                "Le programme n'a pas pu créer ou ouvrir sa base de données.\n\n"
                f"Dossier utilisé :\n{db.app_dir()}\n\n"
                "Vérifiez que le programme se trouve dans un dossier où vous avez le droit "
                "d'écrire (par exemple le Bureau ou Documents, pas \"Program Files\"), "
                "puis relancez-le.\n\n"
                f"Détail technique : {exc}",
            )
            self.destroy()
            sys.exit(1)

        self._build_menu()
        self._build_footer()

        import ui_login
        ui_login.maybe_show_login(self)

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=(10, 0))

        self.dashboard = DashboardFrame(self.notebook)
        self.rooms = RoomsFrame(self.notebook)
        self.short_stays = ShortStaysFrame(self.notebook, on_data_changed=self.refresh_all)
        self.long_stays = LongStaysFrame(self.notebook, on_data_changed=self.refresh_all)
        self.recaps = RecapsFrame(self.notebook)
        self.settings = SettingsFrame(self.notebook, on_data_changed=self.refresh_all)

        # Gardées en vie sur self : un PhotoImage sans référence Python est
        # effacé par le ramasse-miettes et l'onglet affiche une icône vide.
        self._tab_icons = {
            name: tk.PhotoImage(file=resource_path(os.path.join("assets", "icons", f"tab_{name}.png")))
            for name in ("accueil", "chambres", "courts", "longs", "recaps", "parametres")
        }

        self.notebook.add(self.dashboard, text=" Accueil", image=self._tab_icons["accueil"], compound="left")
        self.notebook.add(self.rooms, text=" Chambres", image=self._tab_icons["chambres"], compound="left")
        self.notebook.add(self.short_stays, text=" Courts séjours", image=self._tab_icons["courts"], compound="left")
        self.notebook.add(self.long_stays, text=" Longs séjours", image=self._tab_icons["longs"], compound="left")
        self.notebook.add(self.recaps, text=" Récapitulatifs", image=self._tab_icons["recaps"], compound="left")
        self.notebook.add(self.settings, text=" Paramètres", image=self._tab_icons["parametres"], compound="left")

        self.notebook.bind("<<NotebookTabChanged>>", lambda e: self.refresh_current_tab())

        self._clock = self._clock_stamp()
        self.after(60_000, self._watch_clock)
        self.after(600_000, self._retry_external_backup)
        self.protocol("WM_DELETE_WINDOW", self._quit)

        if first_time:
            self.after(300, self._offer_first_import)

    @staticmethod
    def _clock_stamp():
        now = datetime.now()
        return now.date(), now.hour >= calc.STAFF_WAKE_HOUR

    def _watch_clock(self):
        """Programme laissé ouvert : à minuit (arrivées et départs) et à 6 h
        (chambre du personnel), les états se mettent à jour sans rien toucher."""
        self.after(60_000, self._watch_clock)
        stamp = self._clock_stamp()
        if stamp == self._clock:
            return
        old_day, self._clock = self._clock[0], stamp
        if old_day != stamp[0]:
            db.maybe_auto_backup()
            db.external_backup()
            db.roll_year_if_needed()
            self._refresh_chrome()
        field = self.dashboard.date_field
        if field.get_iso() == old_day.isoformat():
            field.set_iso(stamp[0].isoformat())
        self.dashboard.refresh()
        self.rooms.refresh()

    def _retry_external_backup(self):
        """Clé branchée après l'ouverture : la copie du jour se fait alors."""
        self.after(600_000, self._retry_external_backup)
        if db.get_setting("last_external_backup", "")[:10] != datetime.now().strftime("%Y-%m-%d"):
            db.external_backup()
            self._refresh_chrome()

    def _quit(self):
        """À la fermeture, la copie hors du PC reçoit le travail de la journée."""
        db.external_backup()
        self.destroy()

    def _apply_style(self, style):
        """Ajustements par-dessus le thème sv-ttk : Treeview, cartes, titres."""
        uc.style_treeview(style)
        style.configure("TNotebook", background=uc.COLOR_BG, borderwidth=0)
        style.configure("TNotebook.Tab", font=uc.FONT_NORMAL, padding=(14, 8))
        style.configure("TFrame", background=uc.COLOR_BG)
        style.configure("Card.TFrame", background=uc.COLOR_CARD)
        style.configure("Footer.TFrame", background=uc.COLOR_PRIMARY)
        style.configure(
            "Footer.TLabel",
            background=uc.COLOR_PRIMARY,
            foreground="#E2E8F0",
            font=uc.FONT_SMALL,
        )

    def _build_footer(self):
        self.footer = ttk.Frame(self, style="Footer.TFrame")
        self.footer.pack(fill="x", side="bottom")
        self.footer_hotel_label = ttk.Label(self.footer, text="", style="Footer.TLabel")
        self.footer_hotel_label.pack(side="left", padx=12, pady=4)
        self.footer_backup_label = ttk.Label(self.footer, text="", style="Footer.TLabel")
        self.footer_backup_label.pack(side="left", padx=12, pady=4)
        ttk.Label(self.footer, text=uc.APP_CREDIT, style="Footer.TLabel").pack(side="right", padx=12, pady=4)
        self._refresh_chrome()

    def _refresh_chrome(self):
        """Nom de l'établissement : titre de la fenêtre + bandeau du bas,
        à jour immédiatement si l'utilisateur le modifie dans Paramètres."""
        hotel_name = db.get_setting("hotel_name", db.APP_NAME)
        self.title(f"{db.APP_NAME} - {hotel_name}")
        self.footer_hotel_label.configure(text=hotel_name)
        message, problem = db.backup_status()
        self.footer_backup_label.configure(text=message, foreground="#FCD34D" if problem else "#E2E8F0")

    def _build_menu(self):
        menubar = tk.Menu(self)
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Importer depuis Excel...", command=self._import_dialog)
        file_menu.add_command(label="Exporter un rapport...", command=self._export_dialog)
        file_menu.add_separator()
        file_menu.add_command(label="Quitter", command=self._quit)
        menubar.add_cascade(label="Fichier", menu=file_menu)

        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="À propos", command=self._about)
        menubar.add_cascade(label="Aide", menu=help_menu)
        self.config(menu=menubar)

    def _about(self):
        uc.info(
            "À propos",
            f"{db.APP_NAME} {uc.APP_VERSION}\n\n"
            "Programme local de gestion de la résidence - courts séjours, longs séjours,\n"
            "état des chambres et récapitulatifs.\n\n"
            f"Base de données : {db.db_path()}\n\n"
            f"Développé par {uc.APP_AUTHOR}\n{uc.APP_GITHUB}",
        )

    def _offer_first_import(self):
        if uc.confirm(
            "Premier démarrage",
            f"Aucune donnée n'a été trouvée dans :\n{db.app_dir()}\n\n"
            "Si vous utilisiez déjà Arcantis Gestion, répondez Non et fermez le programme : "
            "GestionArcantis.exe n'est pas dans le même dossier que votre fichier arcantis.db.\n\n"
            "Sinon : "
            "voulez-vous importer les données depuis un fichier Excel existant\n"
            "(ex. « ETAT OCCUPATION EPINAY ... .xlsx ») ?",
        ):
            self._import_dialog()

    def _import_dialog(self):
        path = filedialog.askopenfilename(title="Choisir un classeur Excel", filetypes=[("Classeur Excel", "*.xlsx")])
        if not path:
            return
        try:
            summary = importer.import_workbook(path)
        except Exception as exc:  # noqa: BLE001
            uc.error("Import", f"Échec de l'import :\n{exc}")
            return
        self.refresh_all()
        uc.info("Import terminé", "\n".join(summary) if summary else "Rien n'a été importé.")

    def _export_dialog(self):
        import ui_export
        ui_export.ExportOptionsDialog(self)

    def refresh_current_tab(self):
        current = self.nametowidget(self.notebook.select())
        if hasattr(current, "refresh"):
            current.refresh()

    def refresh_all(self):
        """Après un enregistrement. Seul l'onglet affiché est redessiné : les
        autres se mettent à jour quand on les ouvre (NotebookTabChanged)."""
        self._refresh_chrome()
        calc.sync_all_rooms_occupancy()
        self.refresh_current_tab()


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
