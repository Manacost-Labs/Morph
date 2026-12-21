"""python3 -m archetype_engine <deck code> [...]"""
import json
import sys

from .deckcode import DeckCodeError
from .engine import Detector

if len(sys.argv) < 2:
    sys.exit(__doc__)
detector = Detector()
for code in sys.argv[1:]:
    try:
        print(json.dumps(detector.detect(code).to_dict(), ensure_ascii=False, indent=2))
    except DeckCodeError as error:
        sys.exit(f"{code}: {error}")
