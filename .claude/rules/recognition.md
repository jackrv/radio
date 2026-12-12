---
paths:
  - "shared/analyzer.py"
  - "shared/callsigns.py"
  - "shared/command_completion.py"
  - "shared/correction.py"
  - "shared/dictionary_blocks.py"
  - "shared/phrase_patterns.py"
  - "shared/pipeline.py"
  - "shared/recognition.py"
  - "shared/template_text.py"
  - "shared/text_analysis.py"
  - "shared/text_metrics.py"
  - "shared/transcript_format.py"
  - "shared/vad.py"
  - "shared/whisper_result.py"
  - "server/transcriber.py"
  - "server/event_processor.py"
  - "config.py"
  - "shared/suggestions.py"
  - "shared/word_*.py"
  - "shared/archive_learning.py"
  - "shared/noise_candidates.py"
  - "lab/**"
  - "shared/lab_*.py"
  - "shared/error_analysis.py"
  - "shared/experiments.py"
  - "s*/dictionary_*.py"
  - "shared/alias_candidates.py"
  - "shared/training_set.py"
  - "shared/text_*.py"
  - "shared/daily_codes.py"
  - "server/transcriber_factory.py"
  - "shared/model_exclusion.py"
---

# Розпізнавання й експерименти

Загальні правила — в [AGENTS.md](../../AGENTS.md); тут правила теми.

- Пріоритет: «без правок» → пропущене мовлення → WER; окремо перевіряйте
  хибний текст на noise/room. Raw зберігайте незмінним.
- Без beam_size та заміни чисел «найближчим дозволеним». Словникові блоки й
  підтверджені номери — лише за [погодженими умовами](../../docs/reports/2026-11-21-dictionary-blocks.md).
- Не вмикайте енергетичний відсів чи заміну «прийом + слово» → «прийнято, прийом» (R1–R3 псували текст tiny).
- Основна модель — донавчена tiny v5 (`config.TINY_MODEL_DIR`, faster-whisper CPU, [v5](../../docs/reports/2026-12-11-tiny-v5.md));
  large-v3 — лише в лабораторії.
  Нову модель ставити лише після порівняння з чинною на тих самих записах, тишу — окремо.
  Нове навчання/важкі прогони самостійно не запускати; optimizer resume відсутній.
  Наступні моделі — лише на лінійному архіві; сигнали рації (`radio_signal`) у навчання не йдуть.
- MLX (навчання, large-v3) — лише на Mac, один прогін за раз; паузи між довгими тестами.
- Holdout не навчає правила/ваги; рецепт обирайте за validation, не відкритим test.
  Порівнюйте на однакових записах через lab.analysis compare.
- Readonly аналіз без зупинки: `.venv/bin/python -m lab.analysis summary`;
  errors/conditions/callsigns/records/checks/runs/compare/queue — [довідка](../../docs/lab.md).
  Архів: RecordingStore(config.RECORDINGS_DIR); API аналізу: shared/error_analysis.py.
  Текстові зміни: lab/text_replay; ASR: lab/asr_lab.
- Правильний еталон не змінюють заради універсального правила.

Де що: [розпізнавання](../../docs/recognition.md), [лабораторія](../../docs/lab.md),
[навчання](../../docs/learning.md), [словники](../../docs/dictionaries.md);
ідеї — розділ «Розпізнавання» у [ideas.md](../../docs/ideas.md).
