<div align="center">
  <img src="assets/icon.svg" width="88" height="88" alt="">
  <h1>Morph</h1>
  <p><strong>Определяет архетип колоды Hearthstone по её коду</strong></p>
</div>

Morph получает код колоды и отвечает, что это за архетип, как он называется по-русски, по каким картам он узнан и насколько ответу можно верить. Работает локально: без внешних сервисов и без зависимостей, нужен только Python 3.9+.

Сейчас поддерживается **Стандарт**, все 11 классов. Вольный формат пока не размечен.

## Быстрый старт

```bash
git clone https://github.com/Manacost-Labs/Morph.git
cd Morph
python3 -m archetype_engine 'AAECAea5AwSongbDgweD2gfziQgN4fgF0J4G3v8G/oMHqocHtpcHzpsHm7AHlb8Ht+EH1+kHvoEI+4kIAAA='
```

```json
{
  "archetype": "Void C'Thun DH",
  "archetype_ru": "К'Тун Охотник на демонов Бездны",
  "hero_class": "DEMONHUNTER",
  "format": "standard",
  "source": "rule",
  "confidence": "high",
  "needs_review": false,
  "rule": "dh-void-cthun",
  "evidence": [
    "C'Thun, Eye of the Empire",
    "Irida Sinseeker"
  ],
  "similarity": 1.0,
  "alternatives": [
    "C'Thun DH",
    "Void DH"
  ],
  "unknown_cards": [],
  "outdated_cards": []
}
```

Из Python:

```python
from archetype_engine import Detector

detector = Detector()          # загрузите один раз и используйте повторно
result = detector.detect(code)
print(result.archetype_ru, result.confidence)
```

## Как это работает

```mermaid
flowchart LR
    A[Код колоды] --> B{Все карты<br/>в Стандарте?}
    B -- нет --> O[outdated]
    B -- да --> C{Подошло<br/>правило?}
    C -- да --> D[Название<br/>и уверенность]
    C -- нет --> E{Есть похожая<br/>известная колода?}
    E -- да --> F[similar]
    E -- нет --> G[unknown]
```

1. **Правила.** Для каждого класса есть упорядоченный список условий: ключевые карты, пакеты карт, механики, руны. Срабатывает первое подошедшее.
2. **Уверенность.** Движок сравнивает колоду с известными колодами того же архетипа. Чем меньше общих карт, тем ниже уверенность.
3. **Запасной путь.** Если правило не нашлось, ищется очень похожая известная колода. Нет и её — ответ `unknown`, а не догадка.

### Что в ответе

| Поле | Значение |
|---|---|
| `archetype`, `archetype_ru` | английское и русское название, `null`, если архетип не определён |
| `source` | `rule`, `similar`, `unknown` или `outdated` (в колоде есть карты не из Стандарта) |
| `confidence` | `high`, `medium`, `low` или `none` |
| `needs_review` | `true`, если колоду стоит посмотреть человеку |
| `evidence` | карты, по которым сработало правило |
| `similarity` | доля общих карт с ближайшей известной колодой |
| `alternatives` | другие подходящие архетипы |
| `outdated_cards`, `unknown_cards` | карты не из Стандарта и карты, которых нет в базе |

## Точность

Доля ответов, совпавших с разметкой. Правила по контрольным колодам не подбирались.

| Контрольные колоды | Верно | С учётом числа игр |
|---|---|---|
| Популярные архетипы, декабрь 2026 (661 колода) | **98,9%** | 99,7% |
| Редкие архетипы (109 колод) | **69,7%** | 74,1% |

На редких архетипах движок ошибается заметно чаще: для многих известна всего пара колод. Поэтому смотрите на `confidence`. На тех же 109 колодах она разделяет ответы так:

| Уверенность | Колод | Верно |
|---|---|---|
| `high` | 53 | 89% |
| `medium` | 25 | 76% |
| `low`, нужна проверка | 21 | 48% |
| `none`, ответа нет | 10 | — |

## Структура

| Путь | Что внутри |
|---|---|
| [`archetype_engine/`](archetype_engine) | движок: разбор кода, карты, правила, определение |
| [`data/rules/standard/`](data/rules/standard) | правила, по файлу на класс |
| [`data/names/standard.json`](data/names/standard.json) | русские названия |
| [`data/decks/`](data/decks) | размеченные колоды для правил и сравнения |
| [`data/holdout/`](data/holdout) | контрольные колоды: правила по ним не подбирать |
| [`data/formats.json`](data/formats.json) | какие наборы ушли из Стандарта |
| [`tools/`](tools) | оценка точности, разбор колод, поиск новых архетипов |
| [`docs/rules.md`](docs/rules.md) | формат правил и как их менять |

## Разработка

```bash
python3 -m unittest                                      # тесты и порог точности
python3 tools/evaluate.py --full                         # точность по классам
python3 tools/evaluate.py --class ROGUE --errors 5       # разбор ошибок класса
python3 tools/inspect_decks.py ROGUE "Mill Rogue"        # чем архетип отличается от других
python3 tools/find_new.py decks.txt                      # группы колод, для которых нет правила
```

Правила — обычный JSON, программировать не нужно:

```json
{
  "id": "priest-thief",
  "archetype": "Thief Priest",
  "when": {"card": "Azalina Soulsever"},
  "note": "Азалина задаёт план колоды"
}
```

Все условия и порядок обновления после выхода дополнения описаны в [docs/rules.md](docs/rules.md).

## Источники данных

- Карты: [HearthstoneJSON](https://hearthstonejson.com).
- Английские названия архетипов и разметка колод: публичная статистика [HSGuru](https://www.hsguru.com). Правила написаны заново по этим колодам, код HSGuru не использован.
- Русские названия: [Manacost](https://hs-manacost.ru).

Hearthstone — товарный знак Blizzard Entertainment. Проект не связан с Blizzard.
