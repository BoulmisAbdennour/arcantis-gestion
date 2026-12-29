"""Petits composants et aides réutilisés par tous les écrans."""
import glob
import os
import subprocess
import sys
import tempfile
import time
import traceback
import tkinter as tk
from tkinter import filedialog, ttk, messagebox
from datetime import date, datetime
from functools import lru_cache

import db

FONT_NORMAL = ("Segoe UI", 10)
FONT_BOLD = ("Segoe UI", 10, "bold")
FONT_SMALL = ("Segoe UI", 9)
FONT_STRIKE = ("Segoe UI", 10, "overstrike")
FONT_TITLE = ("Segoe UI", 15, "bold")
FONT_SECTION = ("Segoe UI", 11, "bold")
FONT_KPI = ("Segoe UI", 22, "bold")
FONT_MONO = ("Consolas", 10)

# Palette "Indigo & Corail" (2026) : fond clair et doux, accent indigo
# pour les actions / indicateurs principaux, corail pour les points
# chaleureux (titres de section, mise en avant), remplace l'ancienne
# palette "Navy & Gold" jugée trop sombre/corporate.
COLOR_BG = "#F6F6FD"
COLOR_CARD = "#FFFFFF"
COLOR_BORDER = "#E6E6F4"
COLOR_BORDER_ACCENT = "#C7D2FE"
COLOR_TEXT = "#1E1B3A"
COLOR_TEXT_MUTED = "#6B7280"
COLOR_PRIMARY = "#4F46E5"
COLOR_PRIMARY_LIGHT = "#818CF8"
COLOR_PRIMARY_DARK = "#4338CA"
COLOR_ACCENT = "#4F46E5"
COLOR_CORAL = "#FB7169"
COLOR_GOLD = "#FB7169"  # conservé pour compatibilité (anciens appels) : alias du corail
COLOR_TEAL = "#0D9488"
COLOR_OK = "#16A34A"
COLOR_WARN = "#D97706"
COLOR_DANGER = "#E11D48"
COLOR_OK_BG = "#DCFCE7"
COLOR_WARN_BG = "#FEF3C7"
COLOR_DANGER_BG = "#FFE4E6"
COLOR_OWNER = "#9333EA"  # séjours propriétaire (gratuits) : violet, distinct du vert/orange/rouge d'encaissement
COLOR_OWNER_BG = "#F3E8FF"

APP_VERSION = "1.3"
APP_AUTHOR = "Ing. Boulmis Abdennour"
APP_GITHUB = "github.com/BoulmisAbdennour"
APP_CREDIT = f"{db.APP_NAME} {APP_VERSION} — Powered by {APP_AUTHOR} ({APP_GITHUB})"


def euros(v):
    try:
        v = float(v or 0)
    except (TypeError, ValueError):
        v = 0.0
    return f"{v:,.2f} €".replace(",", " ").replace(".", ",")


def pct(v):
    try:
        return f"{float(v):.1f} %".replace(".", ",")
    except (TypeError, ValueError):
        return "—"


def parse_date_str(s):
    s = (s or "").strip()
    return _parse_text(s) if s else None


@lru_cache(maxsize=10000)
def _parse_text(s):
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def iso_to_display(iso):
    if not iso:
        return ""
    d = parse_date_str(iso)
    return d.strftime("%d/%m/%Y") if d else str(iso)


def display_to_iso(disp):
    d = parse_date_str(disp)
    return d.strftime("%Y-%m-%d") if d else None


def today_display():
    return date.today().strftime("%d/%m/%Y")


def confirm(title, message):
    return messagebox.askyesno(title, message)


def info(title, message):
    messagebox.showinfo(title, message)


def warn(title, message):
    messagebox.showwarning(title, message)


def error(title, message):
    messagebox.showerror(title, message)


def print_pdf(title, generate):
    """Imprime un document sans demander où l'enregistrer. generate(chemin)
    crée le PDF, dans le dossier temporaire du PC. Retourne True si réussi."""
    for old in glob.glob(os.path.join(tempfile.gettempdir(), "arcantis_*.pdf")):
        try:  # ces fichiers contiennent des noms de clients : ne pas les accumuler
            if time.time() - os.path.getmtime(old) > 86400:
                os.remove(old)
        except OSError:
            pass
    try:
        fd, path = tempfile.mkstemp(suffix=".pdf", prefix="arcantis_")
        os.close(fd)
        generate(path)
    except Exception as exc:  # noqa: BLE001
        error(title, f"Échec de la génération :\n{exc}")
        return False
    try:
        if not sys.platform.startswith("win"):
            subprocess.run(["lp" if sys.platform == "darwin" else "xdg-open", path], check=False)
            return True
        try:
            os.startfile(path, "print")  # noqa: S606 - verbe standard Windows
        except OSError:
            # Certains lecteurs (Edge...) ne savent pas imprimer sur commande :
            # on ouvre le document, il reste à lancer l'impression.
            os.startfile(path)  # noqa: S606
            info(title, "Le document est ouvert : appuyez sur Ctrl + P pour l'imprimer.")
        return True
    except OSError as exc:
        error(title, "Aucun programme de ce PC ne sait ouvrir les PDF.\n"
                     f"Le document a été créé ici :\n{path}\n\n{exc}")
        return False


def save_pdf(title, generate, default_name):
    """Demande où enregistrer le document, puis le crée. Retourne son chemin,
    ou None si abandonné."""
    path = filedialog.asksaveasfilename(
        title=title, defaultextension=".pdf", initialfile=default_name, filetypes=[("Document PDF", "*.pdf")],
    )
    if not path:
        return None
    try:
        generate(path)
    except Exception as exc:  # noqa: BLE001
        error(title, f"Échec de la génération :\n{exc}")
        return None
    info("Document créé", f"Fichier créé :\n{path}")
    return path


class PdfActionDialog(tk.Toplevel):
    """Imprimer directement un document, ou l'enregistrer."""

    def __init__(self, parent, title, generate, default_name):
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()
        outer = ttk.Frame(self, padding=18)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text=title, font=FONT_BOLD).pack(anchor="w", pady=(0, 14))
        btns = ttk.Frame(outer)
        btns.pack(fill="x")

        def run(action):
            if action():
                self.destroy()
        accent_button(btns, "Imprimer", lambda: run(lambda: print_pdf(title, generate))).pack(side="left")
        ttk.Button(btns, text="Enregistrer le PDF...",
                   command=lambda: run(lambda: save_pdf(title, generate, default_name))).pack(side="left", padx=8)
        ttk.Button(btns, text="Fermer", command=self.destroy).pack(side="left")
        center_window(self, parent.winfo_toplevel())


def _log_crash(exc_type, exc_value, exc_tb):
    """Écrit la trace complète dans un fichier journal à côté du programme,
    pour qu'une erreur inattendue laisse une trace exploitable même si le
    programme tourne sans console (mode --windowed)."""
    text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    try:
        log_path = os.path.join(db.app_dir(), "erreur.log")
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"\n--- {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ---\n{text}\n")
    except OSError:
        log_path = None
    return log_path


def install_crash_handler(root):
    """Empêche une erreur inattendue de faire disparaître le programme sans
    explication (ce qui arriverait silencieusement en mode --windowed) :
    affiche un message clair et consigne la trace dans erreur.log."""

    def handle(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            return
        log_path = _log_crash(exc_type, exc_value, exc_tb)
        msg = "Une erreur inattendue s'est produite.\n\n"
        if log_path:
            msg += f"Les détails ont été enregistrés dans :\n{log_path}\n\n"
        msg += "Vous pouvez poursuivre votre travail. Si le problème se répète, contactez le support."
        try:
            messagebox.showerror("Erreur inattendue", msg)
        except Exception:
            pass

    sys.excepthook = handle
    root.report_callback_exception = lambda *args: handle(*args)


class DateField(ttk.Frame):
    """Un champ de date texte (JJ/MM/AAAA) avec un bouton 'Aujourd'hui'."""

    def __init__(self, parent, initial=None, width=12):
        super().__init__(parent)
        self.var = tk.StringVar(value=initial or "")
        self.entry = ttk.Entry(self, textvariable=self.var, width=width)
        self.entry.pack(side="left")
        ttk.Button(self, text="Aujourd'hui", width=11, command=self._set_today).pack(side="left", padx=(4, 0))

    def _set_today(self):
        self.var.set(today_display())

    def get_display(self):
        return self.var.get().strip()

    def get_iso(self):
        return display_to_iso(self.var.get())

    def set_iso(self, iso):
        self.var.set(iso_to_display(iso) if iso else "")

    def is_valid(self, required=True):
        v = self.get_display()
        if not v:
            return not required
        return parse_date_str(v) is not None


class LabeledRow(ttk.Frame):
    """Une ligne 'Libellé : [champ]' pratique pour les formulaires."""

    def __init__(self, parent, label, widget_factory, width_label=22):
        super().__init__(parent)
        ttk.Label(self, text=label, width=width_label, anchor="w").pack(side="left")
        self.widget = widget_factory(self)
        self.widget.pack(side="left", fill="x", expand=True)


def make_combobox(values, textvariable, width=20, state="readonly"):
    def factory(parent):
        return ttk.Combobox(parent, values=values, textvariable=textvariable, width=width, state=state)
    return factory


def make_entry(textvariable, width=24):
    def factory(parent):
        return ttk.Entry(parent, textvariable=textvariable, width=width)
    return factory


def card(parent, **kw):
    f = tk.Frame(parent, bg=COLOR_CARD, highlightbackground=COLOR_BORDER, highlightthickness=1, **kw)
    return f


def shade(hexcolor, factor):
    """Éclaircit (factor > 0) ou assombrit (factor < 0) une couleur hex,
    factor dans [-1, 1] — utilisé pour les survols/clics des boutons
    d'accent (tk.Button ne propose pas d'état "hover" tout fait)."""
    hexcolor = hexcolor.lstrip("#")
    r, g, b = (int(hexcolor[i:i + 2], 16) for i in (0, 2, 4))
    if factor >= 0:
        r, g, b = (int(c + (255 - c) * factor) for c in (r, g, b))
    else:
        r, g, b = (int(c * (1 + factor)) for c in (r, g, b))
    return f"#{max(0, min(r, 255)):02x}{max(0, min(g, 255)):02x}{max(0, min(b, 255)):02x}"


_ACCENT_KINDS = {
    "primary": COLOR_PRIMARY,
    "danger": COLOR_DANGER,
    "coral": COLOR_CORAL,
}


def accent_button(parent, text, command, icon=None, kind="primary", state="normal"):
    """Bouton d'action principale, coloré selon la nouvelle palette.

    Remplace ttk.Button(..., style="Accent.TButton", ...) : sous le thème
    sv-ttk, ce style est dessiné avec des images (sprites) à couleur fixe,
    donc impossible à recolorer avec ttk.Style — un vrai tk.Button plat est
    le seul moyen d'avoir un bouton d'accent qui suit la palette de
    l'application plutôt que celle, figée, du thème."""
    base = _ACCENT_KINDS.get(kind, COLOR_PRIMARY)
    hover = shade(base, -0.12)
    pressed = shade(base, -0.22)
    img = load_icon(icon) if icon else None
    btn = tk.Button(
        parent, text=(" " + text if img else text), image=img, compound="left" if img else None,
        command=command, font=FONT_BOLD, fg="#FFFFFF", bg=base, activeforeground="#FFFFFF",
        activebackground=hover, disabledforeground="#FFFFFF", relief="flat", bd=0,
        padx=14, pady=7, cursor="hand2" if state == "normal" else "arrow", state=state,
        highlightthickness=0,
    )
    if img is not None:
        btn.image = img  # garde une référence (voir load_icon)

    def on_enter(_e):
        if btn["state"] != "disabled":
            btn.configure(bg=hover)

    def on_leave(_e):
        if btn["state"] != "disabled":
            btn.configure(bg=base)

    def on_press(_e):
        if btn["state"] != "disabled":
            btn.configure(bg=pressed)

    def on_release(_e):
        if btn["state"] != "disabled":
            btn.configure(bg=hover)

    btn.bind("<Enter>", on_enter)
    btn.bind("<Leave>", on_leave)
    btn.bind("<ButtonPress-1>", on_press)
    btn.bind("<ButtonRelease-1>", on_release)
    if state == "disabled":
        btn.configure(bg=shade(base, 0.45))
    return btn


def resource_path(relative):
    """Chemin d'un fichier de ressource (icône...), que le programme tourne
    depuis les sources ou soit figé en .exe par PyInstaller (--onefile)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


_ICON_CACHE = {}


def load_icon(name):
    """Charge assets/icons/<name>.png en PhotoImage, mis en cache pour la
    durée du programme (un PhotoImage sans référence Python conservée est
    effacé par le ramasse-miettes)."""
    if name not in _ICON_CACHE:
        try:
            _ICON_CACHE[name] = tk.PhotoImage(file=resource_path(os.path.join("assets", "icons", f"{name}.png")))
        except tk.TclError:
            _ICON_CACHE[name] = None
    return _ICON_CACHE[name]


def kpi_card(parent, label, value, sub=None, accent=None, icon=None):
    """Carte d'indicateur moderne : fond blanc, bordure fine, barre d'accent
    colorée à gauche, badge d'icône optionnel — remplace l'ancien style
    'groove' (effet 3D daté)."""
    accent = accent or COLOR_PRIMARY
    outer = tk.Frame(parent, bg=COLOR_CARD, highlightbackground=COLOR_BORDER, highlightthickness=1)
    bar = tk.Frame(outer, bg=accent, width=4)
    bar.pack(side="left", fill="y")
    body = tk.Frame(outer, bg=COLOR_CARD)
    body.pack(side="left", fill="both", expand=True, padx=(8, 10), pady=10)
    icon_img = load_icon(icon) if icon else None
    if icon_img is not None:
        tk.Label(body, image=icon_img, bg=COLOR_CARD).pack(side="left", padx=(0, 8))
    text_col = tk.Frame(body, bg=COLOR_CARD)
    text_col.pack(side="left", fill="both", expand=True)
    tk.Label(text_col, text=label, bg=COLOR_CARD, fg=COLOR_TEXT_MUTED, font=FONT_SMALL).pack(anchor="w")
    tk.Label(text_col, text=value, bg=COLOR_CARD, fg=COLOR_TEXT, font=FONT_KPI).pack(anchor="w")
    if sub:
        tk.Label(text_col, text=sub, bg=COLOR_CARD, fg=COLOR_TEXT_MUTED, font=FONT_SMALL).pack(anchor="w")
    return outer


def section_title(parent, text):
    """Titre de section avec un fin trait d'accent doré en dessous, pour
    une hiérarchie visuelle plus nette qu'un simple label en gras."""
    f = ttk.Frame(parent)
    ttk.Label(f, text=text, font=FONT_SECTION).pack(anchor="w")
    tk.Frame(f, bg=COLOR_GOLD, height=2, width=36).pack(anchor="w", pady=(4, 0))
    return f


def enable_row_hover(tree, hover_bg="#EFF6FF"):
    """Survol interactif des lignes d'un Treeview (readonly-friendly) :
    la ligne sous la souris est légèrement teintée, sans toucher aux tags
    déjà posés (statut, couleurs...)."""
    tree.tag_configure("__hover__", background=hover_bg)
    state = {"row": None}

    def clear():
        if state["row"] is not None:
            try:
                cur = list(tree.item(state["row"], "tags"))
                if "__hover__" in cur:
                    cur.remove("__hover__")
                    tree.item(state["row"], tags=tuple(cur))
            except tk.TclError:
                pass
            state["row"] = None

    def on_motion(event):
        row = tree.identify_row(event.y)
        if row == state["row"]:
            return
        clear()
        if row:
            cur = list(tree.item(row, "tags"))
            cur.append("__hover__")
            tree.item(row, tags=tuple(cur))
            state["row"] = row

    tree.bind("<Motion>", on_motion)
    tree.bind("<Leave>", lambda e: clear())


def status_badge(parent, text, color, bg=None):
    """Petit badge coloré + texte (jamais la couleur seule) pour un statut."""
    f = tk.Frame(parent, bg=bg or COLOR_CARD)
    dot = tk.Canvas(f, width=9, height=9, bg=bg or COLOR_CARD, highlightthickness=0)
    dot.create_oval(1, 1, 9, 9, fill=color, outline="")
    dot.pack(side="left", padx=(0, 6))
    tk.Label(f, text=text, bg=bg or COLOR_CARD, fg=COLOR_TEXT, font=FONT_NORMAL).pack(side="left")
    return f


def pack_with_scrollbar(tree, **pack_options):
    """Place un Treeview avec une barre de défilement verticale."""
    holder = ttk.Frame(tree.master)
    holder.pack(fill="both", expand=True, **pack_options)
    bar = ttk.Scrollbar(holder, orient="vertical", command=tree.yview)
    bar.pack(side="right", fill="y")
    tree.configure(yscrollcommand=bar.set)
    tree.pack(in_=holder, side="left", fill="both", expand=True)
    tree.lift(holder)


def style_treeview(style):
    style.configure(
        "Treeview",
        font=FONT_NORMAL,
        rowheight=28,
        background=COLOR_CARD,
        fieldbackground=COLOR_CARD,
        foreground=COLOR_TEXT,
        borderwidth=0,
    )
    # Note : sous le thème sv-ttk, l'entête de Treeview est dessinée avec des
    # images (sprites) ; "background" y est donc sans effet, seul le texte
    # (foreground/font) peut être personnalisé sans casser le rendu du thème.
    style.configure("Treeview.Heading", font=FONT_BOLD, foreground=COLOR_PRIMARY)
    style.map(
        "Treeview",
        background=[("selected", COLOR_BORDER_ACCENT)],
        foreground=[("selected", COLOR_TEXT)],
    )


def center_window(win, parent=None):
    win.update_idletasks()
    w, h = win.winfo_width(), win.winfo_height()
    if parent is not None:
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        x = px + (pw - w) // 2
        y = py + (ph - h) // 2
    else:
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        x, y = (sw - w) // 2, (sh - h) // 2
    win.geometry(f"+{max(x,0)}+{max(y,0)}")


class BarChart(tk.Frame):
    """Petit graphique en barres dessiné directement sur un Canvas, pour
    visualiser une évolution (ex. CA par mois) sans dépendance externe
    (pas de matplotlib : un graphique simple ne le justifie pas)."""

    def __init__(self, parent, height=150):
        super().__init__(parent, bg=COLOR_CARD)
        self.canvas = tk.Canvas(self, height=height, bg=COLOR_CARD, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self._redraw())
        self._labels, self._values, self._color, self._fmt = [], [], COLOR_PRIMARY, str

    def set_data(self, labels, values, color=None, value_fmt=None):
        self._labels = list(labels)
        self._values = list(values)
        self._color = color or COLOR_PRIMARY
        self._fmt = value_fmt or (lambda v: f"{v:.0f}")
        self._redraw()

    def _redraw(self):
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 10 or h < 10 or not self._values:
            return
        n = len(self._values)
        max_v = max(self._values) or 1
        pad_top, pad_bottom, pad_x = 20, 22, 8
        avail_h = h - pad_top - pad_bottom
        bar_w = (w - 2 * pad_x) / n
        for i, (label, v) in enumerate(zip(self._labels, self._values)):
            x0 = pad_x + i * bar_w + bar_w * 0.18
            x1 = pad_x + (i + 1) * bar_w - bar_w * 0.18
            bar_h = (v / max_v) * avail_h if max_v else 0
            y1 = h - pad_bottom
            y0 = y1 - bar_h
            c.create_rectangle(x0, y0, x1, y1, fill=self._color, width=0)
            if v:
                c.create_text((x0 + x1) / 2, y0 - 8, text=self._fmt(v), font=FONT_SMALL, fill=COLOR_TEXT)
            c.create_text((x0 + x1) / 2, h - pad_bottom + 11, text=label, font=FONT_SMALL, fill=COLOR_TEXT_MUTED)
