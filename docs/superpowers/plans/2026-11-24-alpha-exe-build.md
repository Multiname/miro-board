# Windows 1.0.0-alpha Executable Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Build a Windows one-file executable for Local Board labeled `1.0.0-alpha`.

**Architecture:** Keep the app version in a small Python module. A Windows build script reads it, creates PyInstaller version metadata, packages the app entry point and bundled assets, and names the executable from the same value.

**Tech Stack:** Python 3.11+, PyQt6, PyInstaller, PowerShell.

**Spec:** `docs/superpowers/specs/2026-11-24-alpha-exe-build-design.md`

## Global Constraints

- The application is Windows-only for this packaged artifact.
- The existing source launch path remains supported.
- The artifact is a PyInstaller `onefile` executable named with version `1.0.0-alpha`.
- No installer or automatic update mechanism is included.

## Review Focus

- Running the build script outside Windows must fail with a clear message.
- The executable must include `board_app/assets`, including fonts and the application icon.
- The build must fail clearly if the required `qtbase_ru.qm` translation file is missing.
- Build-time PATH entries with unrelated `icuuc.dll` must not be bundled in place of Qt's/system ICU dependencies.
- PyInstaller's Windows version resource must include the literal product version `1.0.0-alpha`.
- The version resource must set Windows' prerelease flag for the alpha build.
- The source launcher and ordinary Python app startup must remain unchanged.
- Build documentation must distinguish a successful bundle build from an interactive UI check.

---

### Task 1: Versioned Windows packaging

**Files:**
- Create: `board_app/version.py`
- Create: `tools/build_windows.py`
- Create: `requirements-build.txt`
- Modify: `.gitignore`
- Modify: `README.md`
- Modify: `docs/superpowers/specs/2026-11-19-local-board-design.md`
- Modify: `docs/verification.md`
- Test: no automated tests requested; verify the produced executable and its embedded version metadata as part of the requested build.

**Interfaces:**
- `board_app/version.py` exports `APP_VERSION = "1.0.0-alpha"` and the Windows numeric file version `(1, 0, 0, 0)`.
- `tools/build_windows.py` is run with the project interpreter as `python tools/build_windows.py`; it creates `dist/LocalBoard-1.0.0-alpha.exe`.
- `requirements-build.txt` includes runtime requirements and pins the PyInstaller major range used by the build script.
- Pillow is an explicit build dependency so PyInstaller can convert the bundled PNG icon to a Windows icon.

- [x] Add the single source of truth for the app and Windows numeric versions.
- [x] Add a Windows-only builder that emits PyInstaller `onefile` output, includes `board_app/assets`, and generates a Windows version resource whose `ProductVersion` is `1.0.0-alpha`.
- [x] Add build dependencies separately from runtime dependencies and document install/build/run commands in README.
- [x] Update the current design spec to describe the packaged option and version identity without changing application behavior.
- [x] Install the packaging dependency if available, run the builder, and record the exact command, result, artifact path, and any smoke-check limits in the current verification entry.
- [x] Inspect the built executable's file version metadata and check the final diff for whitespace errors.

## Уточнение от 25 ноября 2026 года

Текущая версия Windows-сборки — `1.0.0-beta`. Актуальное имя EXE и порядок сборки указаны в [спецификации](../specs/2026-11-19-local-board-design.md#проверка).
