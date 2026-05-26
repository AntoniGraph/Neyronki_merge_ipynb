#!/usr/bin/env python3
"""
main.py — оркестратор пайплайна:
  1) merge_ipynb.py  — распаковывает zip из input/, собирает output/<zip>/<студент>/
  2) build_students.py — перецелочивает в Students/<студент>/<zip>/

Запуск:
  python3 main.py            # обычный прогон
  python3 main.py --clean    # полная очистка output/ и Students/ перед сборкой
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
STEPS = ["merge_ipynb.py", "build_students.py"]


def run_step(name: str, extra_args: list[str]) -> int:
    script = SCRIPT_DIR / name
    if not script.exists():
        print(f"✗ Скрипт не найден: {script}", file=sys.stderr)
        return 1
    print(f"\n{'=' * 70}")
    print(f"▶ {name} {' '.join(extra_args)}".rstrip())
    print(f"{'=' * 70}")
    t0 = time.monotonic()
    try:
        result = subprocess.run([sys.executable, str(script), *extra_args])
    except KeyboardInterrupt:
        print(f"\n✗ {name} прерван пользователем", file=sys.stderr)
        return 130
    dt = time.monotonic() - t0
    if result.returncode != 0:
        print(f"\n✗ {name} завершился с кодом {result.returncode} за {dt:.1f}с", file=sys.stderr)
        return result.returncode
    print(f"\n✓ {name} завершён за {dt:.1f}с")
    return 0


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--clean", action="store_true", help="Очистить output/ и Students/ перед прогоном")
    args = parser.parse_args()

    extra = ["--clean"] if args.clean else []

    total_start = time.monotonic()
    for step in STEPS:
        rc = run_step(step, extra)
        if rc != 0:
            print(f"\n✗ Пайплайн остановлен на шаге {step}", file=sys.stderr)
            return rc

    total_dt = time.monotonic() - total_start
    print(f"\n{'=' * 70}")
    print(f"✓ Пайплайн завершён за {total_dt:.1f}с")
    print(f"  output/   → {SCRIPT_DIR / 'output'}")
    print(f"  Students/ → {SCRIPT_DIR / 'Students'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
