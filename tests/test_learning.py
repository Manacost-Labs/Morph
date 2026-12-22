import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from archetype_engine import knowledge, server
from archetype_engine.deckcode import DeckCodeError, decode
from archetype_engine.engine import Detector
from archetype_engine.learn import discover
from archetype_engine.review import ReviewQueue, read_codes
from archetype_engine.rules import RuleError
from archetype_engine.store import DATA, Store
from archetype_engine.update import build, compare, save

NEW = "Raza DH"  # plays the part of an archetype that has just appeared


def deck_rows(path="decks/standard.jsonl"):
    with (DATA / path).open(encoding="utf-8") as lines:
        return [json.loads(line) for line in lines]


class TempData(unittest.TestCase):
    """A copy of the data in which the archetype NEW has never existed."""

    @classmethod
    def setUpClass(cls):
        rows = deck_rows()
        cls.new_codes = [r["code"] for r in rows if r["archetype"] == NEW]
        cls.old_codes = [r["code"] for r in rows if r["class"] == "DEMONHUNTER" and r["archetype"] != NEW]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / "data"
        self.store = Store(self.data, Path(self.tmp.name) / "state")
        self.store.state.mkdir()
        shutil.copytree(DATA, self.data)
        if self.store.learned_path.exists():
            self.store.learned_path.unlink()
        for path in (self.data / "decks").glob("*.jsonl"):
            kept = [line for line in path.read_text(encoding="utf-8").splitlines(True)
                    if json.loads(line)["archetype"] != NEW]
            path.write_text("".join(kept), encoding="utf-8")
        rules = self.data / "rules/standard/demonhunter.json"
        raw = json.loads(rules.read_text(encoding="utf-8"))
        raw["rules"] = [r for r in raw["rules"] if r["archetype"] != NEW]
        rules.write_text(json.dumps(raw), encoding="utf-8")

    def learn(self):
        detector = Detector(self.store)
        found = discover(detector, self.new_codes[:20] + self.old_codes[:40])
        items = [knowledge.proposal(detector, f) for f in found]
        self.assertEqual(len(items), 1)
        self.assertLessEqual(set(items[0]["decks"]), set(self.new_codes))
        return items[0], knowledge.accept(items[0], NEW, "Раза Охотник на демонов", self.store)


class LearningLoop(TempData):
    def test_new_archetype_is_noticed_learned_and_forgotten(self):
        unseen = self.new_codes[20:]
        before = Detector(self.store)
        self.assertTrue(all(before.detect(c).archetype != NEW for c in unseen))
        known = {c: before.detect(c).archetype for c in self.old_codes}

        _, result = self.learn()
        self.assertEqual(result["spoiled"], {})
        after = Detector(self.store)
        named = [after.detect(c) for c in unseen]
        self.assertGreaterEqual(sum(r.archetype == NEW for r in named) / len(named), 0.9)
        self.assertEqual(named[0].archetype_ru, "Раза Охотник на демонов")
        changed = sum(after.detect(c).archetype != was for c, was in known.items())
        self.assertLessEqual(changed, 0.005 * len(known))

        knowledge.forget(NEW, self.store)
        again = Detector(self.store)
        self.assertEqual({c: again.detect(c).archetype for c in self.old_codes}, known)

    def test_nothing_is_reported_when_nothing_is_new(self):
        self.assertEqual(discover(Detector(self.store), self.old_codes[:120]), [])

    def test_every_class_can_learn(self):
        """accept() runs all rules of the class on its known decks: size, sideboard, runes and the rest."""
        codes = {r["class"]: r["code"] for r in deck_rows()}
        for hero_class in ("WARLOCK", "PALADIN", "DEATHKNIGHT"):
            with self.subTest(hero_class):
                code = codes[hero_class]
                card = next(iter(Detector(self.store).view_code(code).cards))
                item = {"class": hero_class, "format": "standard", "decks": [code], "rules": [{"card": card}]}
                knowledge.accept(item, f"Test {hero_class}", "Тест", self.store, force=True)
                self.assertEqual(Detector(self.store).detect(code).archetype, f"Test {hero_class}")

    def test_harmful_rule_is_refused_and_not_saved(self):
        item = {"class": "DEMONHUNTER", "format": "standard", "decks": self.new_codes[:5],
                "rules": [{"card": "C'Thun, Eye of the Empire"}]}
        with self.assertRaises(knowledge.KnowledgeError):
            knowledge.accept(item, NEW, "Раза", self.store)
        self.assertFalse(self.store.learned_path.exists())

    def test_rotation_shows_up_in_check(self):
        path = self.data / "formats.json"
        formats = json.loads(path.read_text(encoding="utf-8"))
        formats["standard"]["rotated_sets"].append("CATACLYSM")
        path.write_text(json.dumps(formats), encoding="utf-8")
        fresh = [r["code"] for r in deck_rows() if r["recent"]][:400]
        problems = knowledge.check(self.store, fresh)
        self.assertTrue(any("left standard" in p for p in problems))
        self.assertTrue(any("CATACLYSM is marked as rotated" in p for p in problems))


class Patch(unittest.TestCase):
    def test_changes_are_reported(self):
        card = {"id": "X_1", "dbfId": 1, "name": "A", "set": "CORE", "type": "MINION", "cost": 3, "collectible": True}
        old = build([card], [])
        new = build([{**card, "cost": 2}, {**card, "id": "N_1", "dbfId": 2, "name": "B", "set": "NEXT"}], [])
        report = "\n".join(compare(old, new))
        self.assertIn("A: cost 3 -> 2", report)
        self.assertIn("1 new cards in set NEXT (new set", report)


class Http(TempData):
    def setUp(self):
        super().setUp()
        self.queue = Path(self.tmp.name) / "queue.jsonl"
        self.service = server.Service(self.store, self.queue)
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(self.service))
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def call(self, path, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.http.server_port}{path}",
                                         data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    def test_answers_and_queue(self):
        status, answer = self.call("/detect", {"codes": self.new_codes[:3] + self.new_codes[:1]})
        self.assertEqual((status, len(answer["results"])), (200, 4))
        rows = [json.loads(line) for line in self.queue.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), len({r["code"] for r in rows}))
        self.assertTrue(rows)
        self.assertEqual(self.call("/health")[1]["queue"], len(rows))

    def test_bad_requests(self):
        for path, body in (("/detect", None), ("/detect?code=zzz", None), ("/detect", {"codes": []}),
                           ("/detect", {"codes": [1]}), ("/detect", [1]), ("/detect", {"codes": ["A"] * 101})):
            with self.subTest(path=path, body=body):
                self.assertEqual(self.call(path, body)[0], 400)
        self.assertEqual(self.call("/nope")[0], 404)

    def test_picks_up_new_knowledge_without_restart(self):
        code = self.new_codes[25]
        self.assertNotEqual(self.service.detect(code)["archetype"], NEW)
        self.learn()
        self.service.checked = -1e9
        self.assertEqual(self.service.detect(code)["archetype"], NEW)

    def test_keeps_answering_when_data_is_broken(self):
        old = self.service.version
        self.store.learned_path.write_text("{broken", encoding="utf-8")
        self.service.checked = -1e9
        self.assertIn("archetype", self.service.detect(self.old_codes[0]))
        self.assertEqual(self.service.version, old)


if __name__ == "__main__":
    unittest.main()
