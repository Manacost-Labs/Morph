"""Rule format and evaluation. See docs/rules.md for the reference."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .cards import CardDB, DeckView

SELECTORS = {"keyword", "race", "type", "school", "class", "min_cost", "max_cost"}
OPS = {"card", "cards", "group", "sideboard", "count", "runes", "duplicates", "size", "avg_cost", "foreign_classes", "all", "any", "not"}
RUNES = ("blood", "frost", "unholy")


class RuleError(ValueError):
    pass


def _in_range(value, spec) -> bool:
    return spec.get("min", float("-inf")) <= value <= spec.get("max", float("inf"))


def _selected(card, s: dict) -> bool:
    return (
        ("keyword" not in s or s["keyword"] in card.keywords)
        and ("race" not in s or s["race"] in card.races or "ALL" in card.races)
        and ("type" not in s or s["type"] == card.type)
        and ("school" not in s or s["school"] == card.school)
        and ("class" not in s or s["class"] in card.classes)
        and card.cost >= s.get("min_cost", 0)
        and card.cost <= s.get("max_cost", 10**9)
    )


def match(cond: dict, view: DeckView, groups: dict) -> list[str] | None:
    """Return the cards that satisfied the condition, or None when it does not hold."""
    if "all" in cond:
        found: list[str] = []
        for part in cond["all"]:
            hit = match(part, view, groups)
            if hit is None:
                return None
            found += hit
        return found
    if "any" in cond:
        return next((h for h in (match(p, view, groups) for p in cond["any"]) if h is not None), None)
    if "not" in cond:
        return [] if match(cond["not"], view, groups) is None else None
    if "card" in cond:
        return [cond["card"]] if cond["card"] in view.cards else None
    if "sideboard" in cond:
        return [cond["sideboard"]] if cond["sideboard"] in view.sideboard else None
    if "cards" in cond or "group" in cond:
        names = cond["cards"] if "cards" in cond else groups[cond["group"]]
        hit = [n for n in names if n in view.cards]
        spec = cond if "min" in cond or "max" in cond else {"min": len(names)}
        return hit if _in_range(len(hit), spec) else None
    if "count" in cond:
        hit = [n for n, c in view.cards.items() if _selected(c, cond["count"])]
        total = sum(view.copies[n] for n in hit) if cond.get("copies") else len(hit)
        return hit if _in_range(total, cond) else None
    if "runes" in cond:
        have = dict(zip(RUNES, view.runes))
        return [] if all(have[k] == v for k, v in cond["runes"].items()) else None
    if "duplicates" in cond:
        return [] if _in_range(sum(n > 1 for n in view.copies.values()), cond["duplicates"]) else None
    if "size" in cond:
        return [] if _in_range(sum(view.copies.values()) + len(view.unknown), cond["size"]) else None
    if "avg_cost" in cond:
        total = sum(view.copies.values())
        mean = sum(view.cards[n].cost * k for n, k in view.copies.items()) / max(1, total)
        return [] if _in_range(mean, cond["avg_cost"]) else None
    if "foreign_classes" in cond:
        own = {view.hero_class, "NEUTRAL"}
        foreign = {c.classes[0] for c in view.cards.values() if len(c.classes) == 1} - own
        return [] if _in_range(len(foreign), cond["foreign_classes"]) else None
    raise RuleError(f"unknown condition: {cond}")


def _need_range(where, spec):
    if not isinstance(spec, dict) or not ({"min", "max"} & set(spec)):
        raise RuleError(f"{where}: needs min and/or max")


def validate(cond, db: CardDB, groups: dict, where: str) -> None:
    if not isinstance(cond, dict):
        raise RuleError(f"{where}: condition must be an object")
    ops = OPS & set(cond)
    if len(ops) != 1:
        raise RuleError(f"{where}: expected exactly one condition type, got {sorted(cond)}")
    op = ops.pop()
    extra = set(cond) - {op} - {"cards": {"min", "max"}, "group": {"min", "max"}, "count": {"min", "max", "copies"}}.get(op, set())
    if extra:
        raise RuleError(f"{where}: unexpected fields {sorted(extra)}")
    value = cond[op]
    if op in ("all", "any"):
        if not isinstance(value, list) or not value:
            raise RuleError(f"{where}: {op} needs a non-empty list")
        for i, part in enumerate(value):
            validate(part, db, groups, f"{where}.{op}[{i}]")
    elif op == "not":
        validate(value, db, groups, f"{where}.not")
    elif op in ("card", "sideboard", "cards"):
        for name in value if op == "cards" else [value]:
            if name not in db.names:
                raise RuleError(f"{where}: unknown card {name!r}")
    elif op == "group" and value not in groups:
        raise RuleError(f"{where}: unknown group {value!r}")
    elif op == "count":
        if not isinstance(value, dict) or not value or set(value) - SELECTORS:
            raise RuleError(f"{where}: bad selector {value}")
        _need_range(where, cond)
    elif op == "runes" and set(value) - set(RUNES):
        raise RuleError(f"{where}: bad runes {value}")
    elif op in ("duplicates", "size", "avg_cost", "foreign_classes"):
        _need_range(where, value)


@dataclass(frozen=True)
class Rule:
    id: str
    archetype: str
    when: dict
    note: str = ""


class RuleSet:
    """Ordered rules for one class in one format. The first match wins."""

    def __init__(self, path: Path, db: CardDB):
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.hero_class, self.format = raw["class"], raw["format"]
        self.groups = raw.get("groups", {})
        for name, cards in self.groups.items():
            validate({"cards": cards}, db, {}, f"{path.name}: group {name}")
        self.rules = [Rule(r["id"], r["archetype"], r["when"], r.get("note", "")) for r in raw["rules"]]
        ids = [r.id for r in self.rules]
        if len(ids) != len(set(ids)):
            raise RuleError(f"{path.name}: duplicate rule ids")
        for rule in self.rules:
            validate(rule.when, db, self.groups, f"{path.name}: {rule.id}")

    def matches(self, view: DeckView):
        for rule in self.rules:
            hit = match(rule.when, view, self.groups)
            if hit is not None:
                yield rule, list(dict.fromkeys(hit))
