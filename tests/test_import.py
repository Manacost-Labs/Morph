import json
import unittest

from archetype_engine.cards import CardDB
from archetype_engine.rules import RuleError, match, validate
from archetype_engine.store import DATA
from tools.import_decks import UNNAMED, current_name


class Import(unittest.TestCase):
    def test_retired_names_become_current(self):
        renames = json.loads((DATA / "renames.json").read_text(encoding="utf-8"))
        for old, new in (("BUU Egg DK", "Egg DK"), ("BBB Harold DK", "Harold Blood DK"), ("XL Rafaamlock", "Rafaamlock"),
                         ("Burn Mage", "Burn Mage"), ("FF Frost DK", "Frost DK"),
                         ("XL HL Exodia Mage", "Exodia Mage"), ("Even Death Knight", "Even DK")):
            self.assertEqual(current_name(old, renames), new)

    def test_class_alone_is_not_a_name(self):
        renames = json.loads((DATA / "renames.json").read_text(encoding="utf-8"))
        for label, named in (("DK", False), ("BU DK", False), ("XL HL Warrior", False), ("Demon Hunter", False),
                             ("Blood DK", True), ("Burn Mage", True), ("Zoolock", True)):
            self.assertEqual(UNNAMED.match(current_name(label, renames)) is None, named, label)

    def test_stored_decks_use_current_names(self):
        renames = json.loads((DATA / "renames.json").read_text(encoding="utf-8"))
        for path in [*(DATA / "decks").glob("*.jsonl"), *(DATA / "holdout").glob("*.jsonl")]:
            for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
                self.assertEqual(current_name(row.get("was", row["archetype"]), renames), row["archetype"])


class DeckSize(unittest.TestCase):
    def test_size_counts_every_copy(self):
        class View:
            copies, unknown = {"A": 2, "B": 29}, [1]
        self.assertEqual(match({"size": {"min": 32, "max": 32}}, View, {}), [])
        self.assertIsNone(match({"size": {"max": 31}}, View, {}))
        with self.assertRaises(RuleError):
            validate({"size": {}}, CardDB(DATA / "cards.json"), {}, "test")


if __name__ == "__main__":
    unittest.main()
