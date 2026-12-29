"""Couche d'accès aux données : schéma SQLite et fonctions CRUD.

Une seule base de données locale (fichier .db) stocke tout : chambres,
courts séjours, longs séjours, paramètres. Pas de serveur, pas de réseau.
"""
import os
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

APP_NAME = "Arcantis Gestion"
DB_FILENAME = "arcantis.db"

# Version de la structure de la base (PRAGMA user_version). À augmenter à
# chaque ajout de colonne ou de table : une copie de sécurité est alors faite
# automatiquement avant de mettre à jour une base déjà en service.
SCHEMA_VERSION = 5

# Chambre où dort le personnel du matin (voir init_db).
STAFF_ROOM_NO = "322"

# Séjours accordés par la direction : invités qui ne paient rien, ou clients
# qui paient seulement un montant convenu (taxe de séjour comprise).
CHANNEL_FREE = "Direction (gratuit)"
CHANNEL_FIXED = "Direction (montant fixe)"

# Réglages lus pour chaque réservation affichée, gardés en mémoire pour ne pas
# rouvrir la base plusieurs fois par ligne. Vidé à chaque modification.
_cache = {}
_lock_file = None


def app_dir():
    """Dossier où vivent l'exécutable (ou le script) et la base de données."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def db_path():
    return os.path.join(app_dir(), DB_FILENAME)


def now_iso():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS room_types (
    code TEXT PRIMARY KEY,
    label TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS room_statuses (
    code TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    color TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS channels (
    name TEXT PRIMARY KEY,
    commission_pct REAL NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_owner_free INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS payment_modes (
    name TEXT PRIMARY KEY,
    typology TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS rooms (
    room_no TEXT PRIMARY KEY,
    type TEXT NOT NULL DEFAULT 'ST',
    surface_m2 REAL,
    owner TEXT,
    status TEXT NOT NULL DEFAULT 'Libre et propre',
    status_updated TEXT,
    occupant TEXT,
    comment TEXT,
    auto_synced INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS short_stays (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reservation_no TEXT,
    booking_date TEXT,
    room_no TEXT,
    client TEXT NOT NULL,
    phone TEXT,
    client_email TEXT,
    client_address TEXT,
    channel TEXT,
    arrival TEXT NOT NULL,
    departure TEXT NOT NULL,
    guests INTEGER NOT NULL DEFAULT 1,
    guests_exempt INTEGER NOT NULL DEFAULT 0,
    nightly_price REAL NOT NULL DEFAULT 0,
    accommodation_amount_override REAL,
    payment_mode_accom TEXT,
    accom_collected REAL NOT NULL DEFAULT 0,
    collection_date TEXT,
    payment_mode_tax TEXT,
    tax_collected REAL NOT NULL DEFAULT 0,
    notes TEXT,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS long_stays (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    convention_no TEXT,
    room_no TEXT,
    occupant TEXT NOT NULL,
    channel TEXT,
    arrival TEXT,
    duration_months INTEGER,
    end_date TEXT,
    monthly_rent REAL NOT NULL DEFAULT 0,
    monthly_charges REAL NOT NULL DEFAULT 0,
    payment_mode TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    notes TEXT,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS long_stay_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    long_stay_id INTEGER NOT NULL REFERENCES long_stays(id) ON DELETE CASCADE,
    month TEXT NOT NULL,
    amount_paid REAL NOT NULL DEFAULT 0,
    UNIQUE(long_stay_id, month)
);

CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    short_stay_id INTEGER NOT NULL REFERENCES short_stays(id) ON DELETE CASCADE,
    invoice_no TEXT NOT NULL UNIQUE,
    invoice_date TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS handover_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    author TEXT,
    text TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS staff (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    pin TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS activity_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    user TEXT,
    action TEXT NOT NULL,
    details TEXT
);

CREATE TABLE IF NOT EXISTS seasonal_rates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_type TEXT NOT NULL,
    date_from TEXT NOT NULL,
    date_to TEXT NOT NULL,
    nightly_price REAL NOT NULL,
    label TEXT
);
"""

# Pour que les écrans restent rapides après plusieurs années de réservations.
INDEXES = """
CREATE INDEX IF NOT EXISTS idx_short_arrival ON short_stays(cancelled, arrival);
CREATE INDEX IF NOT EXISTS idx_short_departure ON short_stays(cancelled, departure);
CREATE INDEX IF NOT EXISTS idx_short_room ON short_stays(room_no, departure);
CREATE INDEX IF NOT EXISTS idx_short_phone ON short_stays(phone);
CREATE INDEX IF NOT EXISTS idx_short_email ON short_stays(client_email);
CREATE INDEX IF NOT EXISTS idx_long_room ON long_stays(room_no);
CREATE INDEX IF NOT EXISTS idx_payments_stay ON long_stay_payments(long_stay_id);
"""

DEFAULT_SETTINGS = {
    "hotel_name": "Résidence Arcantis - Épinay-sur-Seine",
    "tourist_tax_rate": "2.93",
    "year": "2026",
    "total_units": "42",
    # ---- facturation (facture client au format français) -------------
    "hotel_address": "",
    "hotel_city": "",
    "hotel_siret": "",
    "hotel_tva_number": "",
    "hotel_phone": "",
    "hotel_email": "",
    "hotel_director_name": "",
    "vat_mode": "franchise",  # "franchise" (TVA non applicable, art. 293 B du CGI) ou "assujetti"
    "vat_rate": "10",
    "invoice_prefix": "FAC",
    "last_note_author": "",
    # ---- sauvegarde automatique ---------------------------------------
    "backup_folder": "",  # vide = sous-dossier "Sauvegardes" à côté de la base
    "last_auto_backup": "",
    "external_backup_folder": "",  # deuxième copie, sur une clé USB ou un autre disque
    "last_external_backup": "",
}

DEFAULT_ROOM_TYPES = [("ST", "Studio"), ("2P", "2 pièces")]

DEFAULT_ROOM_STATUSES = [
    ("Libre et propre", "Libre et propre", "#6b7280", 1),
    ("Libre et sale", "Libre et sale", "#d97706", 2),
    ("Occupée", "Occupée", "#16a34a", 3),
    ("Réservée", "Réservée", "#4f46e5", 4),
    ("Option", "Option", "#9333ea", 5),
    ("HS", "Hors service", "#e11d48", 6),
]

DEFAULT_CHANNELS = [
    ("Booking.com", 0.0, 1, 0),
    ("Airbnb", 0.0, 2, 0),
    ("Expedia", 0.0, 3, 0),
    ("Site direct", 0.0, 4, 0),
    ("Téléphone / e-mail", 0.0, 5, 0),
    ("Sur place", 0.0, 6, 0),
    ("Entreprise / agence", 0.0, 7, 0),
    ("Plateforme moyenne durée", 0.0, 8, 0),
    (CHANNEL_FREE, 0.0, 9, 1),
    ("Autre", 0.0, 10, 0),
]

DEFAULT_PAYMENT_MODES = [
    ("Virement Booking", "Virement", 1),
    ("Virement", "Virement", 2),
    ("Prélèvement", "Virement", 3),
    ("Carte bancaire", "CB", 4),
    ("VAD (paiement à distance)", "VAD", 5),
    ("Espèces", "Espèces", 6),
    ("Chèque", "Autre", 7),
    ("Autre", "Autre", 8),
]


def connect():
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _copy_database(dest):
    """Copie cohérente de la base (API de sauvegarde SQLite), vérifiée après
    écriture. Lève une exception si la copie n'est pas utilisable."""
    src = connect()
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
            if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError(f"La copie de sauvegarde est illisible : {dest}")
        finally:
            dst.close()
    finally:
        src.close()
    return dest


def safety_copy(prefix):
    """Copie de sécurité avant une opération sensible, dans "Sauvegardes" à
    côté de la base. Jamais effacée par la rotation automatique."""
    folder = os.path.join(app_dir(), "Sauvegardes")
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    return _copy_database(os.path.join(folder, f"{prefix}_{stamp}.db"))


def _add_column(conn, table, column, definition):
    """Ajoute une colonne si elle manque. Une vraie erreur (base verrouillée
    par un autre programme...) n'est pas masquée."""
    if column not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db():
    """Crée les tables si besoin, pose les valeurs par défaut la toute première
    fois, et met à jour une base créée par une version antérieure. La mise à
    jour ne fait qu'ajouter : aucune donnée existante n'est modifiée."""
    first_time = not os.path.exists(db_path())
    _cache.clear()
    conn = connect()
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    upgrading = version < SCHEMA_VERSION
    if upgrading and not first_time:
        conn.close()
        safety_copy("AVANT-MISE-A-JOUR")  # en cas d'échec : on ne touche à rien
        conn = connect()
    with conn:
        conn.executescript(SCHEMA)
        for table, column, definition in (
            ("rooms", "auto_synced", "INTEGER NOT NULL DEFAULT 0"),
            ("short_stays", "accommodation_amount_override", "REAL"),
            ("short_stays", "client_email", "TEXT"),
            ("short_stays", "client_address", "TEXT"),
            ("channels", "is_owner_free", "INTEGER NOT NULL DEFAULT 0"),
            ("short_stays", "client_nationality", "TEXT"),
            ("short_stays", "client_birthdate", "TEXT"),
            ("short_stays", "client_id_number", "TEXT"),
            ("rooms", "cleaned_by", "TEXT"),
            ("rooms", "cleaned_at", "TEXT"),
            # ---- version 2 : annulations, chambre du personnel
            ("rooms", "is_staff", "INTEGER NOT NULL DEFAULT 0"),
            ("short_stays", "cancelled", "INTEGER NOT NULL DEFAULT 0"),
            ("short_stays", "cancelled_at", "TEXT"),
            ("short_stays", "cancel_reason", "TEXT"),
            ("short_stays", "cancel_kept_amount", "REAL NOT NULL DEFAULT 0"),
            # ---- version 3 : canaux de la direction, notes modifiables
            ("channels", "is_fixed_total", "INTEGER NOT NULL DEFAULT 0"),
            ("handover_notes", "edited_at", "TEXT"),
            # ---- version 4 : départ réel d'un long séjour
            ("long_stays", "departure", "TEXT"),
            # ---- version 5 : étages, chambres accessibles
            ("rooms", "pmr", "INTEGER NOT NULL DEFAULT 0"),
        ):
            _add_column(conn, table, column, definition)
        conn.executescript(INDEXES)  # après l'ajout des colonnes
        if version < 2:
            # Une seule fois : si la réception la supprime ensuite, elle ne
            # revient pas. Une chambre 322 déjà créée à la main garde son état,
            # et reste une chambre normale si elle a des réservations.
            conn.execute(
                "INSERT OR IGNORE INTO rooms(room_no, type, status, status_updated) "
                "VALUES (?, 'ST', 'Libre et propre', ?)", (STAFF_ROOM_NO, now_iso()),
            )
            conn.execute(
                "UPDATE rooms SET is_staff=1 WHERE room_no=? "
                "AND NOT EXISTS (SELECT 1 FROM short_stays WHERE room_no=rooms.room_no) "
                "AND NOT EXISTS (SELECT 1 FROM long_stays WHERE room_no=rooms.room_no)", (STAFF_ROOM_NO,),
            )
        if not first_time:
            if version < 3:
                # L'ancien canal "Propriétaire (gratuit)" devient "Direction
                # (gratuit)", y compris dans les réservations déjà saisies.
                old = "Propriétaire (gratuit)"
                conn.execute("UPDATE OR IGNORE channels SET name=? WHERE name=?", (CHANNEL_FREE, old))
                conn.execute("DELETE FROM channels WHERE name=?", (old,))
                for table in ("short_stays", "long_stays"):
                    conn.execute(f"UPDATE {table} SET channel=? WHERE channel=?", (CHANNEL_FREE, old))
                conn.execute(
                    "INSERT OR IGNORE INTO channels(name, sort_order, is_owner_free) VALUES (?, 998, 1)",
                    (CHANNEL_FREE,),
                )
            for key, value in DEFAULT_SETTINGS.items():
                conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, value))
            # Les couleurs d'état ne sont pas personnalisables depuis l'interface :
            # les resynchroniser à chaque démarrage permet à une mise à jour de la
            # palette de l'application de s'appliquer aussi aux bases existantes.
            for code, _label, color, _order in DEFAULT_ROOM_STATUSES:
                conn.execute("UPDATE room_statuses SET color=? WHERE code=?", (color, code))
        if first_time:
            conn.executemany(
                "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                list(DEFAULT_SETTINGS.items()),
            )
            conn.executemany(
                "INSERT OR IGNORE INTO room_types(code, label) VALUES (?, ?)",
                DEFAULT_ROOM_TYPES,
            )
            conn.executemany(
                "INSERT OR IGNORE INTO room_statuses(code, label, color, sort_order) VALUES (?, ?, ?, ?)",
                DEFAULT_ROOM_STATUSES,
            )
            conn.executemany(
                "INSERT OR IGNORE INTO channels(name, commission_pct, sort_order, is_owner_free) VALUES (?, ?, ?, ?)",
                DEFAULT_CHANNELS,
            )
            conn.executemany(
                "INSERT OR IGNORE INTO payment_modes(name, typology, sort_order) VALUES (?, ?, ?)",
                DEFAULT_PAYMENT_MODES,
            )
        if version < 3:
            conn.execute(
                "INSERT OR IGNORE INTO channels(name, sort_order, is_fixed_total) VALUES (?, 999, 1)",
                (CHANNEL_FIXED,),
            )
        if upgrading:
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.close()
    return first_time


# ---------------------------------------------------------------- settings
def get_setting(key, default=None):
    if "settings" not in _cache:
        conn = connect()
        _cache["settings"] = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
        conn.close()
    return _cache["settings"].get(key, default)


def set_setting(key, value):
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )
    conn.close()
    _cache.clear()


def tourist_tax_rate():
    if "tax_rate" not in _cache:
        try:
            _cache["tax_rate"] = float(get_setting("tourist_tax_rate", "2.93"))
        except (TypeError, ValueError):
            _cache["tax_rate"] = 2.93
    return _cache["tax_rate"]


def roll_year_if_needed():
    """Au changement d'année, fait suivre "Année de suivi" une seule fois (la
    réception peut ensuite revenir à l'année précédente dans Paramètres)."""
    current = datetime.now().year
    if get_setting("year_rolled_to") == str(current):
        return
    try:
        if int(get_setting("year", str(current))) < current:
            set_setting("year", current)
    except (TypeError, ValueError):
        set_setting("year", current)
    set_setting("year_rolled_to", current)


# ---------------------------------------------------------------- channels
def list_channels():
    conn = connect()
    rows = conn.execute("SELECT * FROM channels ORDER BY sort_order, name").fetchall()
    conn.close()
    return rows


def channel_is_owner_free(name):
    """Vrai si ce canal désigne un invité de la direction : rien à payer, ni
    hébergement ni taxe, pas de facture (voir calculations.short_stay_totals)."""
    if not name:
        return False
    if "owner_free" not in _cache:
        _cache["owner_free"] = {c["name"] for c in list_channels() if c["is_owner_free"]}
    return name in _cache["owner_free"]


def channel_is_fixed_total(name):
    """Vrai si le client de ce canal paie seulement un montant convenu, taxe
    de séjour comprise."""
    if not name:
        return False
    if "fixed_total" not in _cache:
        _cache["fixed_total"] = {c["name"] for c in list_channels() if c["is_fixed_total"]}
    return name in _cache["fixed_total"]


# La colonne channels.commission_pct n'est plus utilisée (la réception saisit
# directement le montant reçu de la plateforme). Elle est conservée telle
# quelle pour que l'ancienne version du programme puisse encore ouvrir la base.
def upsert_channel(name, is_owner_free=False, is_fixed_total=False):
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO channels(name, is_owner_free, is_fixed_total) VALUES (?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET is_owner_free=excluded.is_owner_free, "
            "is_fixed_total=excluded.is_fixed_total",
            (name, 1 if is_owner_free else 0, 1 if is_fixed_total else 0),
        )
    conn.close()
    _cache.clear()


def add_channel_if_missing(name, sort_order=0):
    conn = connect()
    with conn:
        conn.execute("INSERT OR IGNORE INTO channels(name, sort_order) VALUES (?, ?)", (name, sort_order))
    conn.close()
    _cache.clear()


def delete_channel(name):
    conn = connect()
    with conn:
        conn.execute("DELETE FROM channels WHERE name=?", (name,))
    conn.close()
    _cache.clear()


def channel_usage_count(name):
    """Nombre de réservations (courts + longs séjours) qui référencent ce
    canal, pour avertir avant suppression."""
    conn = connect()
    n1 = conn.execute("SELECT COUNT(*) AS n FROM short_stays WHERE channel=?", (name,)).fetchone()["n"]
    n2 = conn.execute("SELECT COUNT(*) AS n FROM long_stays WHERE channel=?", (name,)).fetchone()["n"]
    conn.close()
    return n1 + n2


# ----------------------------------------------------------- payment modes
def list_payment_modes():
    conn = connect()
    rows = conn.execute("SELECT * FROM payment_modes ORDER BY sort_order, name").fetchall()
    conn.close()
    return rows


# ------------------------------------------------------------- room types
def list_room_types():
    conn = connect()
    rows = conn.execute("SELECT * FROM room_types ORDER BY code").fetchall()
    conn.close()
    return rows


def list_room_statuses():
    conn = connect()
    rows = conn.execute("SELECT * FROM room_statuses ORDER BY sort_order").fetchall()
    conn.close()
    return rows


def status_color(code):
    conn = connect()
    row = conn.execute("SELECT color FROM room_statuses WHERE code=?", (code,)).fetchone()
    conn.close()
    return row["color"] if row else "#6b7280"


# -------------------------------------------------------------------- rooms
def list_rooms():
    """Logements loués aux clients. Les chambres du personnel n'en font pas
    partie (occupation, réservations, rapports) : voir list_staff_rooms."""
    # Tri "naturel" : par longueur puis alphabétique, pour que des numéros
    # purement numériques de longueurs différentes s'ordonnent bien
    # (9, 10, 100 plutôt que 10, 100, 9 avec un tri alphabétique strict).
    conn = connect()
    rows = conn.execute("SELECT * FROM rooms WHERE is_staff=0 ORDER BY length(room_no), room_no").fetchall()
    conn.close()
    return rows


def list_staff_rooms():
    conn = connect()
    rows = conn.execute("SELECT * FROM rooms WHERE is_staff=1 ORDER BY length(room_no), room_no").fetchall()
    conn.close()
    return rows


def is_staff_room(room_no):
    room = get_room(room_no) if room_no else None
    return bool(room and room["is_staff"])


def open_rooms(rooms, status):
    """Met en vente des chambres : [(n°, type, pmr)]. Une chambre qui existe
    déjà n'est pas touchée. Retourne le nombre de chambres ajoutées."""
    conn = connect()
    with conn:
        before = conn.total_changes
        conn.executemany(
            "INSERT OR IGNORE INTO rooms(room_no, type, pmr, status, status_updated) VALUES (?, ?, ?, ?, ?)",
            [(no, type_, 1 if pmr else 0, status, now_iso()) for no, type_, pmr in rooms],
        )
        added = conn.total_changes - before
    conn.close()
    return added


def set_room_pmr(room_no, pmr):
    conn = connect()
    with conn:
        conn.execute("UPDATE rooms SET pmr=? WHERE room_no=?", (1 if pmr else 0, room_no))
    conn.close()


def set_room_staff(room_no, is_staff):
    conn = connect()
    with conn:
        conn.execute("UPDATE rooms SET is_staff=? WHERE room_no=?", (1 if is_staff else 0, room_no))
    conn.close()


def room_has_active_stays(room_no):
    """Une réservation non annulée et non terminée, ou une convention active,
    concerne-t-elle ce logement ?"""
    conn = connect()
    row = conn.execute(
        "SELECT EXISTS(SELECT 1 FROM short_stays WHERE room_no=? AND cancelled=0 AND departure>=?) "
        "OR EXISTS(SELECT 1 FROM long_stays WHERE room_no=? AND active=1)",
        (room_no, datetime.now().strftime("%Y-%m-%d"), room_no),
    ).fetchone()
    conn.close()
    return bool(row[0])


def get_room(room_no):
    conn = connect()
    row = conn.execute("SELECT * FROM rooms WHERE room_no=?", (room_no,)).fetchone()
    conn.close()
    return row


def upsert_room(room_no, type_, surface_m2, owner=None):
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO rooms(room_no, type, surface_m2, owner, status, status_updated) "
            "VALUES (?, ?, ?, ?, 'Libre et propre', ?) "
            "ON CONFLICT(room_no) DO UPDATE SET type=excluded.type, surface_m2=excluded.surface_m2, owner=excluded.owner",
            (room_no, type_, surface_m2, owner, now_iso()),
        )
    conn.close()


def update_room_status(room_no, status, occupant=None, comment=None, updated_at=None, auto_synced=False):
    """auto_synced=True marque un changement fait automatiquement d'après
    les réservations (voir calculations.sync_room_occupancy) : ça permet de
    ne jamais écraser un état que la réception a choisi à la main (ex. une
    occupation ou une réservation saisie sans dossier, un hors-service)."""
    conn = connect()
    with conn:
        conn.execute(
            "UPDATE rooms SET status=?, status_updated=?, occupant=?, comment=?, auto_synced=? WHERE room_no=?",
            (status, updated_at or now_iso(), occupant, comment, 1 if auto_synced else 0, room_no),
        )
    conn.close()


def delete_room(room_no):
    conn = connect()
    with conn:
        conn.execute("DELETE FROM rooms WHERE room_no=?", (room_no,))
    conn.close()


# -------------------------------------------------------------- short stays
_SEARCH = " AND (client LIKE ? OR room_no LIKE ? OR reservation_no LIKE ? OR phone LIKE ?)"


def list_short_stays(search=None, date_from=None, date_to=None, include_cancelled=False, room_no=None):
    """Les réservations annulées sont exclues par défaut, pour ne jamais
    compter dans l'occupation, la taxe ou le registre par oubli.
    date_from / date_to : séjours qui recoupent cette période. À préciser dès
    que possible : la base peut contenir plus de 100 000 réservations."""
    conn = connect()
    q = "SELECT * FROM short_stays WHERE 1=1"
    if not include_cancelled:
        q += " AND cancelled=0"
    params = []
    if search:
        q += _SEARCH
        like = f"%{search}%"
        params += [like, like, like, like]
    if date_from:
        q += " AND departure >= ?"
        params.append(date_from)
    if date_to:
        # "+" : chercher par date de départ, bien plus sélectif pour le présent.
        q += " AND +arrival <= ?" if date_from else " AND arrival <= ?"
        params.append(date_to)
    if room_no:
        q += " AND room_no = ?"
        params.append(room_no)
    q += " ORDER BY arrival DESC, id DESC"
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return rows


_STAY_VIEWS = {
    "day": ("cancelled=0 AND +arrival<=:day AND departure>=:day", "arrival, id"),
    "upcoming": ("cancelled=0 AND arrival>:day", "arrival, length(room_no), room_no"),
    "past": ("cancelled=0 AND departure<:day", "departure DESC, id DESC"),
    "cancelled": ("cancelled=1", "arrival DESC, id DESC"),
}


def short_stays_view(view, day, search=None, limit=None):
    """Une partie de la liste des courts séjours autour d'un jour (ISO) :
    (réservations, nombre total). limit évite de charger des années de
    réservations pour n'en afficher que quelques-unes."""
    where, order = _STAY_VIEWS[view]
    params = {"day": day}
    if search:
        where += (" AND (client LIKE :like OR room_no LIKE :like OR reservation_no LIKE :like OR phone LIKE :like)")
        params["like"] = f"%{search}%"
    conn = connect()
    total = conn.execute(f"SELECT COUNT(*) FROM short_stays WHERE {where}", params).fetchone()[0]
    q = f"SELECT * FROM short_stays WHERE {where} ORDER BY {order}"
    if limit is not None and total > limit:
        q += f" LIMIT {int(limit)}"
    rows = conn.execute(q, params).fetchall() if total else []
    conn.close()
    return rows, total


def list_unpaid_candidates(day, search=None):
    """Séjours commencés dont le montant reçu semble inférieur au montant dû.
    Premier tri rapide : le calcul exact reste calculations.short_stay_totals."""
    q = (
        "SELECT * FROM short_stays WHERE cancelled=0 AND arrival<=? "
        "AND COALESCE(channel, '') NOT IN (SELECT name FROM channels WHERE is_owner_free=1) "
        "AND COALESCE(accom_collected, 0) + COALESCE(tax_collected, 0) + 0.005 < "
        "COALESCE(accommodation_amount_override, nightly_price * (julianday(departure) - julianday(arrival))) "
        "+ MAX(guests - guests_exempt, 0) * (julianday(departure) - julianday(arrival)) * ?"
    )
    params = [day, tourist_tax_rate()]
    if search:
        q += _SEARCH
        params += [f"%{search}%"] * 4
    conn = connect()
    rows = conn.execute(q + " ORDER BY arrival DESC, id DESC", params).fetchall()
    conn.close()
    return rows


def list_stays_by_arrival(first, last):
    """Réservations (annulées comprises) dont l'arrivée est entre ces dates."""
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM short_stays WHERE cancelled IN (0, 1) AND arrival BETWEEN ? AND ?", (first, last),
    ).fetchall()
    conn.close()
    return rows


def count_short_stays(date_from=None, date_to=None):
    conn = connect()
    n = conn.execute(
        "SELECT COUNT(*) FROM short_stays WHERE cancelled=0 AND departure>=? AND arrival<=?",
        (date_from or "", date_to or "9999-12-31"),
    ).fetchone()[0]
    conn.close()
    return n


def get_short_stay(id_):
    conn = connect()
    row = conn.execute("SELECT * FROM short_stays WHERE id=?", (id_,)).fetchone()
    conn.close()
    return row


def save_short_stay(data, id_=None):
    """data: dict avec les colonnes de short_stays (sans id/created_at/updated_at)."""
    conn = connect()
    fields = [
        "reservation_no", "booking_date", "room_no", "client", "phone", "client_email", "client_address",
        "client_nationality", "client_birthdate", "client_id_number", "channel",
        "arrival", "departure", "guests", "guests_exempt", "nightly_price",
        "accommodation_amount_override",
        "payment_mode_accom", "accom_collected", "collection_date",
        "payment_mode_tax", "tax_collected", "notes",
    ]
    values = [data.get(f) for f in fields]
    with conn:
        if id_ is None:
            cols = ", ".join(fields + ["created_at", "updated_at"])
            qs = ", ".join(["?"] * (len(fields) + 2))
            cur = conn.execute(
                f"INSERT INTO short_stays({cols}) VALUES ({qs})",
                values + [now_iso(), now_iso()],
            )
            new_id = cur.lastrowid
        else:
            set_clause = ", ".join(f"{f}=?" for f in fields)
            conn.execute(
                f"UPDATE short_stays SET {set_clause}, updated_at=? WHERE id=?",
                values + [now_iso(), id_],
            )
            new_id = id_
    conn.close()
    return new_id


def find_short_stay(reservation_no, room_no, client, arrival, departure):
    """Cherche une réservation déjà existante (même n° de réservation, ou à
    défaut même logement/client/dates) pour éviter les doublons en cas de
    réimport du même classeur Excel."""
    conn = connect()
    row = None
    if reservation_no:
        row = conn.execute(
            "SELECT id FROM short_stays WHERE reservation_no=? AND reservation_no != ''",
            (reservation_no,),
        ).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT id FROM short_stays WHERE room_no IS ? AND client=? AND arrival=? AND departure=?",
            (room_no, client, arrival, departure),
        ).fetchone()
    conn.close()
    return row["id"] if row else None


def cancel_short_stay(id_, cancelled_at, reason, kept_amount):
    """Marque la réservation annulée. Les montants d'origine ne sont pas
    modifiés, pour pouvoir la rétablir à l'identique."""
    conn = connect()
    with conn:
        conn.execute(
            "UPDATE short_stays SET cancelled=1, cancelled_at=?, cancel_reason=?, cancel_kept_amount=?, "
            "updated_at=? WHERE id=?",
            (cancelled_at, reason, kept_amount, now_iso(), id_),
        )
    conn.close()


def restore_short_stay(id_):
    conn = connect()
    with conn:
        conn.execute(
            "UPDATE short_stays SET cancelled=0, cancelled_at=NULL, cancel_reason=NULL, cancel_kept_amount=0, "
            "updated_at=? WHERE id=?", (now_iso(), id_),
        )
    conn.close()


def delete_short_stay(id_):
    """Refuse si une facture a été émise : la supprimer laisserait un trou (ou
    un doublon) dans la numérotation, qui doit rester continue."""
    invoice = get_invoice_for_stay(id_)
    if invoice:
        raise ValueError(f"La facture {invoice['invoice_no']} a été émise pour cette réservation.")
    conn = connect()
    with conn:
        conn.execute("DELETE FROM short_stays WHERE id=?", (id_,))
    conn.close()


def overlapping_short_stays(room_no, arrival, departure, exclude_id=None):
    """Réservations qui chevauchent la période [arrival, departure) dans le
    même logement (pour prévenir une réservation en double)."""
    if not room_no:
        return []
    conn = connect()
    q = "SELECT * FROM short_stays WHERE cancelled=0 AND room_no=? AND arrival < ? AND departure > ?"
    params = [room_no, departure, arrival]
    if exclude_id is not None:
        q += " AND id != ?"
        params.append(exclude_id)
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return rows


# --------------------------------------------------------------- long stays
def list_long_stays(active_only=False):
    conn = connect()
    q = "SELECT * FROM long_stays"
    if active_only:
        q += " WHERE active=1"
    q += " ORDER BY room_no"
    rows = conn.execute(q).fetchall()
    conn.close()
    return rows


def get_long_stay(id_):
    conn = connect()
    row = conn.execute("SELECT * FROM long_stays WHERE id=?", (id_,)).fetchone()
    conn.close()
    return row


def save_long_stay(data, id_=None):
    fields = [
        "convention_no", "room_no", "occupant", "channel", "arrival",
        "duration_months", "end_date", "departure", "monthly_rent", "monthly_charges",
        "payment_mode", "active", "notes",
    ]
    values = [data.get(f) for f in fields]
    conn = connect()
    with conn:
        if id_ is None:
            cols = ", ".join(fields + ["created_at", "updated_at"])
            qs = ", ".join(["?"] * (len(fields) + 2))
            cur = conn.execute(
                f"INSERT INTO long_stays({cols}) VALUES ({qs})",
                values + [now_iso(), now_iso()],
            )
            new_id = cur.lastrowid
        else:
            set_clause = ", ".join(f"{f}=?" for f in fields)
            conn.execute(
                f"UPDATE long_stays SET {set_clause}, updated_at=? WHERE id=?",
                values + [now_iso(), id_],
            )
            new_id = id_
    conn.close()
    return new_id


def close_departed_long_stays(today):
    """Une convention dont la date de départ est atteinte est terminée."""
    conn = connect()
    with conn:
        conn.execute("UPDATE long_stays SET active=0 WHERE active=1 AND departure<=?", (today,))
    conn.close()


def overlapping_long_stays(room_no, arrival, departure, exclude_id=None):
    """Conventions actives qui occupent le logement sur [arrival, departure).
    Sans date de départ, une convention court toujours."""
    if not room_no:
        return []
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM long_stays WHERE active=1 AND room_no=? AND COALESCE(arrival, '') < ? "
        "AND (departure IS NULL OR departure > ?) AND id != ?",
        (room_no, departure, arrival, exclude_id or 0),
    ).fetchall()
    conn.close()
    return rows


def find_long_stay(convention_no, room_no, occupant, arrival):
    """Même principe que find_short_stay : évite les doublons en cas de
    réimport du même classeur Excel."""
    conn = connect()
    row = None
    if convention_no:
        row = conn.execute(
            "SELECT id FROM long_stays WHERE convention_no=? AND convention_no != ''",
            (convention_no,),
        ).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT id FROM long_stays WHERE room_no IS ? AND occupant=? AND arrival IS ?",
            (room_no, occupant, arrival),
        ).fetchone()
    conn.close()
    return row["id"] if row else None


def delete_long_stay(id_):
    conn = connect()
    with conn:
        conn.execute("DELETE FROM long_stays WHERE id=?", (id_,))
    conn.close()


def list_long_stay_payments(long_stay_id):
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM long_stay_payments WHERE long_stay_id=? ORDER BY month",
        (long_stay_id,),
    ).fetchall()
    conn.close()
    return {r["month"]: r["amount_paid"] for r in rows}


def set_long_stay_payment(long_stay_id, month, amount_paid):
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO long_stay_payments(long_stay_id, month, amount_paid) VALUES (?, ?, ?) "
            "ON CONFLICT(long_stay_id, month) DO UPDATE SET amount_paid=excluded.amount_paid",
            (long_stay_id, month, amount_paid),
        )
    conn.close()


def all_long_stay_payments_for_year(year):
    """Retourne {long_stay_id: {month: amount}} pour les mois de l'année donnée."""
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM long_stay_payments WHERE month LIKE ?",
        (f"{year}-%",),
    ).fetchall()
    conn.close()
    out = {}
    for r in rows:
        out.setdefault(r["long_stay_id"], {})[r["month"]] = r["amount_paid"]
    return out


# ----------------------------------------------------------------- factures
def get_invoice_for_stay(short_stay_id):
    conn = connect()
    row = conn.execute("SELECT * FROM invoices WHERE short_stay_id=?", (short_stay_id,)).fetchone()
    conn.close()
    return row


def get_or_create_invoice_number(short_stay_id, year=None):
    """Numéro de facture séquentiel (ex. FAC-2026-0001), réutilisé si une
    facture a déjà été générée pour cette réservation (même numéro à
    chaque réimpression — jamais un nouveau numéro pour le même séjour)."""
    existing = get_invoice_for_stay(short_stay_id)
    if existing:
        return existing["invoice_no"], existing["invoice_date"]

    year = year or datetime.now().year
    prefix = get_setting("invoice_prefix", "FAC")
    conn = connect()
    with conn:
        like = f"{prefix}-{year}-%"
        row = conn.execute(
            "SELECT invoice_no FROM invoices WHERE invoice_no LIKE ? ORDER BY invoice_no DESC LIMIT 1",
            (like,),
        ).fetchone()
        next_seq = int(row["invoice_no"].split("-")[-1]) + 1 if row else 1
        invoice_no = f"{prefix}-{year}-{next_seq:04d}"
        invoice_date = now_iso()
        conn.execute(
            "INSERT INTO invoices(short_stay_id, invoice_no, invoice_date, created_at) VALUES (?, ?, ?, ?)",
            (short_stay_id, invoice_no, invoice_date, invoice_date),
        )
    conn.close()
    return invoice_no, invoice_date


def list_invoices():
    conn = connect()
    rows = conn.execute("SELECT * FROM invoices ORDER BY invoice_no DESC").fetchall()
    conn.close()
    return rows


# ------------------------------------------------------------- cahier de liaison
def list_handover_notes(limit=50):
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM handover_notes ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return rows


def add_handover_note(author, text):
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO handover_notes(created_at, author, text) VALUES (?, ?, ?)",
            (now_iso(), (author or "").strip() or None, text.strip()),
        )
    conn.close()


def update_handover_note(id_, author, text):
    conn = connect()
    with conn:
        conn.execute(
            "UPDATE handover_notes SET author=?, text=?, edited_at=? WHERE id=?",
            ((author or "").strip() or None, text.strip(), now_iso(), id_),
        )
    conn.close()


def delete_handover_note(id_):
    conn = connect()
    with conn:
        conn.execute("DELETE FROM handover_notes WHERE id=?", (id_,))
    conn.close()


# ------------------------------------------------------- personnel / connexion
def list_staff(active_only=False):
    conn = connect()
    q = "SELECT * FROM staff"
    if active_only:
        q += " WHERE active=1"
    q += " ORDER BY name"
    rows = conn.execute(q).fetchall()
    conn.close()
    return rows


def upsert_staff(name, pin, active=True, id_=None):
    conn = connect()
    with conn:
        if id_ is None:
            conn.execute(
                "INSERT INTO staff(name, pin, active) VALUES (?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET pin=excluded.pin, active=excluded.active",
                (name, pin, 1 if active else 0),
            )
        else:
            conn.execute(
                "UPDATE staff SET name=?, pin=?, active=? WHERE id=?",
                (name, pin, 1 if active else 0, id_),
            )
    conn.close()


def delete_staff(id_):
    conn = connect()
    with conn:
        conn.execute("DELETE FROM staff WHERE id=?", (id_,))
    conn.close()


def verify_staff_pin(name, pin):
    conn = connect()
    row = conn.execute(
        "SELECT id FROM staff WHERE name=? AND pin=? AND active=1", (name, pin)
    ).fetchone()
    conn.close()
    return row is not None


# ------------------------------------------------------------- journal d'activité
def log_action(user, action, details=""):
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO activity_log(created_at, user, action, details) VALUES (?, ?, ?, ?)",
            (now_iso(), user or "Non identifié", action, details or ""),
        )
    conn.close()


def list_activity_log(limit=300):
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM activity_log ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return rows


# ------------------------------------------------------------- clients fidèles
def find_repeat_guest(phone, email, exclude_id=None):
    """Retourne (nb_sejours_precedents, derniere_arrivee) pour un client
    déjà venu, identifié par le même téléphone ou le même email (hors
    champs vides). None si aucun antécédent."""
    phone = (phone or "").strip()
    email = (email or "").strip()
    if not phone and not email:
        return None
    conditions = []
    params = []
    if phone:
        conditions.append("(phone=? AND phone != '')")
        params.append(phone)
    if email:
        conditions.append("(client_email=? AND client_email != '')")
        params.append(email)
    q = f"SELECT id, arrival FROM short_stays WHERE cancelled=0 AND ({' OR '.join(conditions)})"
    if exclude_id is not None:
        q += " AND id != ?"
        params.append(exclude_id)
    conn = connect()
    rows = conn.execute(q, params).fetchall()
    conn.close()
    if not rows:
        return None
    last_arrival = max(r["arrival"] for r in rows)
    return len(rows), last_arrival


# -------------------------------------------------------------- tarifs saisonniers
def list_seasonal_rates():
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM seasonal_rates ORDER BY room_type, date_from"
    ).fetchall()
    conn.close()
    return rows


def upsert_seasonal_rate(id_, room_type, date_from, date_to, nightly_price, label=""):
    conn = connect()
    with conn:
        if id_ is None:
            conn.execute(
                "INSERT INTO seasonal_rates(room_type, date_from, date_to, nightly_price, label) "
                "VALUES (?, ?, ?, ?, ?)",
                (room_type, date_from, date_to, nightly_price, label),
            )
        else:
            conn.execute(
                "UPDATE seasonal_rates SET room_type=?, date_from=?, date_to=?, nightly_price=?, label=? "
                "WHERE id=?",
                (room_type, date_from, date_to, nightly_price, label, id_),
            )
    conn.close()


def delete_seasonal_rate(id_):
    conn = connect()
    with conn:
        conn.execute("DELETE FROM seasonal_rates WHERE id=?", (id_,))
    conn.close()


def find_seasonal_rate(room_type, on_date):
    """Tarif applicable pour ce type de logement à cette date (la période la
    plus récemment créée gagne en cas de chevauchement). None si aucune
    période ne couvre cette date."""
    if not room_type or not on_date:
        return None
    conn = connect()
    row = conn.execute(
        "SELECT * FROM seasonal_rates WHERE room_type=? AND date_from<=? AND date_to>=? "
        "ORDER BY id DESC LIMIT 1",
        (room_type, on_date, on_date),
    ).fetchone()
    conn.close()
    return row


# ---------------------------------------------------------------- ménage
def mark_room_cleaned(room_no, cleaned_by, cleaned_at=None):
    conn = connect()
    with conn:
        conn.execute(
            "UPDATE rooms SET cleaned_by=?, cleaned_at=? WHERE room_no=?",
            (cleaned_by, cleaned_at or now_iso(), room_no),
        )
    conn.close()


# ------------------------------------------------------- sauvegarde automatique
def maybe_auto_backup(keep=30):
    """Copie la base vers un dossier de sauvegarde au plus une fois par
    jour (à l'ouverture du programme). Ne fait jamais échouer le
    démarrage : une sauvegarde impossible (dossier/clé USB absent) est
    simplement ignorée silencieusement. Conserve au plus `keep` copies."""
    today = datetime.now().strftime("%Y-%m-%d")
    if get_setting("last_auto_backup") == today:
        return None
    folder = get_setting("backup_folder") or os.path.join(app_dir(), "Sauvegardes")
    try:
        os.makedirs(folder, exist_ok=True)
        dest = os.path.join(folder, f"arcantis_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db")
        _copy_database(dest)
        set_setting("last_auto_backup", today)
        backups = sorted(
            f for f in os.listdir(folder) if re.match(r"arcantis_\d{8}_\d{6}\.db$", f)
        )
        for old in backups[:-keep]:
            try:
                os.remove(os.path.join(folder, old))
            except OSError:
                pass
        return dest
    except (OSError, sqlite3.Error):
        return None


def external_backup(keep=30):
    """Copie la base hors du PC (clé USB, autre disque), une par jour, mise à
    jour à chaque appel. Retourne True si la copie est faite. Le dossier n'est
    jamais créé : s'il manque, c'est que la clé n'est pas branchée."""
    folder = get_setting("external_backup_folder")
    if not folder or not os.path.isdir(folder):
        return False
    dest = os.path.join(folder, f"arcantis_{datetime.now().strftime('%Y%m%d')}.db")
    if os.path.abspath(dest) == os.path.abspath(db_path()):
        return False
    try:
        # Écrite à côté puis renommée : une clé retirée en pleine copie
        # n'abîme pas la copie précédente.
        if os.path.exists(dest + ".tmp"):
            os.remove(dest + ".tmp")  # reste d'une copie interrompue
        _copy_database(dest + ".tmp")
        os.replace(dest + ".tmp", dest)
        set_setting("last_external_backup", now_iso())
        for old in sorted(f for f in os.listdir(folder) if re.match(r"arcantis_\d{8}\.db$", f))[:-keep]:
            os.remove(os.path.join(folder, old))
        return True
    except (OSError, sqlite3.Error):
        return get_setting("last_external_backup", "")[:10] == datetime.now().strftime("%Y-%m-%d")


def same_disk(folder):
    """Ce dossier est-il sur le même disque que la base ?"""
    try:
        return os.stat(folder).st_dev == os.stat(app_dir()).st_dev
    except OSError:
        return False


def backup_status():
    """(message, est-ce un problème ?) pour le bandeau du bas."""
    today = datetime.now().strftime("%Y-%m-%d")
    if get_setting("last_auto_backup") != today:
        return "Sauvegarde du jour impossible : vérifiez le dossier dans Paramètres > Sauvegarde", True
    folder = get_setting("external_backup_folder")
    if not folder:
        return "Sauvegarde hors du PC : non réglée (Paramètres > Sauvegarde)", True
    last = get_setting("last_external_backup") or ""
    if last[:10] == today:
        return f"Sauvegarde hors du PC : aujourd'hui à {last[11:16]}", False
    when = datetime.strptime(last[:10], "%Y-%m-%d").strftime("%d/%m/%Y") if last else "aucune"
    return f"Sauvegarde hors du PC : branchez la clé ou le disque (dernière copie : {when})", True


def lock_single_instance():
    """Réserve la base à ce programme. Retourne False s'il est déjà ouvert.
    Le système libère le verrou tout seul, même après un plantage."""
    global _lock_file
    try:
        handle = open(os.path.join(app_dir(), "arcantis.lock"), "a+")
    except OSError:
        return True  # dossier non accessible : init_db l'expliquera
    try:
        handle.seek(0)
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    _lock_file = handle  # gardé ouvert tant que le programme tourne
    return True


def manual_backup(dest):
    if os.path.abspath(dest) == os.path.abspath(db_path()):
        raise ValueError("Choisissez un autre fichier que la base en cours d'utilisation.")
    return _copy_database(dest)


def restore_database(source):
    """Remplace la base actuelle par une sauvegarde, après avoir vérifié
    celle-ci et mis la base actuelle à l'abri. Retourne le chemin de cette
    copie de sécurité."""
    if os.path.abspath(source) == os.path.abspath(db_path()):
        raise ValueError("Ce fichier est déjà la base en cours d'utilisation.")
    src = sqlite3.connect(Path(source).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        if src.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Cette sauvegarde est endommagée.")
        tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"rooms", "short_stays", "long_stays", "settings"} <= tables:
            raise ValueError("Ce fichier n'est pas une sauvegarde d'Arcantis Gestion.")
        safety = safety_copy("AVANT-RESTAURATION")
        dst = connect()
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    init_db()  # la sauvegarde peut venir d'une version antérieure
    return safety
