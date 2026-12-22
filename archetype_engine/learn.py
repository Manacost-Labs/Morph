"""Learning from new decks: find groups that look like a new archetype and draft a rule for each.

Nothing here changes the engine's answers. The output is a proposal for a person to name and accept.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations

from .cards import DeckView
from .corpus import bag, similarity
from .deckcode import DeckCodeError
from .engine import Detector, Result
from .review import identity
from .rules import match

SAME_GROUP = 0.48  # average similarity that keeps a deck in a group
CORE = 0.80        # share of the group's decks that must play a card for it to be a core card
NEW_CORE = 0.10    # a core card is new when at most this share of the archetype's known decks play it
MAX_DECKS = 5000   # newest decks to look at; grouping time grows with the square of their number
MIN_NEW_CORE = 3   # this many new core cards make a group a separate plan even when each deck looks familiar


@dataclass
class Group:
    key: tuple[str, str]
    decks: list[tuple[str, DeckView, Result]] = field(default_factory=list)
    bags: list[frozenset] = field(default_factory=list)

    @property
    def answer(self) -> str | None:
        return Counter(r.archetype for _, _, r in self.decks).most_common(1)[0][0]

    @property
    def unsure(self) -> float:
        return sum(r.needs_review for _, _, r in self.decks) / len(self.decks)

    def core(self) -> list[str]:
        plays = Counter(name for _, view, _ in self.decks for name in view.cards)
        return [name for name, n in plays.most_common() if n >= CORE * len(self.decks)]


@dataclass
class Discovery:
    group: Group
    new_core: list[str]
    reason: str  # unfamiliar | variant


def group_decks(detector: Detector, codes) -> list[Group]:
    """Greedy average-link grouping within a class: decks with the same answer together, and besides
    that all uncertain decks together, because a new archetype is often split between several old names."""
    groups: dict[tuple, list[Group]] = defaultdict(list)
    seen = set()
    for code in list(codes)[-MAX_DECKS:]:
        try:
            view = detector.view_code(code)
        except DeckCodeError:
            continue
        if identity(view) in seen:
            continue
        seen.add(identity(view))
        result = detector.detect_view(view)
        key = (view.deck.format, view.hero_class)
        if result.source == "outdated" or key not in detector.rulesets:
            continue
        _join(groups[key, "answer", result.archetype], key, code, view, result)
        if result.needs_review:
            _join(groups[key, "uncertain"], key, code, view, result)
    return [group for part in groups.values() for group in part]


def _join(groups: list[Group], key, code: str, view: DeckView, result: Result) -> None:
    """Put the deck in the closest group, or start a new one."""
    mine, best, best_score = bag(view), None, SAME_GROUP
    for group in groups:
        score = sum(similarity(mine, other) for other in group.bags) / len(group.bags)
        if score >= best_score:
            best, best_score = group, score
    if best is None:
        best = Group(key)
        groups.append(best)
    best.decks.append((code, view, result))
    best.bags.append(mine)


def discover(detector: Detector, codes, min_size: int = 4) -> list[Discovery]:
    found = []
    for group in group_decks(detector, codes):
        if len(group.decks) < min_size:
            continue
        new_core = group.core()
        if not new_core:  # nothing in common that the card database knows
            continue
        if group.answer:
            plays, total = detector.known.profile(group.key, group.answer)
            new_core = [name for name in new_core if plays[name] <= NEW_CORE * total]
        if group.unsure >= 0.5:
            found.append(Discovery(group, new_core, "unfamiliar"))
        elif len(new_core) >= MIN_NEW_CORE:
            found.append(Discovery(group, new_core, "variant"))
    found.sort(key=lambda d: -len(d.group.decks))
    kept, shown = [], set()
    for item in found:  # the same decks are shown once, in their largest group
        codes_here = {code for code, _, _ in item.group.decks}
        if len(codes_here & shown) < 0.5 * len(codes_here):
            kept.append(item)
            shown |= codes_here
    return kept


@dataclass
class Suggestion:
    when: dict
    covers: int
    total: int
    false_hits: Counter  # archetypes of known decks the rule would wrongly take

    score: float = 0.0


def suggest_rules(detector: Detector, key, archetype: str | None, views: list[DeckView],
                  limit: int = 3) -> list[Suggestion]:
    """Rules that together cover the decks: the best one first, then one for what it leaves out."""
    rules, left = [], list(views)
    while left and len(rules) < limit and (not rules or len(left) >= max(3, 0.1 * len(views))):
        # Decks of one archetype come in versions; when no rule fits them all, settle for the largest part.
        for share in (0.6, 0.25):
            rule = suggest_rule(detector, key, left, archetype, share)
            if rule and sum(rule.false_hits.values()) <= 0.1 * rule.covers:
                break
        else:
            break
        rules.append(rule)
        left = [view for view in left if not rule_hits(rule.when, view)]
    return rules


def suggest_rule(detector: Detector, key, views: list[DeckView], archetype: str | None = None,
                 share: float = 0.6) -> Suggestion | None:
    """Search small conditions (one to three cards, a package, a card minus another) for the one
    that covers the decks and takes the fewest known decks of other archetypes in the class."""
    mine = {bag(view) for view in views}
    others = [d for d in detector.known.decks[key] if d.archetype != archetype and d.bag not in mine]
    other_cards = [frozenset(name for name, _ in d.bag) for d in others]
    plays = Counter(name for v in views for name in v.cards)
    rivals = Counter(name for cards in other_cards for name in cards)
    total, n_other = len(views), max(1, len(others))

    def bits(rows, name):
        return sum(1 << i for i, cards in enumerate(rows) if name in cards)

    lift = sorted((n for n in plays if plays[n] >= share * total),
                  key=lambda n: rivals[n] / n_other - plays[n] / total)[:16]
    pos = {n: bits([v.cards for v in views], n) for n in lift}
    neg = {n: bits(other_cards, n) for n in lift}
    everyone, count = (1 << total) - 1, lambda mask: bin(mask).count("1")
    options: list[tuple[dict, int, int]] = []
    for size in (1, 2, 3):
        for names in combinations(lift, size):
            p, q = everyone, (1 << len(others)) - 1
            for name in names:
                p, q = p & pos[name], q & neg[name]
            if count(p) >= share * total:
                options.append(({"card": names[0]} if size == 1 else {"cards": list(names)}, p, q))
    for size in range(4, min(9, len(lift) + 1)):
        names = lift[:size]
        have_pos = [sum(pos[n] >> i & 1 for n in names) for i in range(total)]
        have_neg = [sum(neg[n] >> i & 1 for n in names) for i in range(len(others))]
        for least in range(2, size):
            options.append(({"cards": list(names), "min": least},
                            sum(1 << i for i, h in enumerate(have_pos) if h >= least),
                            sum(1 << i for i, h in enumerate(have_neg) if h >= least)))

    # A plan is usually named after a build-around card, so among equally exact rules prefer short ones
    # with a legendary or a class card over lists of filler: they survive changes to the rest of the deck.
    cards = {name: view.cards[name] for view in views for name in view.cards}

    def weight(name):
        card = cards[name]
        return 0.02 if card.legendary else 0.04 if "NEUTRAL" not in card.classes else 0.07

    def cost(when):
        if "all" in when:
            return cost(when["all"][0]) + 0.03
        if "min" in when:
            return 0.05 + 0.02 * when["min"]
        return sum(weight(n) for n in when.get("cards", [when.get("card")]))

    def score(option):
        good, bad = count(option[1]), count(option[2])
        return good / total - 3 * bad / (good + bad or 1) - cost(option[0])

    options.sort(key=score, reverse=True)
    # A variant of a known archetype often needs "and without the parent's signature card".
    for when, p, q in options[:12]:
        if not q:
            continue
        inside = Counter(name for i, names in enumerate(other_cards) if q >> i & 1 for name in names)
        for name, _ in inside.most_common(40):
            if plays[name] <= 0.05 * total:
                options.append(({"all": [when, {"not": {"card": name}}]}, p, q & ~bits(other_cards, name)))
    if not options:
        return None
    when, p, q = best = max(options, key=score)
    false_hits = Counter(others[i].archetype for i in range(len(others)) if q >> i & 1)
    return Suggestion(when, count(p), total, false_hits, round(score(best), 3))


def rule_hits(when: dict, view: DeckView) -> bool:
    return match(when, view, {}) is not None
