<div align="center">
  <img src="assets/icon.svg" width="88" height="88" alt="">
  <h1>Morph</h1>
  <p><strong>Определяет архетип колоды Hearthstone по её коду</strong></p>
</div>

Morph получает код колоды и отвечает, что это за архетип, как он называется по-русски, по каким картам он узнан и насколько ответу можно верить. Работает локально: без внешних сервисов и без зависимостей, нужен только Python 3.9+. Новые архетипы Morph замечает сам и предлагает для них правила, человеку остаётся дать имя.

Сейчас поддерживается **Стандарт**, все 11 классов. Вольный формат пока не размечен.

## Быстрый старт

```bash
git clone https://github.com/Manacost-Labs/Morph.git
cd Morph
python3 -m archetype_engine detect 'AAECAea5AwSongbDgweD2gfziQgN4fgF0J4G3v8G/oMHqocHtpcHzpsHm7AHlb8Ht+EH1+kHvoEI+4kIAAA='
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
  "foreign_cards": [],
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

Как HTTP-сервис:

```bash
python3 -m archetype_engine serve --port 8090 --queue queue.jsonl
curl -G http://127.0.0.1:8090/detect --data-urlencode "code=$CODE"
curl http://127.0.0.1:8090/detect -d '{"codes": ["...", "..."]}'     # до 100 колод
curl http://127.0.0.1:8090/health
```

## Docker

```bash
docker compose up -d --build                             # сервис на http://127.0.0.1:8090
curl http://127.0.0.1:8090/health
```

Другой порт: `MORPH_PORT=9000 docker compose up -d`. Сервис открыт только для этой машины, авторизации в нём нет: наружу выпускайте его через свой прокси.

Очередь и выученные архетипы лежат в томе `state` и переживают пересборку. Цикл обучения работает прямо в контейнере:

```bash
docker compose exec morph python -m archetype_engine discover /state/queue.jsonl
docker compose exec morph python -m archetype_engine accept 1 --name "Chef Druid" --ru "Шеф Друид"
```

Карты и правила входят в образ. После патча выполните `update-cards` в папке проекта и пересоберите образ.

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
2. **Уверенность.** Движок сравнивает колоду с известными колодами того же архетипа: сколько общих карт и сколько таких, которых этот архетип никогда не играет.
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
| `foreign_cards` | карты, нетипичные для этого архетипа |
| `alternatives` | другие подходящие архетипы |
| `outdated_cards`, `unknown_cards` | карты не из Стандарта и карты, которых нет в базе |

## Новые патчи и архетипы

```bash
python3 -m archetype_engine update-cards               # обновить карты и увидеть изменения
python3 -m archetype_engine check --decks fresh.txt    # что устарело после патча
python3 -m archetype_engine discover queue.jsonl       # какие новые архетипы появились
python3 -m archetype_engine accept 1 --name "Chef Druid" --ru "Шеф Друид"
```

`discover` собирает сомнительные колоды в группы и составляет черновик правила для каждой. `accept` сначала проверяет, что новое правило не портит известные колоды, и только потом сохраняет. Сервис подхватывает изменения без перезапуска. Подробнее — в [docs/architecture.md](docs/architecture.md).

## Точность

Доля ответов, совпавших с разметкой. Правила по контрольным колодам не подбирались.

| Контрольные колоды | Верно | С учётом числа игр |
|---|---|---|
| Популярные колоды с ладдера, 661 | **99,7%** | 99,9% |
| Редкие архетипы, 109 | **88,1%** | 89,6% |
| Колоды стримеров, октябрь–декабрь 2026, 259 | **86,9%** | 88,9% |

Колоды стримеров — самая трудная проверка: много экспериментов, и ни одна не похожа на обучающие. На необычных колодах ориентируйтесь именно на неё и смотрите на `confidence`:

| Уверенность | Популярные | Редкие | Стримеры |
|---|---|---|---|
| `high` | 590 из 592 | 48 из 50 | 27 из 27 |
| `medium` | 57 из 57 | 20 из 24 | 135 из 156 |
| `low`, нужна проверка | 12 из 12 | 28 из 34 | 63 из 76 |

Названия приведены к нынешним: например, `BUU Egg DK` теперь называется `Egg DK`. Список замен — в [`data/renames.json`](data/renames.json).

**Адаптивность.** Каждый из 63 архетипов по очереди стирался из памяти, и его колоды приходили как новые:

| Проверка | Результат |
|---|---|
| Движок сам признал, что не уверен | 76% колод |
| Архетип замечен и предложен человеку | 89% архетипов |
| Верно названы колоды, которых система не видела, после подтверждения | 69% в среднем, 78% у замеченных |
| Чужие колоды, названные новым именем по ошибке | 0,4% |

Хуже всего замечаются близкие варианты, которые отличаются от известного архетипа парой карт.

## Структура

| Путь | Что внутри |
|---|---|
| [`archetype_engine/`](archetype_engine) | движок, обучение, сервис и команды |
| [`data/rules/standard/`](data/rules/standard) | правила, по файлу на класс |
| [`data/names/standard.json`](data/names/standard.json) | русские названия |
| [`data/decks/`](data/decks) | размеченные колоды для правил и сравнения |
| [`data/holdout/`](data/holdout) | контрольные колоды: правила по ним не подбирать |
| [`data/formats.json`](data/formats.json) | какие наборы ушли из Стандарта |
| [`data/renames.json`](data/renames.json) | прежние названия архетипов и чем они заменены |
| [`tools/`](tools) | оценка точности и адаптивности, разбор колод, проверка Docker |
| `data/learned.json` | архетипы, подтверждённые через `accept`; появляется после первого. Другое место задаёт `MORPH_STATE` |
| [`docs/architecture.md`](docs/architecture.md) | устройство системы и цикл обучения |
| [`docs/rules.md`](docs/rules.md) | формат правил и как их менять |

## Разработка

```bash
python3 -m unittest                                      # тесты и порог точности
python3 tools/evaluate.py --full                         # точность по классам
python3 tools/evaluate.py --class ROGUE --errors 5       # разбор ошибок класса
python3 tools/inspect_decks.py ROGUE "Mill Rogue"        # чем архетип отличается от других
python3 tools/benchmark_adaptation.py                    # экзамен на новых архетипах
python3 tools/import_decks.py new.jsonl --out data/decks/new.jsonl   # добавить размеченные колоды
tools/docker_smoke.sh                                    # полная проверка контейнера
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
