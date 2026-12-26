"""Couche d'accès aux données : schéma SQLite et fonctions CRUD.

Une seule base de données locale (fichier .db) stocke tout : chambres,
courts séjours, longs séjours, paramètres. Pas de serveur, pas de réseau.
"""
import os
import shutil
import sqlite3
import sys
from datetime import datetime

APP_NAME = "Arcantis Gestion"
DB_FILENAME = "arcantis.db"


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
    ("Booking.com", 0.186, 1, 0),
    ("Airbnb", 0.0, 2, 0),
    ("Expedia", 0.0, 3, 0),
    ("Site direct", 0.0, 4, 0),
    ("Téléphone / e-mail", 0.0, 5, 0),
    ("Sur place", 0.0, 6, 0),
    ("Entreprise / agence", 0.0, 7, 0),
    ("Plateforme moyenne durée", 0.0, 8, 0),
    ("Propriétaire (gratuit)", 0.0, 9, 1),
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


def init_db():
    """Crée les tables si besoin et pose des valeurs par défaut la toute première fois."""
    first_time = not os.path.exists(db_path())
    conn = connect()
    with conn:
        conn.executescript(SCHEMA)
        try:
            conn.execute("ALTER TABLE rooms ADD COLUMN auto_synced INTEGER NOT NULL DEFAULT 0")
        except sqlite3.OperationalError:
            pass  # colonne déjà présente (base créée par une version antérieure)
        try:
            conn.execute("ALTER TABLE short_stays ADD COLUMN accommodation_amount_override REAL")
        except sqlite3.OperationalError:
            pass  # colonne déjà présente (base créée par une version antérieure)
        for ddl in (
            "ALTER TABLE short_stays ADD COLUMN client_email TEXT",
            "ALTER TABLE short_stays ADD COLUMN client_address TEXT",
            "ALTER TABLE channels ADD COLUMN is_owner_free INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE short_stays ADD COLUMN client_nationality TEXT",
            "ALTER TABLE short_stays ADD COLUMN client_birthdate TEXT",
            "ALTER TABLE short_stays ADD COLUMN client_id_number TEXT",
            "ALTER TABLE rooms ADD COLUMN cleaned_by TEXT",
            "ALTER TABLE rooms ADD COLUMN cleaned_at TEXT",
        ):
            try:
                conn.execute(ddl)
            except sqlite3.OperationalError:
                pass  # colonne déjà présente (base créée par une version antérieure)
        if not first_time:
            # Ajoute le canal "Propriétaire (gratuit)" aux bases déjà en service
            # (créées avant l'ajout de cette fonctionnalité), sans toucher aux
            # canaux existants ni à leurs commissions.
            conn.execute(
                "INSERT OR IGNORE INTO channels(name, commission_pct, sort_order, is_owner_free) "
                "VALUES ('Propriétaire (gratuit)', 0, 999, 1)"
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
    conn.close()
    return first_time


# ---------------------------------------------------------------- settings
def get_setting(key, default=None):
    conn = connect()
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default


def set_setting(key, value):
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )
    conn.close()


def tourist_tax_rate():
    try:
        return float(get_setting("tourist_tax_rate", "2.93"))
    except (TypeError, ValueError):
        return 2.93


# ---------------------------------------------------------------- channels
def list_channels():
    conn = connect()
    rows = conn.execute("SELECT * FROM channels ORDER BY sort_order, name").fetchall()
    conn.close()
    return rows


def channel_commission(name):
    conn = connect()
    row = conn.execute("SELECT commission_pct FROM channels WHERE name=?", (name,)).fetchone()
    conn.close()
    return row["commission_pct"] if row else 0.0


def channel_is_owner_free(name):
    """Vrai si ce canal désigne une occupation gracieuse par le
    propriétaire (prix et commission forcés à 0, pas de facture — voir
    calculations.short_stay_totals)."""
    if not name:
        return False
    conn = connect()
    row = conn.execute("SELECT is_owner_free FROM channels WHERE name=?", (name,)).fetchone()
    conn.close()
    return bool(row["is_owner_free"]) if row else False


def upsert_channel(name, commission_pct, sort_order=0, is_owner_free=False):
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO channels(name, commission_pct, sort_order, is_owner_free) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET commission_pct=excluded.commission_pct, is_owner_free=excluded.is_owner_free",
            (name, commission_pct, sort_order, 1 if is_owner_free else 0),
        )
    conn.close()


def delete_channel(name):
    conn = connect()
    with conn:
        conn.execute("DELETE FROM channels WHERE name=?", (name,))
    conn.close()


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
    # Tri "naturel" : par longueur puis alphabétique, pour que des numéros
    # purement numériques de longueurs différentes s'ordonnent bien
    # (9, 10, 100 plutôt que 10, 100, 9 avec un tri alphabétique strict).
    conn = connect()
    rows = conn.execute("SELECT * FROM rooms ORDER BY length(room_no), room_no").fetchall()
    conn.close()
    return rows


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
def list_short_stays(search=None, date_from=None, date_to=None):
    conn = connect()
    q = "SELECT * FROM short_stays WHERE 1=1"
    params = []
    if search:
        q += " AND (client LIKE ? OR room_no LIKE ? OR reservation_no LIKE ? OR phone LIKE ?)"
        like = f"%{search}%"
        params += [like, like, like, like]
    if date_from:
        q += " AND departure >= ?"
        params.append(date_from)
    if date_to:
        q += " AND arrival <= ?"
        params.append(date_to)
    q += " ORDER BY arrival DESC, id DESC"
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return rows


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


def delete_short_stay(id_):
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
    q = "SELECT * FROM short_stays WHERE room_no=? AND arrival < ? AND departure > ?"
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
        "duration_months", "end_date", "monthly_rent", "monthly_charges",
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
    q = f"SELECT id, arrival FROM short_stays WHERE ({' OR '.join(conditions)})"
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
        shutil.copy2(db_path(), dest)
        set_setting("last_auto_backup", today)
        backups = sorted(
            f for f in os.listdir(folder) if f.startswith("arcantis_") and f.endswith(".db")
        )
        for old in backups[:-keep]:
            try:
                os.remove(os.path.join(folder, old))
            except OSError:
                pass
        return dest
    except OSError:
        return None
