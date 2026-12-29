"""Tests sans interface : python -m unittest discover tests"""
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import calculations as calc  # noqa: E402
import db  # noqa: E402
import floors  # noqa: E402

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


class RoomStateTest(Base):
    """États des logements jour après jour, avec une horloge simulée."""

    def setUp(self):
        super().setUp()
        db.init_db()
        self.go(0)
        db.upsert_room("101", "ST", 20)
        db.upsert_room("102", "ST", 20)
        calc.sync_all_rooms_occupancy()

    def go(self, offset, hour=9):
        """Le programme est utilisé au jour J+offset."""
        now = datetime.combine(date.today() + timedelta(days=offset), datetime.min.time()).replace(hour=hour)

        class FakeDate(date):
            @classmethod
            def today(cls):
                return cls(now.year, now.month, now.day)

        for target, value in ((mock.patch.object(calc, "date", FakeDate), None),
                              (mock.patch.object(db, "now_iso", lambda: now.strftime("%Y-%m-%d %H:%M:%S")), None)):
            target.start()
            self.addCleanup(target.stop)

    def state(self, room="101"):
        for _ in range(2):  # une seconde actualisation ne doit rien changer
            calc.sync_all_rooms_occupancy()
            r = db.get_room(room)
            seen = (r["status"], r["occupant"])
            calc.sync_room_occupancy(room)
            r = db.get_room(room)
            self.assertEqual((r["status"], r["occupant"]), seen)
        return seen

    def clean(self, room="101"):
        db.update_room_status(room, "Libre et propre")
        db.mark_room_cleaned(room, "Test")

    def long(self, id_=None, **extra):
        data = dict(occupant="L", room_no="101", arrival=day(0), active=1, monthly_rent=0, monthly_charges=0)
        data.update(extra)
        return db.save_long_stay(data, id_)

    def test_normal_stay(self):
        self.stay(arrival=1, departure=3)
        self.assertEqual(self.state(), ("Réservée", "A"))
        self.go(1)
        self.assertEqual(self.state(), ("Occupée", "A"))
        self.go(2)
        self.assertEqual(self.state(), ("Occupée", "A"))
        self.go(3)
        self.assertEqual(self.state(), ("Libre et sale", None))
        self.go(4)
        self.assertEqual(self.state(), ("Libre et sale", None))
        self.clean()
        self.assertEqual(self.state(), ("Libre et propre", None))

    def test_program_closed_during_stay(self):
        self.stay(arrival=1, departure=3)
        self.state()
        self.go(3)
        self.assertEqual(self.state(), ("Libre et sale", None))
        self.clean()
        self.assertEqual(self.state(), ("Libre et propre", None))

    def test_program_closed_for_days_with_next_booking(self):
        self.stay(arrival=1, departure=3)
        self.stay("B", arrival=9, departure=11)
        self.state()
        self.go(6)
        self.assertEqual(self.state(), ("Libre et sale", None))
        self.clean()
        self.assertEqual(self.state(), ("Réservée", "B"))
        self.go(7)
        self.assertEqual(self.state(), ("Réservée", "B"))

    def test_program_closed_then_arrival_today(self):
        self.stay(arrival=0, departure=2)
        self.stay("B", arrival=3, departure=5)
        self.state()
        self.go(3)
        self.assertEqual(self.state(), ("Libre et sale", None))
        self.clean()
        self.assertEqual(self.state(), ("Occupée", "B"))

    def test_program_closed_then_same_day_turnover(self):
        self.stay(arrival=1, departure=3)
        self.stay("B", arrival=3, departure=5)
        self.state()
        self.go(3)
        self.assertEqual(self.state(), ("Libre et sale", None))
        self.go(4)  # le client est entré sans que le ménage soit noté
        self.assertEqual(self.state(), ("Occupée", "B"))

    def test_same_client_extends(self):
        self.stay(arrival=0, departure=2)
        self.state()
        self.stay(arrival=2, departure=4)
        self.go(2)
        self.assertEqual(self.state(), ("Occupée", "A"))

    def test_early_and_late_departure(self):
        id_ = self.stay(arrival=0, departure=5)
        self.state()
        self.go(2)
        row = dict(db.get_short_stay(id_))
        db.save_short_stay({**row, "departure": day(2)}, id_)
        self.assertEqual(self.state(), ("Libre et sale", None))
        db.save_short_stay({**row, "departure": day(3)}, id_)
        self.assertEqual(self.state(), ("Occupée", "A"))

    def test_change_of_room_with_arrival_in_old_room(self):
        id_ = self.stay(arrival=0, departure=5)
        self.state()
        self.go(2)
        db.save_short_stay({**dict(db.get_short_stay(id_)), "room_no": "102"}, id_)
        self.stay("B", arrival=2, departure=4)
        self.assertEqual(self.state("102"), ("Occupée", "A"))
        self.assertEqual(self.state("101"), ("Libre et sale", None))

    def test_client_renamed_on_arrival_day(self):
        id_ = self.stay(arrival=0, departure=2)
        self.state()
        db.save_short_stay({**dict(db.get_short_stay(id_)), "client": "A bis"}, id_)
        self.assertEqual(self.state(), ("Occupée", "A bis"))

    def test_cancelled_during_stay_or_before(self):
        id_ = self.stay(arrival=0, departure=5)
        self.state()
        later = self.stay("B", room="102", arrival=3, departure=5)
        self.assertEqual(self.state("102"), ("Réservée", "B"))
        self.go(1)
        db.cancel_short_stay(id_, day(1), "", 0)
        db.cancel_short_stay(later, day(1), "", 0)
        self.assertEqual(self.state("101"), ("Libre et sale", None))
        self.assertEqual(self.state("102"), ("Libre et propre", None))
        self.go(5)
        self.assertEqual(self.state("102"), ("Libre et propre", None))

    def test_out_of_order_is_kept(self):
        self.stay(arrival=1, departure=3)
        db.update_room_status("101", "HS", None, "Fuite")
        for offset in (0, 1, 3):
            self.go(offset)
            self.assertEqual(self.state(), ("HS", None))

    def test_manual_occupied_is_kept(self):
        db.update_room_status("101", "Occupée", "Ami")
        self.go(5)
        self.assertEqual(self.state(), ("Occupée", "Ami"))

    def test_old_departures_are_not_reopened(self):
        self.stay(arrival=-9, departure=-7)
        self.assertEqual(self.state(), ("Libre et propre", None))
        self.go(3)
        self.assertEqual(self.state(), ("Libre et propre", None))

    def test_long_stay_departure(self):
        id_ = self.long(departure=day(4))
        self.assertEqual(self.state(), ("Occupée", "L"))
        self.go(3)
        self.assertEqual(self.state(), ("Occupée", "L"))
        self.go(4)
        self.assertEqual(self.state(), ("Libre et sale", None))
        self.assertEqual(db.get_long_stay(id_)["active"], 0)
        self.clean()
        self.assertEqual(self.state(), ("Libre et propre", None))

    def test_long_stay_without_departure_stays_occupied(self):
        id_ = self.long(arrival=day(-60), duration_months=1)
        self.go(40)
        self.assertEqual(self.state(), ("Occupée", "L"))
        self.assertLess(calc.long_stay_expected_end(db.get_long_stay(id_)), date.today())
        self.long(id_, arrival=day(-60), active=0)
        self.assertEqual(self.state(), ("Libre et sale", None))

    def test_long_stay_without_arrival_date(self):
        self.long(arrival=None)
        self.assertEqual(self.state(), ("Occupée", "L"))

    def test_long_stay_conflicts(self):
        id_ = self.long(departure=day(4))
        self.assertEqual(len(db.overlapping_long_stays("101", day(3), day(6))), 1)
        self.assertEqual(db.overlapping_long_stays("101", day(4), day(6)), [])
        self.assertEqual(db.overlapping_long_stays("101", day(3), day(6), exclude_id=id_), [])


class SafetyTest(Base):
    def setUp(self):
        super().setUp()
        db.init_db()
        self.usb = os.path.join(self.tmp.name, "cle")

    def test_external_backup(self):
        self.assertFalse(db.external_backup())  # non réglée
        db.set_setting("external_backup_folder", self.usb)
        self.assertFalse(db.external_backup())  # clé absente : rien n'est créé
        self.assertFalse(os.path.exists(self.usb))
        db.maybe_auto_backup()
        self.assertTrue(db.backup_status()[1])
        os.mkdir(self.usb)
        for n in range(31):
            open(os.path.join(self.usb, f"arcantis_202001{n + 1:02d}.db"), "w").close()
        other = os.path.join(self.usb, "photo.db")
        open(other, "w").close()
        self.assertTrue(db.external_backup())
        db.upsert_room("999", "ST", 20)
        self.assertTrue(db.external_backup())  # la copie du jour est mise à jour
        copies = sorted(f for f in os.listdir(self.usb) if f.startswith("arcantis_"))
        self.assertEqual(len(copies), 30)
        conn = sqlite3.connect(os.path.join(self.usb, copies[-1]))
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM rooms WHERE room_no='999'").fetchone()[0], 1)
        conn.close()
        self.assertTrue(os.path.exists(other))
        self.assertFalse(db.backup_status()[1])

    def test_failed_external_backup_is_reported(self):
        os.mkdir(self.usb)
        db.set_setting("external_backup_folder", self.usb)
        with mock.patch.object(db, "_copy_database", side_effect=OSError):
            self.assertFalse(db.external_backup())

    def test_single_instance(self):
        self.addCleanup(lambda: db._lock_file and db._lock_file.close())
        self.assertTrue(db.lock_single_instance())
        self.assertFalse(db.lock_single_instance())
        db._lock_file.close()
        self.assertTrue(db.lock_single_instance())


class FloorsTest(Base):
    def setUp(self):
        super().setUp()
        db.init_db()
        for no in ("501", "502", "601"):
            db.upsert_room(no, "ST", 20)

    def test_plan(self):
        self.assertEqual(len(floors.PLANNED), 96)
        self.assertEqual([n for n, i in floors.PLANNED.items() if i["pmr"]], ["108", "208", "308", "408"])
        self.assertEqual([floors.floor_of(n) for n in ("102", "718", "1203", "12", "A12", None)],
                         [1, 7, 12, None, None, None])

    def test_open_floor(self):
        state = floors.planned_state()
        self.assertEqual((len(state[2]["closed"]), len(state[3]["closed"]), state[3]["staff"]), (24, 23, ["322"]))
        chosen = [(n, "2P" if n == "202" else "ST", floors.PLANNED[n]["pmr"]) for n in state[2]["closed"]]
        self.assertEqual(db.open_rooms(chosen, "Libre et sale"), 24)
        self.assertEqual((db.get_room("202")["type"], db.get_room("208")["pmr"], db.get_room("208")["status"]),
                         ("2P", 1, "Libre et sale"))
        self.assertEqual([f for f, _ in floors.group_by_floor(db.list_rooms())], [2, 5, 6])
        db.update_room_status("202", "HS")
        self.assertEqual(db.open_rooms(chosen, "Libre et propre"), 0)  # déjà ouvertes : inchangées
        self.assertEqual(db.get_room("202")["status"], "HS")
        db.delete_room("202")
        self.assertEqual(floors.planned_state()[2]["closed"], ["202"])

    def test_staff_room_stays_reserved(self):
        db.open_rooms([("322", "ST", False)], "Libre et propre")
        self.assertTrue(db.is_staff_room("322"))

    def test_availability(self):
        id_ = self.stay("A", room="501", arrival=1, departure=4)
        level = lambda a, d, **kw: {n: v[0] for n, v in calc.rooms_availability(day(a), d and day(d), **kw).items()}
        self.assertEqual(level(2, 3), {"501": "taken", "502": "free", "601": "free"})
        self.assertEqual(level(4, 6)["501"], "free")  # arrivée le jour du départ
        self.assertEqual(level(0, 1)["501"], "free")
        self.assertEqual(level(2, 3, exclude_short=id_)["501"], "free")
        self.assertEqual(level(0, None)["501"], "taken")
        db.save_long_stay(dict(occupant="L", room_no="502", arrival=None, active=1, monthly_rent=0, monthly_charges=0))
        db.update_room_status("601", "HS")
        self.assertEqual(level(300, 301), {"501": "free", "502": "taken", "601": "warn"})

    def test_list_by_parts(self):
        for n in range(5):
            self.stay(f"P{n}", room="501", arrival=-20 + n, departure=-19 + n)
        self.stay("Present", room="501", arrival=-1, departure=1, accom_collected=100, tax_collected=11.72)
        self.stay("Futur", room="501", arrival=3, departure=4)
        db.cancel_short_stay(self.stay("X", room="501", arrival=5, departure=6), day(0), "", 0)
        view = lambda v, **kw: db.short_stays_view(v, day(0), **kw)
        rows, total = view("past", limit=2)
        self.assertEqual(([r["client"] for r in rows], total), (["P4", "P3"], 5))
        self.assertEqual([[r["client"] for r in view(v)[0]] for v in ("day", "upcoming", "cancelled")],
                         [["Present"], ["Futur"], ["X"]])
        self.assertEqual(view("past", search="P2")[1], 1)
        self.assertEqual({r["client"] for r in db.list_unpaid_candidates(day(0))}, {f"P{n}" for n in range(5)})

    def test_housekeeping_sheet(self):
        try:
            import pdf_housekeeping
        except ImportError:
            self.skipTest("reportlab absent")
        self.stay("B", room="502", arrival=0, departure=2)
        self.stay("C", room="601", arrival=-1, departure=2)
        for no in ("501", "502"):
            db.update_room_status(no, "Libre et sale", None, "<Fuite> & co")
        calc.sync_all_rooms_occupancy()
        flat = lambda **kw: [(f, [(i["room"]["room_no"], i["kind"]) for i in items])
                             for f, items in pdf_housekeeping.housekeeping_rooms(**kw)]
        self.assertEqual(flat(), [(5, [("502", "clean"), ("501", "clean")])])  # l'arrivée du jour d'abord
        self.assertEqual(flat(include_stayovers=True)[1], (6, [("601", "stay")]))
        self.assertEqual(flat(only_floors=[6]), [])
        path = os.path.join(self.tmp.name, "f.pdf")
        for options in ({}, {"page_per_floor": True, "include_stayovers": True, "housekeeper": "A & B"}, {"only_floors": [6]}):
            pdf_housekeeping.export_housekeeping(path, **options)
            self.assertGreater(os.path.getsize(path), 1500)


if __name__ == "__main__":
    unittest.main()
