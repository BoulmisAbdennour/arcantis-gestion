"""Tests sans interface : python -m unittest discover tests"""
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import calculations as calc  # noqa: E402
import db  # noqa: E402

# Tables telles que créées par la toute première version livrée.
FIRST_VERSION = """
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE channels (name TEXT PRIMARY KEY, commission_pct REAL NOT NULL DEFAULT 0, sort_order INTEGER NOT NULL DEFAULT 0);
CREATE TABLE rooms (room_no TEXT PRIMARY KEY, type TEXT NOT NULL DEFAULT 'ST', surface_m2 REAL, owner TEXT,
    status TEXT NOT NULL DEFAULT 'Libre et propre', status_updated TEXT, occupant TEXT, comment TEXT);
CREATE TABLE short_stays (id INTEGER PRIMARY KEY AUTOINCREMENT, reservation_no TEXT, booking_date TEXT, room_no TEXT,
    client TEXT NOT NULL, phone TEXT, channel TEXT, arrival TEXT NOT NULL, departure TEXT NOT NULL,
    guests INTEGER NOT NULL DEFAULT 1, guests_exempt INTEGER NOT NULL DEFAULT 0, nightly_price REAL NOT NULL DEFAULT 0,
    payment_mode_accom TEXT, accom_collected REAL NOT NULL DEFAULT 0, collection_date TEXT, payment_mode_tax TEXT,
    tax_collected REAL NOT NULL DEFAULT 0, notes TEXT, created_at TEXT, updated_at TEXT);
INSERT INTO channels VALUES ('Booking.com', 0.186, 1);
INSERT INTO rooms(room_no) VALUES ('101');
INSERT INTO short_stays(client, room_no, channel, arrival, departure, guests, nightly_price, accom_collected)
    VALUES ('Client Test', '101', 'Booking.com', '2026-05-01', '2026-05-03', 2, 80, 160);
"""


def day(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        original = db.app_dir
        db.app_dir = lambda: self.tmp.name
        self.addCleanup(setattr, db, "app_dir", original)
        db._cache.clear()

    def backups(self, prefix):
        folder = os.path.join(self.tmp.name, "Sauvegardes")
        return [f for f in os.listdir(folder) if f.startswith(prefix)] if os.path.isdir(folder) else []

    def stay(self, client="A", room="101", arrival=0, departure=2, **extra):
        data = dict(client=client, room_no=room, channel="Booking.com", arrival=day(arrival), departure=day(departure),
                    guests=2, guests_exempt=0, nightly_price=50, accom_collected=0, tax_collected=0)
        data.update(extra)
        return db.save_short_stay(data)


class UpgradeTest(Base):
    def setUp(self):
        super().setUp()
        conn = sqlite3.connect(db.db_path())
        conn.executescript(FIRST_VERSION)
        conn.close()

    def test_keeps_data_and_backs_up_once(self):
        db.init_db()
        row = db.list_short_stays()[0]
        self.assertEqual((row["client"], row["accom_collected"], row["cancelled"]), ("Client Test", 160, 0))
        self.assertEqual(len(self.backups("AVANT-MISE-A-JOUR")), 1)
        db.init_db()
        self.assertEqual(len(self.backups("AVANT-MISE-A-JOUR")), 1)

    def test_no_change_when_backup_fails(self):
        open(os.path.join(self.tmp.name, "Sauvegardes"), "w").close()  # empêche de créer le dossier
        with self.assertRaises(OSError):
            db.init_db()
        conn = sqlite3.connect(db.db_path())
        columns = [r[1] for r in conn.execute("PRAGMA table_info(short_stays)")]
        conn.close()
        self.assertNotIn("cancelled", columns)

    def test_owner_channel_becomes_direction(self):
        db.init_db()
        conn = sqlite3.connect(db.db_path())  # base laissée par la version 1.1
        conn.execute("UPDATE channels SET name='Propriétaire (gratuit)' WHERE name=?", (db.CHANNEL_FREE,))
        conn.execute("DELETE FROM channels WHERE name=?", (db.CHANNEL_FIXED,))
        conn.execute("UPDATE short_stays SET channel='Propriétaire (gratuit)'")
        conn.execute("DELETE FROM rooms WHERE room_no='322'")
        conn.execute("PRAGMA user_version = 2")
        conn.commit()
        conn.close()
        db.init_db()
        names = [c["name"] for c in db.list_channels()]
        self.assertNotIn("Propriétaire (gratuit)", names)
        self.assertIn(db.CHANNEL_FIXED, names)
        self.assertEqual(db.list_short_stays()[0]["channel"], db.CHANNEL_FREE)
        self.assertIsNone(db.get_room("322"))  # supprimée en 1.1 : ne revient pas

    def test_existing_322_with_bookings_stays_rentable(self):
        conn = sqlite3.connect(db.db_path())
        conn.execute("INSERT INTO rooms(room_no) VALUES ('322')")
        conn.execute("UPDATE short_stays SET room_no='322'")
        conn.commit()
        conn.close()
        db.init_db()
        self.assertFalse(db.is_staff_room("322"))

    def test_deleted_staff_room_does_not_come_back(self):
        db.init_db()
        db.delete_room("322")
        db.init_db()
        self.assertIsNone(db.get_room("322"))

    def test_restore(self):
        db.init_db()
        copy = os.path.join(self.tmp.name, "copie.db")
        db.manual_backup(copy)
        db.delete_short_stay(1)
        db.restore_database(copy)
        self.assertEqual(len(db.list_short_stays()), 1)
        self.assertEqual(len(self.backups("AVANT-RESTAURATION")), 1)
        bad = os.path.join(self.tmp.name, "photo.db")
        with open(bad, "w") as f:
            f.write("ceci n'est pas une base" * 100)
        with self.assertRaises((ValueError, sqlite3.Error)):
            db.restore_database(bad)
        self.assertEqual(len(db.list_short_stays()), 1)


class DailyUseTest(Base):
    def setUp(self):
        super().setUp()
        db.init_db()
        db.upsert_room("101", "ST", 20)

    def test_cancel_and_restore(self):
        id_ = self.stay(accom_collected=100)
        before = dict(db.get_short_stay(id_))
        db.cancel_short_stay(id_, day(0), "No-show", 30)
        self.assertEqual(db.list_short_stays(), [])
        self.assertEqual(db.overlapping_short_stays("101", day(0), day(2)), [])
        totals = calc.short_stay_totals(db.get_short_stay(id_))
        self.assertEqual((totals["status"], totals["total_collected"], totals["balance_due"], totals["tourist_tax_due"]),
                         ("Annulée", 30, 0, 0))
        recap = calc.monthly_recap(date.today().year, date.today().month)
        self.assertEqual((recap["reservations"], recap["revenue"], recap["cancellations"], recap["cancel_kept"]),
                         (0, 0, 1, 30))
        db.restore_short_stay(id_)
        after = dict(db.get_short_stay(id_))
        before.pop("updated_at"), after.pop("updated_at")
        self.assertEqual(before, after)

    def test_cancelling_frees_the_room(self):
        id_ = self.stay(arrival=3, departure=5)
        calc.sync_all_rooms_occupancy()
        self.assertEqual(db.get_room("101")["status"], "Réservée")
        db.cancel_short_stay(id_, day(0), "", 0)
        calc.sync_all_rooms_occupancy()
        self.assertEqual(db.get_room("101")["status"], "Libre et propre")

    def test_same_day_turnover_needs_cleaning(self):
        self.stay("A", arrival=-2, departure=0)
        db.update_room_status("101", "Occupée", "A", auto_synced=True)
        self.stay("B", arrival=0, departure=2)
        for _ in range(2):
            calc.sync_all_rooms_occupancy()
            self.assertEqual(db.get_room("101")["status"], "Libre et sale")
        db.update_room_status("101", "Libre et propre")
        db.mark_room_cleaned("101", "Test")
        for _ in range(2):
            calc.sync_all_rooms_occupancy()
            self.assertEqual((db.get_room("101")["status"], db.get_room("101")["occupant"]), ("Occupée", "B"))

    def test_staff_room(self):
        self.assertEqual([r["room_no"] for r in db.list_rooms()], ["101"])
        self.assertEqual([r["room_no"] for r in db.list_staff_rooms()], ["322"])
        self.assertEqual(calc.occupancy_snapshot()["total_rooms"], 1)
        db.update_room_status("322", "Occupée", "Test", updated_at="2026-03-10 22:00:00")
        calc.sync_staff_rooms(datetime(2026, 3, 11, 5, 59))
        self.assertEqual(db.get_room("322")["status"], "Occupée")
        calc.sync_staff_rooms(datetime(2026, 3, 11, 6, 0))
        self.assertEqual((db.get_room("322")["status"], db.get_room("322")["occupant"]), ("Libre et sale", "Test"))

    def test_invoiced_stay_cannot_be_deleted(self):
        id_ = self.stay()
        db.get_or_create_invoice_number(id_)
        with self.assertRaises(ValueError):
            db.delete_short_stay(id_)

    def test_direction_guest_pays_nothing(self):
        id_ = self.stay(channel=db.CHANNEL_FREE)
        t = calc.short_stay_totals(db.get_short_stay(id_))
        self.assertEqual((t["total_due"], t["tourist_tax_due"], t["taxable_nights"], t["balance_due"], t["status"]),
                         (0, 0, 0, 0, "Direction (gratuit)"))

    def test_direction_fixed_amount_includes_tax(self):
        id_ = self.stay(channel=db.CHANNEL_FIXED, accommodation_amount_override=100, accom_collected=100)
        t = calc.short_stay_totals(db.get_short_stay(id_))
        self.assertEqual((t["total_due"], t["tourist_tax_due"], t["accommodation_amount"], t["status"]),
                         (100, 11.72, 88.28, "Soldé"))

    def test_group_by_day(self):
        self.stay("arrive", "101", 0, 2)
        self.stay("part", "102", -2, 0)
        self.stay("present", "103", -1, 1)
        self.stay("loin", "104", 9, 10)
        self.stay("proche", "105", 1, 2)
        self.stay("ancien", "106", -9, -8)
        db.cancel_short_stay(self.stay("annule", "107", 0, 1), day(0), "", 0)
        groups = calc.group_stays_by_day(db.list_short_stays(include_cancelled=True), date.today())
        self.assertEqual({k: [r["client"] for r in v] for k, v in groups.items()}, {
            "arrivals": ["arrive"], "departures": ["part"], "present": ["present"],
            "upcoming": ["proche", "loin"], "past": ["ancien"], "cancelled": ["annule"]})

    def test_edit_note(self):
        db.add_handover_note("A", "texte")
        note = db.list_handover_notes()[0]
        db.update_handover_note(note["id"], "B", "corrigé")
        after = db.list_handover_notes()[0]
        self.assertEqual((after["author"], after["text"], after["created_at"]), ("B", "corrigé", note["created_at"]))
        self.assertTrue(after["edited_at"])

    def test_taxable_nights(self):
        self.stay(guests=3, guests_exempt=1)
        recap = calc.monthly_recap(date.today().year, date.today().month)
        self.assertEqual((recap["nights"], recap["taxable_nights"]), (2, 4))
        self.assertAlmostEqual(recap["tax_due"], round(4 * 2.93, 2))


if __name__ == "__main__":
    unittest.main()
