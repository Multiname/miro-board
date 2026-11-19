# Task 5 — Main window and settings

Implemented on feature/local-board, starting from aa6ee5e.

- MainWindow(data_dir: Path | None = None) exposes view, data_dir and current_path. Presets use data_dir / "presets.json". When no directory is injected the window uses QStandardPaths.AppLocalDataLocation. The shared application entry point initializes Qt metadata before constructing the window.
- File actions new_action, open_action, save_action and save_as_action emit new_requested, open_requested, save_requested and save_as_requested respectively. Task 6 can connect these signals to file lifecycle methods. The window initializes a blank board/title and has no special closeEvent at this stage.
- Action callbacks undo_action and redo_action use BoardView.undo/redo and stay enabled so an active text editor works on an otherwise empty history. The canvas handles Delete and text shortcut priority. Layer actions are enabled with selection.
- The scrolling property dock shows text and stroke controls for the selected types, or drawing defaults for the active drawing tool. Mixed numeric/combo/color/checkbox values use a special label, placeholder or partial check state. Signal blockers prevent selection refresh from recording commands. A chosen brush preset formats selected strokes in Select mode, or switches to its own drawing tool and sets defaults otherwise. Selecting a stroke with uniform brush properties also allows saving a preset.
- Presets persist atomically with QSaveFile. Unsupported fields, modes, colors, widths and invalid or duplicate names are rejected. Saving an existing name replaces the entry. Load errors appear in the status bar, and save/import errors appear in dialogs.
- The three canvas toggles are independent and synchronized between the dock and View menu. The status bar shows selection count and zoom. The existing middle-button pan and cursor zoom remain available with scrollbars hidden on the canvas.

## Verification

- RED: QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest tests.test_window ran 8 tests and failed with 8 ModuleNotFoundError errors for board_app.window, before window/preset/entrypoint implementation.
- GREEN: the same command passed all initial 8 tests. Two follow-up tests also passed, covering direct editor-aware Undo/Redo actions and matching-preset history behavior. QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover passed 50 tests.
- Reviewed an offscreen 920×640 grab of the mixed-selection window. Qt's offscreen platform needed Segoe UI registered explicitly for the inspection command. The final layout had no horizontal clipping, and the properties dock scrolls vertically when both formatting groups are visible.

The review grab is stored at C:/Users/MineF/.codex/visualizations/2026/11/19/01a1f37b-98d8-7300-bb04-9af31f236162/local-board-window-review.png.

Lifecycle tests can use the four file actions listed above, trigger undo_action/redo_action, and read the selection_status and zoom_status labels. The other public action attributes are import_action, tool_actions (mapping tool key to action), front_action, back_action, grid_action, grid_snap_action and object_snap_action. Formatting controls live on window.properties as color, font_size, alignment, bold, italic, underline, width, mode, presets, apply_preset and save_preset. Programmatic color then goes through properties.set_color(hex_string).

## Review round 1

Named brush presets now apply only stroke properties, including when selected strokes and text share a selection. The shared color picker still colors both supported types. The view compares the original and styled document before pushing a command, so an unchanged style preserves the redo branch.

- RED: QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest tests.test_window ran 11 tests with 2 failures. A brush preset recolored the selected text and applying a matching preset after undo cleared the redo branch.
- GREEN: tests.test_window and tests.test_canvas ran 35 tests with OK. .venv/Scripts/python.exe -m unittest discover ran 51 tests with OK. git diff --cached --check passed.
- The property spin boxes retain three decimals of display precision. Imported positive widths below 0.0005 still round to the mixed-value sentinel.
