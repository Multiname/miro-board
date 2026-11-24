"""Build the versioned Windows release executable."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from board_app.version import APP_VERSION, WINDOWS_FILE_VERSION


def _version_resource() -> str:
    version = repr(APP_VERSION)
    numeric = repr(WINDOWS_FILE_VERSION)
    return f'''VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={numeric}, prodvers={numeric},
    mask=0x3f, flags=0x2, OS=0x4, fileType=0x1, subtype=0x0, date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', 'Local Board'),
        StringStruct('FileDescription', 'Local Board'),
        StringStruct('FileVersion', {version}),
        StringStruct('InternalName', 'LocalBoard'),
        StringStruct('OriginalFilename', 'LocalBoard-{APP_VERSION}.exe'),
        StringStruct('ProductName', 'Local Board'),
        StringStruct('ProductVersion', {version})
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)'''


def _build_environment(qt_bin: Path) -> dict[str, str]:
    """Keep unrelated ICU builds on PATH from shadowing Windows/Qt libraries."""
    env = os.environ.copy()
    system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    keep = {os.path.normcase(str(path.resolve())) for path in (qt_bin, system32)}
    clean_path = []
    for entry in env.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        directory = Path(entry)
        try:
            resolved = os.path.normcase(str(directory.resolve()))
            has_icu = (directory / "icuuc.dll").is_file()
        except OSError:
            resolved, has_icu = "", False
        if has_icu and resolved not in keep:
            continue
        clean_path.append(entry)
    env["PATH"] = os.pathsep.join(clean_path)
    return env


def main() -> int:
    if sys.platform != "win32":
        print("Сборку Windows .exe нужно запускать в Windows.", file=sys.stderr)
        return 2

    try:
        from PyQt6.QtCore import QLibraryInfo
    except ImportError:
        print("Не найдены PyQt6 и зависимости сборки. Установите requirements-build.txt.",
              file=sys.stderr)
        return 2

    build_dir = ROOT / "build"
    build_dir.mkdir(exist_ok=True)
    version_file = build_dir / "windows-version-info.txt"
    version_file.write_text(_version_resource(), encoding="utf-8")

    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", f"LocalBoard-{APP_VERSION}",
        "--icon", str(ROOT / "board_app" / "assets" / "pin.png"),
        "--version-file", str(version_file),
        "--add-data", f"{ROOT / 'board_app' / 'assets'};board_app/assets",
    ]

    translations = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
    qt_bin = translations.parent / "bin"
    russian_translation = translations / "qtbase_ru.qm"
    if not russian_translation.is_file():
        print(f"Не найдена русская таблица переводов Qt: {russian_translation}",
              file=sys.stderr)
        return 2
    args.extend(("--add-data", f"{russian_translation};PyQt6/Qt6/translations"))

    args.extend((
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(build_dir / "work"),
        "--specpath", str(build_dir),
        str(ROOT / "main.py"),
    ))
    return subprocess.run(args, cwd=ROOT, env=_build_environment(qt_bin), check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
