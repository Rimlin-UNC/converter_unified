import sqlite3
import unittest

import converter_unified as cu
from correction_controls import disabled_rules


class CorrectionControlsTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.execute("""CREATE TABLE corrections (
            error_text TEXT, correct_text TEXT, engine TEXT, frequency INTEGER)""")
        self.conn.executemany("INSERT INTO corrections VALUES (?,?,?,?)", [
            ("mistkae", "mistake", "tesseract", 3), ("mistkae", "other", "easyocr", 2),
            ("err", "correct", None, 1)])
        self.conn.commit()

    def test_old_database_without_switch_table_is_compatible(self):
        self.assertEqual(len(cu.load_corrections(conn=self.conn)), 3)
        self.assertEqual(disabled_rules(self.conn), set())

    def test_disable_only_selected_engine_and_reenable(self):
        cu.manage_correction_rule("mistkae", "mistake", "tesseract", enabled=False, conn=self.conn)
        self.assertEqual(cu.apply_corrections("mistkae", engine="tesseract", conn=self.conn,
                                             log_callback=lambda *_: None)[0], "mistkae")
        self.assertEqual(cu.apply_corrections("mistkae", engine="easyocr", conn=self.conn,
                                             log_callback=lambda *_: None)[0], "other")
        self.assertEqual(len(cu.load_corrections(conn=self.conn, include_disabled=True)), 3)
        cu.manage_correction_rule("mistkae", "mistake", "tesseract", enabled=True, conn=self.conn)
        self.assertEqual(cu.apply_corrections("mistkae", engine="tesseract", conn=self.conn,
                                             log_callback=lambda *_: None)[0], "mistake")

    def test_undo_is_per_rule_and_does_not_change_unrelated_rule(self):
        cu.manage_correction_rule("mistkae", "mistake", "tesseract", enabled=False, conn=self.conn)
        cu.manage_correction_rule("err", "correct", enabled=False, conn=self.conn)
        self.assertTrue(cu.manage_correction_rule("mistkae", "mistake", "tesseract", undo=True, conn=self.conn))
        self.assertEqual(disabled_rules(self.conn), {("err", "correct", "")})
        self.assertFalse(cu.manage_correction_rule("mistkae", "mistake", "tesseract", undo=True, conn=self.conn))

    def test_repeated_noop_does_not_create_undo_history(self):
        self.assertFalse(cu.manage_correction_rule("err", "correct", enabled=True, conn=self.conn))
        self.assertFalse(cu.manage_correction_rule("err", "correct", undo=True, conn=self.conn))

    def test_unknown_rule_and_invalid_state_are_rejected(self):
        with self.assertRaises(ValueError):
            cu.manage_correction_rule("unknown", "value", enabled=False, conn=self.conn)
        with self.assertRaises(ValueError):
            cu.manage_correction_rule("err", "correct", enabled="false", conn=self.conn)

    def test_clearing_one_engine_clears_only_its_switches(self):
        cu.manage_correction_rule("mistkae", "mistake", "tesseract", enabled=False, conn=self.conn)
        cu.manage_correction_rule("err", "correct", enabled=False, conn=self.conn)
        cu.clear_corrections(engine="tesseract", conn=self.conn, log_callback=lambda *_: None)
        self.assertEqual(disabled_rules(self.conn), {("err", "correct", "")})

    def test_effective_correction_hash_changes_on_disable(self):
        before = cu.get_params_hash(rules=cu.load_corrections(conn=self.conn))
        cu.manage_correction_rule("err", "correct", enabled=False, conn=self.conn)
        after = cu.get_params_hash(rules=cu.load_corrections(conn=self.conn))
        self.assertNotEqual(before, after)


if __name__ == "__main__":
    unittest.main()
