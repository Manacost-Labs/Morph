import json
import tempfile
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path

from archetype_engine.cards import CardDB
from archetype_engine.deckcode import DeckCodeError, decode
from archetype_engine.engine import Detector
from archetype_engine.rules import RuleError, RuleSet
from archetype_engine.store import DATA

VOID_CTHUN = "AAECAea5AwSongbDgweD2gfziQgN4fgF0J4G3v8G/oMHqocHtpcHzpsHm7AHlb8Ht+EH1+kHvoEI+4kIAAA="
WILD = "AAEBAea5AwSongbDgweD2gfziQgN4fgF0J4G3v8G/oMHqocHtpcHzpsHm7AHlb8Ht+EH1+kHvoEI+4kIAAA="


class DeckCode(unittest.TestCase):
    def test_decodes(self):
        deck = decode(VOID_CTHUN)
        self.assertEqual(deck.format, "standard")
        self.assertEqual(sum(n for _, n in deck.cards), 30)

    def test_padding_is_optional(self):
        self.assertEqual(decode(VOID_CTHUN.rstrip("=")), decode(VOID_CTHUN))

    def test_rejects_garbage(self):
        for code in ("", "не код", "AAEC", "AAECAea5", VOID_CTHUN[:40], "/" * 80):
            with self.subTest(code), self.assertRaises(DeckCodeError):
                decode(code)


class Rules(unittest.TestCase):
    def load(self, when):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.json"
            path.write_text(json.dumps({"class": "MAGE", "format": "standard",
                                        "rules": [{"id": "a", "archetype": "A", "when": when}]}))
            return RuleSet(path, CardDB())

    def test_mistakes_fail_on_load(self):
        bad = [{"card": "No Such Card"}, {"group": "missing"}, {"count": {"tribe": "DRAGON"}, "min": 1},
               {"count": {"race": "DRAGON"}}, {"card": "Torch", "min": 1}, {"any": []}, {}]
        for when in bad:
            with self.subTest(when), self.assertRaises(RuleError):
                self.load(when)


class Detection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.det = Detector()

    def test_rule_result(self):
        res = self.det.detect(VOID_CTHUN)
        self.assertEqual((res.archetype, res.source), ("Void C'Thun DH", "rule"))
        self.assertIn("C'Thun, Eye of the Empire", res.evidence)
        self.assertTrue(res.archetype_ru)

    def test_close_deck_is_trusted(self):
        res = self.det.detect(VOID_CTHUN)
        self.assertEqual((res.confidence, res.needs_review), ("high", False))

    def test_rotated_cards_get_no_current_name(self):
        old = next(c for c in self.det.db.by_id.values() if c.name == "Ancient Shieldbearer" and c.set == "OG")
        deck = decode(VOID_CTHUN)
        view = self.det.view(type(deck)(deck.format, deck.hero, deck.cards + ((old.id, 1),)))
        res = self.det.detect_view(view)
        self.assertEqual((res.source, res.archetype, res.outdated_cards), ("outdated", None, ["Ancient Shieldbearer"]))

    def test_sideboard_must_be_legal_too(self):
        def with_sideboard(code, card):
            deck = decode(code)
            return self.det.detect_view(self.det.view(replace(deck, sideboard=((card, 1, deck.cards[0][0]),))))
        rotated = next(c.id for c in self.det.db.by_id.values() if c.name == "Ancient Shieldbearer" and c.set == "OG")
        res = with_sideboard(VOID_CTHUN, rotated)
        self.assertEqual((res.source, res.outdated_cards), ("outdated", ["Ancient Shieldbearer"]))
        self.assertEqual(self.det.detect(WILD).modifiers, ["STD"])
        for card in (rotated, 10**8):  # the second one is not in the database
            self.assertEqual(with_sideboard(WILD, card).modifiers, [])

    def test_unfamiliar_deck_is_sent_to_review(self):
        deck = decode(VOID_CTHUN)
        view = self.det.view(type(deck)(deck.format, deck.hero, deck.cards[:3]))
        self.assertTrue(self.det.detect_view(view).needs_review)

    def test_standard_deck_in_wild_follows_standard_rules(self):
        res = self.det.detect(WILD)
        self.assertEqual((res.format, res.plan, res.archetype), ("wild", "Void C'Thun DH", "STD Void C'Thun DH"))
        self.assertEqual(res.archetype_ru, self.det.detect(VOID_CTHUN).archetype_ru)

    def test_name_parts_come_from_the_deck(self):
        cases = {
            "AAEBAfHhBAyFF/3jBJfvBO3/Bb/ABs7xBq/0Bqn1Bp3bB6X6B6H8B7eACA6J5AS2+gSrgAXRngaSoAa7sQaf8Qas9Ab9/AaB/QaWggeu2geL+gfb+gcAAA==":
                ("XL Blood DK", ["XL"]),
            "AAEBAaIHHowC7QL1uwKRvAL8owPz3QOh+QP3nwTlsATHsgS3swSKyQT13QTXowXfwwX9xAXIlAaOlgbungb8pQa2tQazwQan0wai4QbBlweGqAeHqAeIqAeI2QfA+AcAAAEDjAL9xAX7sAP9xAWq6gb9xAUAAA==":
                ("HL Thief Rogue", ["HL"]),
        }
        for code, (name, parts) in cases.items():
            res = self.det.detect(code)
            self.assertEqual((res.archetype, res.modifiers), (name, parts))

    def test_ready_made_deck_of_many_classes(self):
        code = "AAEBAR8AD/gIjbsDtrsDzr4D6soF0fgFjpYGlaIG/MAGsf0GgpgHmacHmqcHm6cH66wHAAA="
        self.assertEqual(self.det.detect(code).plan, "Splendiferous Whizbang")

    def test_every_archetype_has_both_names(self):
        self.assertEqual(self.det.archetypes() - set(self.det.names), set())
        for english, russian in self.det.names.items():
            self.assertNotRegex(english, "[а-яёА-ЯЁ]")
            self.assertTrue(russian)

    def test_fixed_terms_are_translated_one_way(self):
        for english, russian in self.det.names.items():
            if "Big " in english:
                self.assertIn("Биг ", russian, english)
            if "Boar" in english:
                self.assertIn("на Элвиннских вепрях", russian, english)

    def test_all_classes_present(self):
        for fmt in ("standard", "wild"):
            self.assertEqual(len([k for k in self.det.rulesets if k[0] == fmt]), 11)

    def accuracy(self, path):
        seen = Counter()
        with (DATA / path).open(encoding="utf-8") as lines:
            for row in map(json.loads, lines):
                if row["recent"]:
                    seen[self.det.detect(row["code"]).plan == row["archetype"]] += 1
        return seen[True] / sum(seen.values())

    def test_accuracy_does_not_regress(self):
        self.assertGreaterEqual(self.accuracy("decks/standard.jsonl"), 0.997)
        self.assertGreaterEqual(self.accuracy("holdout/standard.jsonl"), 0.99)
        self.assertGreaterEqual(self.accuracy("holdout/current.jsonl"), 0.96)
        self.assertGreaterEqual(self.accuracy("holdout/standard_rare.jsonl"), 0.86)
        self.assertGreaterEqual(self.accuracy("holdout/standard_streamers.jsonl"), 0.86)
        self.assertGreaterEqual(self.accuracy("holdout/standard_from_wild.jsonl"), 0.88)
        self.assertGreaterEqual(self.accuracy("holdout/wild.jsonl"), 0.95)
        self.assertGreaterEqual(self.accuracy("holdout/wild_unusual.jsonl"), 0.92)

    def test_training_and_holdout_do_not_share_decks(self):
        def contents(code):  # one deck can have several codes: another format mark, another card order
            view = self.det.view_code(code)
            return self.det.key(view), frozenset(view.deck.cards), frozenset(view.deck.sideboard)

        def decks(folder):
            return {contents(json.loads(line)["code"]) for path in (DATA / folder).glob("*.jsonl")
                    for line in path.read_text(encoding="utf-8").splitlines()}
        self.assertEqual(decks("decks") & decks("holdout"), set())

    def test_a_closer_rival_lowers_confidence(self):
        checked = 0
        with (DATA / "holdout/standard_streamers.jsonl").open(encoding="utf-8") as lines:
            for row in map(json.loads, lines):
                view = self.det.view_code(row["code"])
                result = self.det.detect_view(view)
                closest = self.det.known.closest(view, ("standard", view.hero_class))
                rival = max(closest, key=closest.get)
                if result.source == "rule" and closest[rival] >= closest.get(result.archetype, 0) + 0.1:
                    checked += 1
                    self.assertEqual((result.confidence, result.alternatives[0]), ("low", rival))
        self.assertGreater(checked, 0)


if __name__ == "__main__":
    unittest.main()
