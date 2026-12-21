"""Build data/cards.json from HearthstoneJSON dumps: build_cards.py <enUS.json> <ruRU.json>"""
import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "cards.json"
FABLED_SETS = {"TIME_TRAVEL"}
TYPES = {"MINION", "SPELL", "WEAPON", "LOCATION", "HERO"}


def clean(text):
    return re.sub(r"\s+", " ", (text or "").replace("[x]", "").replace("\xa0", " "))


def keywords(card):
    found = {m.lower().replace("_", " ") for m in card.get("mechanics", []) + card.get("referencedTags", [])}
    text = clean(card.get("text"))
    for part in re.findall(r"<b>(.*?)</b>", text):
        for word in re.split(r"[,.:]", re.sub(r"<.*?>", "", part)):
            word = re.sub(r"\s*(\+?\d+|\{\d\})$", "", word.strip().lower())
            if word:
                found.add(word)
    if "no duplicates" in text.lower():
        found.add("highlander")
    return sorted(found)


def main(en_path, ru_path):
    en = json.loads(Path(en_path).read_text(encoding="utf-8"))
    ru = {c["dbfId"]: c["name"] for c in json.loads(Path(ru_path).read_text(encoding="utf-8"))}
    cards, heroes = [], {}
    for c in en:
        if c.get("type") == "HERO" and c["set"] in ("HERO_SKINS", "CORE", "LEGACY") and not c.get("cost"):
            heroes[c["dbfId"]] = c.get("cardClass")
            continue
        # Fabled packages put non-collectible cards into deck codes; their ids end in t<number>.
        packaged = c.get("set") in FABLED_SETS and re.search(r"t\d*$", c["id"])
        if not (c.get("collectible") or packaged) or c.get("type") not in TYPES:
            continue
        runes = c.get("runeCost") or {}
        row = {
            "id": c["dbfId"], "name": c["name"].replace("’", "'"), "ru": ru.get(c["dbfId"], ""),
            "cost": c.get("cost", 0), "type": c["type"], "set": c["set"],
            "classes": c.get("classes") or [c.get("cardClass", "NEUTRAL")],
            "keywords": keywords(c), "races": c.get("races") or ([c["race"]] if c.get("race") else []),
        }
        if c.get("spellSchool"):
            row["school"] = c["spellSchool"]
        if runes:
            row["runes"] = [runes.get(k, 0) for k in ("blood", "frost", "unholy")]
        cards.append(row)
    cards.sort(key=lambda c: c["id"])
    body = ",\n".join(json.dumps(c, ensure_ascii=False) for c in cards)
    OUT.write_text(f'{{"heroes": {json.dumps(heroes)},\n"cards": [\n{body}\n]}}\n', encoding="utf-8")
    print(len(cards), "cards,", len(heroes), "heroes")


main(*sys.argv[1:3])
