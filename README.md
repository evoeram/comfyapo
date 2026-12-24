# ComfyAPO

Node-редактор для **Equalizer APO** в стиле Sigma Studio, работающий внутри
ComfyUI. Фронтенд написан с нуля (vanilla JS + Canvas, без litegraph),
бекенд — custom node pack, который компилирует граф в `config.txt`
Equalizer APO и считает АЧХ по каналам.

## Запуск

**Standalone (без torch и без ComfyUI):**
```
python C:\dev\ComfyUI\custom_nodes\comfy-apo\standalone.py
```
Редактор: **http://127.0.0.1:8189/comfyapo**

**Внутри ComfyUI** (порт 8188):
```
cd C:\dev\ComfyUI
python main.py --cpu
```
Редактор: **http://127.0.0.1:8188/comfyapo**

## Интерфейс

```
+--------------------------------------------------------------+
| toolbar: New/Open/Save · config.txt · Install · Analyze      |
+----------+--------------------------------------+------------+
| палитра  |  канвас графа (панорама/зум)         | инспектор  |
| фильтров |  блоки с поканальными пинами L R C.. | свойств    |
+----------+--------------------------------------+------------+
| АЧХ по каналам (20 Гц … 20 кГц)                               |
+--------------------------------------------------------------+
```

- **Пины = каналы.** Провод соединяет конкретный канал выхода с каналом входа
  (как в Sigma Studio). Цвет провода = цвет канала.
- Фильтры — in-place: каналы, зашедшие во вход, появляются на выходе.
  Поле *Channels* ограничивает, к каким каналам применяется фильтр
  (строка `Channel:` в конфиге).
- **Copy / Mixer** — маршрутизация и микширование: `L=L+R`, `LFE=0.5*L+0.5*R`.
- **Device In** — строка `Device:` и набор каналов (Stereo … 7.1.4, Custom).
- **Analyze** — АЧХ каждой цепочки до Device Out (biquad-математика 1:1 с
  `BiQuad.cpp` APO, Butterworth-каскады для Order, GraphicEQ-интерполяция).

## Граф ↔ config.txt (round-trip)

- **Install ▶** пишет конфиг в цель из поля *target*
  (по умолчанию `C:\Program Files\EqualizerAPO\config\ComfyAPO\config.txt`,
  с бэкапом при перезаписи). Чтобы APO его подхватил, добавь в основной
  `config.txt` строку `Include: ComfyAPO/config.txt`.
  Запись в `C:\Program Files` требует прав администратора.
- **Import ◀** читает любой `config.txt` обратно в граф: парсятся
  `Device/Channel/Filter (PK LP LPQ HP HPQ BP LS LSC HS HSC NO AP, Order, «LP 24dB»)/
  Copy/Delay/Convolution/GraphicEQ/Include/Stage/LinkwitzTransform`.
  Незнакомые команды (LoudnessCorrection, IIR, VST…) сохраняются как
  Comment-узлы с исходной строкой — при повторном экспорте ничего не теряется.

## Поддерживаемые узлы

| Узел | Строка в config.txt |
|---|---|
| Device In | `Device: ...` |
| Copy / Mixer | `Copy: L=L+R ...` |
| Preamp | `Preamp: -3 dB` |
| Peaking / Low-pass / High-pass / Low shelf / High shelf / Band-pass / Notch / All-pass | `Filter: ON PK/LP/HP/LS/HS/BP/NO/AP ...` (с `Order` для Баттерворта) |
| Linkwitz transform | `LinkwitzTransform: f0 ... Q0 ... fp ... Qp ...` |
| Graphic EQ | `GraphicEQ: 20 0; 1000 3; ...` |
| Delay | `Delay: 2.5 ms` |
| Convolution | `Convolution: IR.wav` |
| Include / Stage / Comment | `Include:` / `Stage:` / `# ...` |

## Файлы

```
custom_nodes/comfy-apo/
  __init__.py     — роуты aiohttp (/comfyapo, /api/apo/*) + ComfyUI-нод
  apo/filters.py  — определения фильтров (общие для фронта и бека)
  apo/biquad.py   — расчёт коэффициентов и АЧХ (по BiQuad.cpp APO)
  apo/graph.py    — валидация, топологическая сортировка
  apo/compiler.py — граф → config.txt, повканальный анализ
  apo/parser.py   — config.txt → граф (Import, round-trip)
  apo/routes.py   — HTTP API (/comfyapo, /api/apo/*)
  web/            — фронтенд (index.html, app.js, ui.js, apo.css)
  graphs/         — сохранённые графы (JSON)
  standalone.py   — запуск без ComfyUI (только aiohttp + numpy)
```
