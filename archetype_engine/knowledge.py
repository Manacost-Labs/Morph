"""Changing what the engine knows: accept a proposal, forget it, and check that the data is healthy."""
from __future__ import annotations

from collections import Counter
from datetime import date

from .corpus import bag
from .deckcode import DeckCodeError
from .engine import Detector
from .learn import Discovery, rule_hits, suggest_rules
from .rules import RuleError
from .store import Store, write_json

MAX_HARM = 0.005     # learned archetypes together may spoil at most this share of the class's known decks
MAX_CONFLICT = 0.2   # and at most this share of a proposal may already belong to another archetype
CLASS_RU = {
    "DEATHKNIGHT": "Рыцарь смерти", "DEMONHUNTER": "Охотник на демонов", "DRUID": "Друид", "HUNTER": "Охотник",
    "MAGE": "Маг", "PALADIN": "Паладин", "PRIEST": "Жрец", "ROGUE": "Разбойник", "SHAMAN": "Шаман",
    "WARLOCK": "Чернокнижник", "WARRIOR": "Воин",
}


class KnowledgeError(ValueError):
    pass


def proposal(detector: Detector, found: Discovery) -> dict:
    """A discovery as plain data, with a drafted rule and a suggested Russian name."""
    fmt, hero_class = found.group.key
    views = [view for _, view, _ in found.group.decks]
    rules = suggest_rules(detector, found.group.key, None, views)
    plays = Counter(name for view in views for name in view.cards)
    cards = {name: card for view in views for name, card in view.cards.items()}
    core = found.new_core or found.group.core()
    legends = [name for name in core if cards[name].legendary]
    signature = max(legends or core or plays, key=lambda name: (plays[name], cards[name].cost))
    short = cards[signature].name_ru.split(",")[0]
    return {
        "class": hero_class, "format": fmt, "decks": [code for code, _, _ in found.group.decks],
        "looks_like": found.group.answer, "reason": found.reason, "new_cards": found.new_core,
        "core": found.group.core(), "suggested_ru": f"{short} {CLASS_RU[hero_class]}",
        "rules": [rule.when for rule in rules],
        "covers": sum(any(rule_hits(r.when, v) for r in rules) for v in views),
    }


def accept(item: dict, name: str, name_ru: str | None = None, store: Store | None = None, force: bool = False) -> dict:
    """Teach the engine a confirmed archetype and save it. Refuses when known decks would be spoiled."""
    store = store or Store()
    with store.editing():
        return _accept(item, name, name_ru, store, force)


def _accept(item: dict, name: str, name_ru: str | None, store: Store, force: bool) -> dict:
    detector, manual = Detector(store), Detector(store, learned=False)
    key = (item["format"], item["class"])
    if key not in detector.rulesets:
        raise KnowledgeError(f"no rules exist for {key}")
    learned = store.learned()
    old = learned.pop(name, None)  # goes back in as the newest
    if old and (old["format"], old["class"]) != key:
        raise KnowledgeError(f"{name} is already used for {old['class']}")
    if name in detector.names:
        name_ru = name_ru or detector.names[name]
    name_ru = name_ru or item["suggested_ru"]

    codes = list(dict.fromkeys((old["decks"] if old else []) + item["decks"]))
    views = [detector.view_code(code) for code in codes]
    taught = {bag(view) for view in views}
    known = [d for d in detector.known.decks[key] if d.archetype != name]
    taken = Counter({d.bag: d.archetype for d in known if d.bag in taught}.values())
    if sum(taken.values()) > MAX_CONFLICT * len(taught) and not force:
        raise KnowledgeError(f"{sum(taken.values())} of these {len(taught)} decks already belong to {dict(taken)}")

    # Right before means right with the hand-written rules or now, so small losses cannot add up unnoticed.
    known = [d for d in known if d.bag not in taught]
    right = [d for d in known if d.archetype in (_answers(manual, key, d), _answers(detector, key, d))]
    rules = item["rules"]
    if old:
        rules = [r.when for r in suggest_rules(detector, key, name, views)] or old["rules"]
    detector.learn(name, name_ru, key, rules, item["decks"])
    spoiled = Counter(d.archetype for d in right if _answers(detector, key, d) != d.archetype)
    if sum(spoiled.values()) > MAX_HARM * len(known) and not force:
        raise KnowledgeError(f"would rename {sum(spoiled.values())} of {len(known)} known decks: {dict(spoiled.most_common(5))}")
    learned[name] = {"ru": name_ru, "format": key[0], "class": key[1], "added": date.today().isoformat(),
                     "rules": rules, "decks": codes}
    write_json(store.learned_path, learned)
    return {"archetype": name, "ru": name_ru, "rules": rules, "decks": len(codes), "spoiled": dict(spoiled)}


def _answers(detector: Detector, key, deck) -> str | None:
    """The rules' answer for a known deck, rebuilt from its card names."""
    view = _View(detector, deck)
    hit = next(iter(detector.rulesets[key].matches(view)), None)
    return hit[0].archetype if hit else None


class _View:
    """Just enough of a DeckView to run rules on a deck kept as card names."""

    def __init__(self, detector: Detector, deck):
        names = Counter(name for name, _ in deck.bag if isinstance(name, str))
        self.cards = {name: detector.db.by_name[name] for name in names}
        self.copies, self.sideboard = names, set()
        self.runes = tuple(max((c.runes[i] for c in self.cards.values()), default=0) for i in range(3))


def forget(name: str, store: Store | None = None) -> None:
    store = store or Store()
    with store.editing():
        learned = store.learned()
        if name not in learned:
            raise KnowledgeError(f"{name} was not learned; hand-written rules live in data/rules")
        del learned[name]
        write_json(store.learned_path, learned)


def _cards_in(when, groups) -> set[str]:
    if isinstance(when, list):
        return set().union(*(_cards_in(part, groups) for part in when)) if when else set()
    if not isinstance(when, dict):
        return set()
    out = {when[k] for k in ("card", "sideboard") if k in when} | set(when.get("cards", ()))
    out |= set(groups.get(when.get("group"), ()))
    return out.union(*(_cards_in(when[k], groups) for k in ("all", "any") if k in when), set())


def check(store: Store | None = None, codes=()) -> list[str]:
    """Problems worth a person's attention, most useful after a patch or an expansion."""
    problems: list[str] = []
    try:
        detector = Detector(store)
    except (RuleError, ValueError) as error:
        return [f"the engine cannot load: {error}"]
    for (fmt, hero_class), ruleset in sorted(detector.rulesets.items()):
        legal = detector.legal.get(fmt, detector.db.names)
        for rule in ruleset.rules:
            cards = _cards_in(rule.when, ruleset.groups)
            gone = sorted(cards - legal)
            if gone and gone == sorted(cards):
                problems.append(f"{rule.id}: every card it relies on left {fmt}, the rule is dead")
            elif gone:
                problems.append(f"{rule.id}: cards left {fmt}: {', '.join(gone)}")
            if rule.archetype not in detector.names:
                problems.append(f"{rule.id}: no Russian name for {rule.archetype}")
    problems += _check_rotation(detector, codes)
    return problems


def _check_rotation(detector: Detector, codes) -> list[str]:
    """Compare the format settings with cards that fresh Standard decks really play."""
    legal, rotated = detector.legal["standard"], detector.rotated["standard"]
    decks, played, illegal, unknown = 0, Counter(), Counter(), Counter()
    for code in codes:
        try:
            view = detector.view_code(code)
        except DeckCodeError:
            continue
        if view.deck.format != "standard":
            continue
        decks += 1
        played.update({c.set for c in view.cards.values()})
        illegal.update({c.set for name, c in view.cards.items() if name not in legal})
        unknown.update(set(view.unknown))
    problems = [f"card id {dbf} is not in the database but is in {n} decks: run update-cards"
                for dbf, n in unknown.most_common(5) if n >= max(3, 0.02 * decks)]
    if decks < 200:
        return problems
    problems += [f"set {name} is marked as rotated but is in {n / decks:.0%} of fresh decks"
                 for name, n in illegal.most_common() if n >= 0.1 * decks]
    sizes = Counter(c.set for c in detector.db.by_id.values() if c.set not in rotated)
    problems += [f"set {name} is in none of {decks} fresh decks: it may have rotated out"
                 for name, size in sorted(sizes.items()) if size >= 100 and not played[name]]
    return problems
