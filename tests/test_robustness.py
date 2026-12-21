"""Hostile input, damaged files, repeated and parallel edits."""
import base64
import json
import threading
import time
import unittest
from collections import Counter
from pathlib import Path

from archetype_engine import knowledge
from archetype_engine.deckcode import DeckCodeError, decode
from archetype_engine.engine import Detector
from archetype_engine.learn import discover
from archetype_engine.review import ReviewQueue, read_codes
from archetype_engine.update import save
from tests.test_learning import NEW, TempData


def encode(ones=(), twos=(), many=(), hero=274, fmt=2) -> str:
    def varint(n):
        out = bytearray()
        while True:
            out.append((n & 0x7F) | (0x80 if n > 0x7F else 0))
            n >>= 7
            if not n:
                return bytes(out)
    numbers = [0, 1, fmt, 1, hero, len(ones), *ones, len(twos), *twos, len(many), *(x for pair in many for x in pair)]
    return base64.b64encode(b"".join(map(varint, numbers))).decode()


class DeckCodes(unittest.TestCase):
    def test_impossible_counts_are_refused_quickly(self):
        start = time.monotonic()
        for code in (encode(many=[(1, 2_000_000_000)]), encode(many=[(1, 0)]), encode(ones=range(1, 5000))):
            with self.subTest(code=code[:20]), self.assertRaises(DeckCodeError):
                decode(code)
        self.assertLess(time.monotonic() - start, 0.5)

    def test_real_decks_with_many_copies_still_work(self):
        self.assertEqual(sum(n for _, n in decode(encode(many=[(1, 30)])).cards), 30)


class Discovery(TempData):
    def test_decks_of_unknown_cards_do_not_break_discover(self):
        hero = decode(self.new_codes[0]).hero
        codes = [encode(ones=range(900_000 + i, 900_030 + i), hero=hero) for i in range(12)]
        self.assertEqual(discover(Detector(self.store), codes), [])


class Queue(TempData):
    def setUp(self):
        super().setUp()
        self.detector = Detector(self.store)
        self.path = Path(self.tmp.name) / "queue.jsonl"

    def view(self, code):
        try:
            return self.detector.view_code(code)
        except DeckCodeError:
            return None

    def queue(self):
        return ReviewQueue(self.path, self.view)

    def test_damaged_lines_are_skipped_and_the_queue_continues(self):
        good, other = self.new_codes[:2]
        self.path.write_bytes(json.dumps({"code": good}).encode() + b'\n{"code": "AAE\n\xff\xfe\n[]\n{"co')
        queue = self.queue()
        self.assertEqual(len(queue.seen), 1)
        queue.add(other, self.view(other), None)
        self.assertEqual([c for c in read_codes(self.path) if self.view(c)], [good, other])

    def test_one_deck_written_differently_is_queued_once(self):
        deck = decode(self.new_codes[0])
        cards = [dbf for dbf, n in deck.cards for _ in range(n)]
        ones = [d for d, n in Counter(cards).items() if n == 1]
        twos = [d for d, n in Counter(cards).items() if n == 2]
        codes = [encode(ones, twos, hero=deck.hero), encode(ones[::-1], twos[::-1], hero=deck.hero),
                 encode(many=[(d, 1) for d in ones] + [(d, 2) for d in twos], hero=deck.hero)]
        self.assertEqual(len(set(codes)), 3)
        queue = self.queue()
        for code in codes:
            queue.add(code, self.view(code), None)
        self.assertEqual(len(read_codes(self.path)), 1)

    def test_fragments_are_not_queued(self):
        deck = decode(self.new_codes[0])
        code = encode(ones=[d for d, _ in deck.cards][:5], hero=deck.hero)
        self.queue().add(code, self.view(code), None)
        self.assertFalse(self.path.exists())

    def test_queue_starts_over_after_it_was_processed(self):
        code, queue = self.new_codes[0], self.queue()
        queue.add(code, self.view(code), None)
        self.path.write_text("", encoding="utf-8")
        queue.add(code, self.view(code), None)
        self.assertEqual(len(read_codes(self.path)), 1)

    def test_write_errors_do_not_reach_the_caller(self):
        queue = self.queue()
        queue.path = Path(self.tmp.name)  # a folder cannot be opened for writing
        queue.add(self.new_codes[0], self.view(self.new_codes[0]), None)
        self.assertEqual(queue.counts["queue_errors"], 1)


class Accepting(TempData):
    def test_same_decks_cannot_get_a_second_name(self):
        item, _ = self.learn()
        with self.assertRaises(knowledge.KnowledgeError):
            knowledge.accept(item, "Other DH", "Другой Охотник на демонов", self.store)
        self.assertEqual(list(self.store.learned()), [NEW])

    def test_repeated_accept_keeps_the_russian_name(self):
        item, _ = self.learn()
        self.assertEqual(knowledge.accept(item, NEW, None, self.store)["ru"], "Раза Охотник на демонов")

    def test_the_newest_archetype_is_checked_first_after_reload(self):
        item, _ = self.learn()
        # Names chosen so that alphabetical order would give the wrong answer.
        for name in ("Zeta DH", "Alpha DH"):
            knowledge.accept(item, name, name, self.store, force=True)
        self.assertEqual(list(self.store.learned())[-1], "Alpha DH")
        rules = Detector(self.store).rulesets["standard", "DEMONHUNTER"].rules
        self.assertEqual(rules[0].archetype, "Alpha DH")

    def test_parallel_accepts_do_not_lose_each_other(self):
        item, _ = self.learn()
        errors = []

        def accept(name):
            try:
                knowledge.accept(item, name, name, self.store, force=True)
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        threads = [threading.Thread(target=accept, args=(f"Copy {i}",)) for i in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(set(self.store.learned()), {NEW, "Copy 0", "Copy 1", "Copy 2"})


class CardUpdate(TempData):
    def test_cards_that_break_a_rule_are_not_saved(self):
        path = self.data / "cards.json"
        before = path.read_bytes()
        cards = json.loads(before)
        cards["cards"] = [c for c in cards["cards"] if c["name"] != "C'Thun, Eye of the Empire"]
        with self.assertRaises(ValueError):
            save(cards, self.store)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.data.glob("cards.json.*")), [])

    def test_check_reports_data_that_cannot_load(self):
        path = self.data / "rules/standard/mage.json"
        path.write_text(path.read_text(encoding="utf-8").replace('"card": "', '"card": "No Such ', 1), encoding="utf-8")
        problems = knowledge.check(self.store)
        self.assertEqual(len(problems), 1)
        self.assertIn("cannot load", problems[0])


del TempData  # the base class has no tests of its own here

if __name__ == "__main__":
    unittest.main()
