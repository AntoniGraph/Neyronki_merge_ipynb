#!/usr/bin/env python3
"""
build_students.py — переcборка output/ в Students/ с группировкой по имени студента.

output/<zip_name>/<Имя Фамилия_NUMBER>/<file>.ipynb
            ↓
Students/<Имя Фамилия>/<zip_name>/<file>.ipynb

Запуск:
  python3 build_students.py             # ./output → ./Students
  python3 build_students.py --clean     # удалить Students перед сборкой
  python3 build_students.py --input <dir> --output <dir>
"""

import argparse
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
NAME_ID_RE = re.compile(r"^(.+?)_(\d+)$")


def extract_name(student_dir_name: str):
    """'Аглая Добрянских_38988' → ('Аглая Добрянских', '38988'). Если не подходит — возвращает имя как есть, ''."""
    m = NAME_ID_RE.match(student_dir_name)
    if m:
        return m.group(1), m.group(2)
    return student_dir_name, ""


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--input", default=str(SCRIPT_DIR / "output"), help="Папка output от merge_ipynb.py")
    parser.add_argument("--output", default=str(SCRIPT_DIR / "Students"), help="Куда собирать (default: ./Students)")
    parser.add_argument("--clean", action="store_true", help="Удалить output-папку перед сборкой")
    args = parser.parse_args()

    input_dir = Path(args.input).resolve()
    output_dir = Path(args.output).resolve()

    if not input_dir.exists():
        print(f"input не найден: {input_dir}", file=sys.stderr)
        return 1

    if args.clean and output_dir.exists():
        print(f"Очистка {output_dir}")
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    stats = {
        "students": 0,
        "assignments_with_files": 0,
        "assignments_empty": 0,
        "files_copied": 0,
        "collisions": 0,
    }
    students_index: dict = defaultdict(lambda: {"with_files": [], "empty": []})

    zip_dirs = sorted(d for d in input_dir.iterdir() if d.is_dir())
    if not zip_dirs:
        print(f"Нет zip-подпапок в {input_dir}", file=sys.stderr)
        return 1

    for zip_dir in zip_dirs:
        zip_name = zip_dir.name
        student_dirs = sorted(d for d in zip_dir.iterdir() if d.is_dir())
        for student_dir in student_dirs:
            name, num = extract_name(student_dir.name)
            target_dir = output_dir / name / zip_name
            target_dir.mkdir(parents=True, exist_ok=True)

            files = [f for f in student_dir.iterdir() if f.is_file()]
            if not files:
                stats["assignments_empty"] += 1
                students_index[name]["empty"].append(zip_name)
                continue

            for f in files:
                target_file = target_dir / f.name
                if target_file.exists():
                    target_file = target_dir / f"{f.stem}_dup{num}{f.suffix}"
                    stats["collisions"] += 1
                shutil.copy2(f, target_file)
                stats["files_copied"] += 1
            stats["assignments_with_files"] += 1
            students_index[name]["with_files"].append(zip_name)

    stats["students"] = len(students_index)

    print(f"\n{'=' * 60}")
    print(f"Студентов:                 {stats['students']}")
    print(f"Заданий с файлами:         {stats['assignments_with_files']}")
    print(f"Заданий пустых (missing):  {stats['assignments_empty']}")
    print(f"Файлов скопировано:        {stats['files_copied']}")
    if stats["collisions"]:
        print(f"Коллизий имён файлов:      {stats['collisions']}")
    print(f"\nРезультат: {output_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
