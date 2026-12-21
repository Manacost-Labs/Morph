"""Refresh data/cards.json from HearthstoneJSON and report what a patch changed."""
from __future__ import annotations

import json
import re
import urllib.request
from collections import Counter
from pathlib import Path

from .engine import Detector
from .rules import RuleError
from .store import Store, write_text

SOURCE = "https://api.hearthstonejson.com/v1/latest/{}/cards.json"
FABLED_SETS = {"TIME_TRAVEL"}
TYPES = {"MINION", "SPELL", "WEAPON", "LOCATION", "HERO"}


def _clean(text):
    return re.sub(r"\s+", " ", (text or "").replace("[x]", "").replace("\xa0", " "))


def _keywords(card):
    found = {m.lower().replace("_", " ") for m in card.get("mechanics", []) + card.get("referencedTags", [])}
    text = _clean(card.get("text"))
    for part in re.findall(r"<b>(.*?)</b>", text):
        for word in re.split(r"[,.:]", re.sub(r"<.*?>", "", part)):
            word = re.sub(r"\s*(\+?\d+|\{\d\})$", "", word.strip().lower())
            if word:
                found.add(word)
    if "no duplicates" in text.lower():
        found.add("highlander")
    return sorted(found)


def build(en: list[dict], ru: list[dict], also: frozenset[int] = frozenset()) -> dict:
    """`also` keeps non-collectible cards that decks are known to contain."""
    names_ru = {c["dbfId"]: c.get("name", "") for c in ru}
    cards, heroes = [], {}
    for c in en:
        if c.get("type") == "HERO" and c["set"] in ("HERO_SKINS", "CORE", "LEGACY") and not c.get("cost"):
            heroes[str(c["dbfId"])] = c.get("cardClass")
            continue
        # Fabled packages put non-collectible cards into deck codes; their ids end in t<number>.
        packaged = c.get("set") in FABLED_SETS and re.search(r"t\d*$", c["id"])
        if not (c.get("collectible") or packaged or c["dbfId"] in also) or c.get("type") not in TYPES:
            continue
        row = {
            "id": c["dbfId"], "name": c["name"].replace("’", "'"), "ru": names_ru.get(c["dbfId"], ""),
            "cost": c.get("cost", 0), "type": c["type"], "set": c["set"],
            "classes": c.get("classes") or [c.get("cardClass", "NEUTRAL")],
            "keywords": _keywords(c), "races": c.get("races") or ([c["race"]] if c.get("race") else []),
        }
        if c.get("rarity") == "LEGENDARY" or c.get("elite"):
            row["legendary"] = True
        if c.get("spellSchool"):
            row["school"] = c["spellSchool"]
        if c.get("runeCost"):
            row["runes"] = [c["runeCost"].get(k, 0) for k in ("blood", "frost", "unholy")]
        cards.append(row)
    return {"heroes": heroes, "cards": sorted(cards, key=lambda c: c["id"])}


def compare(old: dict, new: dict) -> list[str]:
    before = {c["id"]: c for c in old["cards"]}
    after = {c["id"]: c for c in new["cards"]}
    report = []
    known_sets = {c["set"] for c in old["cards"]}
    for name, n in Counter(after[i]["set"] for i in after.keys() - before.keys()).most_common():
        report.append(f"{n} new cards in set {name}" + ("" if name in known_sets else " (new set, treated as legal)"))
    if before.keys() - after.keys():
        report.append(f"{len(before.keys() - after.keys())} cards disappeared")
    for i in sorted(before.keys() & after.keys()):
        a, b = before[i], after[i]
        changed = [f"{k} {a.get(k)} -> {b.get(k)}" for k in ("name", "cost", "type", "races", "classes") if a.get(k) != b.get(k)]
        if changed:
            report.append(f"{b['name']}: {', '.join(changed)}")
    return report


def save(value: dict, store: Store) -> None:
    """Replace cards.json, but only when every rule still loads with the new cards."""
    body = ",\n".join(json.dumps(c, ensure_ascii=False) for c in value["cards"])
    trial = store.data / "cards.json.new"
    try:
        write_text(trial, f'{{"heroes": {json.dumps(value["heroes"])},\n"cards": [\n{body}\n]}}\n')
        try:
            Detector(store, cards=trial)
        except RuleError as error:
            raise ValueError(f"the new cards break a rule, nothing was changed: {error}") from error
        write_text(store.data / "cards.json", trial.read_text(encoding="utf-8"))
    finally:
        if trial.exists():
            trial.unlink()


def download(locale: str) -> list[dict]:
    request = urllib.request.Request(SOURCE.format(locale), headers={"User-Agent": "Mozilla/5.0 (compatible; Morph/1.0)"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def update(store: Store | None = None, en: Path | None = None, ru: Path | None = None) -> list[str]:
    store = store or Store()
    fetch = [json.loads(p.read_text(encoding="utf-8")) if p else download(loc) for p, loc in ((en, "enUS"), (ru, "ruRU"))]
    old, new = store.read("cards.json"), build(*fetch)
    if len(new["cards"]) < 0.95 * len(old["cards"]):
        raise ValueError(f"only {len(new['cards'])} cards instead of {len(old['cards'])}: the download looks incomplete")
    save(new, store)
    return compare(old, new)
