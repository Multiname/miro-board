# Context properties implementation plan

## Subsequent correction — 2026-11-20

Saved colors now belong to the global application palette (`colors.json`), while text/brush/highlighter defaults remain board-local. The picker opens below the swatches and the palette shrinks when rows are removed. The plan and its 92-test result below describe the initial implementation; see [current verification](../../verification.md).

**Goal:** Replace the right dock and redundant menus with icon-based floating controls, a saved-color palette and HSV picker; persist tool defaults per board.

**Architecture:** Keep PyQt6 and the existing scene/history. BoardDocument owns validated settings, BoardScene snapshots them, BoardView uses them for new objects. PropertyPanel becomes a viewport overlay; colors live in a separate popup component.

**Approved design:** User approved the proposed floating panel, board-local settings and palette, removal of presets and duplicate UI; requested icons wherever practical.

## Tasks
- [x] Add regression tests for board-local defaults, restart/file roundtrip, old documents, invalid settings and isolation.
- [x] Implement settings in model/scene/view; preserve editing while formatting.
- [x] Add palette and HSV/HEX picker, with add and right-click remove; test persistence and interaction.
- [x] Replace property dock with compact icon overlay, clamp position to viewport, expose layers for all objects; remove presets and duplicate UI.
- [x] Update obsolete tests/docs, run unittest suite, render and inspect UI, review changes.

## Review focus
Empty text during formatting; mixed selection; popup focus and dismissal; viewport edges/zoom; old documents and independent board defaults.

## Execution
Implement in the current checkout, preserving existing uncommitted snapping changes. No commits or worktree migration are needed for this request.

## Verification
- `QT_QPA_PLATFORM=offscreen .venv/Scripts/python -m unittest discover`: 92 tests passed.
- `git diff --check`: clean.
- Rendered and inspected text panel, highlighter panel, palette and HSV/HEX picker at 1100×720, with Segoe UI explicitly loaded for the offscreen renderer.
- Independent review found mode switching overwrote destination tool defaults. Added a failing regression test, fixed the lookup, and verified the full suite.
- Existing snapping changes were retained. No commit, merge or publication performed.


## Уточнение от 20 ноября 2026 года: обновление интерфейса

Решения этого плана о меню «Правка», пристыкованных панелях, строке статуса, выпадающем выборе режима штриха и выравнивания заменены компактными плавающими панелями и кнопками. Noto Sans поставляется локально; название хранится отдельно от имени файла. Актуальное поведение: [текущая спецификация](../specs/2026-11-19-local-board-design.md), подробности — [проект обновления](../specs/2026-11-20-miro-ui-design.md). Исходный план выше сохранён как история.
