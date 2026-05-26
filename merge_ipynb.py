#!/usr/bin/env python3
"""
v3: Объединение работ студентов из zip-архивов выгрузки Moodle.

Структура:
  <script_dir>/
    merge_ipynb.py
    input/         <-- *.zip от Moodle
    output/        <-- создаётся скриптом

Для каждого zip из input/:
  output/<zip_basename>/
    <Имя Фамилия_NUMBER>/        <-- папка студента (без суффикса _assignsubmission_*)
      <исходное_имя>.ipynb       <-- если найден
    missing.txt                  <-- студенты с пустыми папками
  output/report.csv              <-- общий отчёт

Приоритеты поиска ipynb:
  П1: *.ipynb напрямую в *_assignsubmission_file/
  П2: *.ipynb внутри *.zip из *_assignsubmission_file/
  П3: Colab/Drive ссылка из *_assignsubmission_onlinetext/onlinetext.html
"""

import argparse
import csv
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

import gdown

SCRIPT_DIR = Path(__file__).resolve().parent
FILE_SUFFIX = "_assignsubmission_file"
ONLINETEXT_SUFFIX = "_assignsubmission_onlinetext"

# Ссылки на Colab/Drive в произвольном тексте/html
COLAB_RE = re.compile(
    r"(?:colab\.research\.google\.com/(?:drive|notebooks|github)/(?:[^\"'<>\s/]+/)*|"
    r"drive\.google\.com/file/d/|"
    r"drive\.google\.com/open\?id=|"
    r"drive\.google\.com/uc\?(?:[^\"'<>\s]*&)?id=)"
    r"([a-zA-Z0-9_-]{20,})"
)


def strip_suffix(name: str):
    """('Имя_38988_assignsubmission_file', 'file' | 'onlinetext' | None)."""
    if name.endswith(FILE_SUFFIX):
        return name[: -len(FILE_SUFFIX)], "file"
    if name.endswith(ONLINETEXT_SUFFIX):
        return name[: -len(ONLINETEXT_SUFFIX)], "onlinetext"
    return name, None


def extract_surname(name_id: str) -> str:
    """'Аглая Добрянских_38988' → 'Добрянских' (информационно для CSV)."""
    name_part = name_id.split("_", 1)[0].strip()
    words = name_part.split()
    return words[-1] if words else "UNKNOWN"


def decode_zip_name(info: zipfile.ZipInfo) -> str:
    """Имена внутри zip: utf-8 если установлен бит 0x800, иначе cp437→cp866 (Moodle/Windows)."""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp866")
    except (UnicodeError, LookupError):
        return info.filename


def find_direct_ipynb(folder: Path):
    if not folder or not folder.exists():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".ipynb")


def find_zips(folder: Path):
    if not folder or not folder.exists():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".zip")


def extract_ipynb_from_zip(zip_path: Path, out_dir: Path):
    """Достаёт первый по алфавиту ipynb из zip → out_dir. Возвращает (saved_path | None, detail)."""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            candidates = []
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = decode_zip_name(info)
                if not name.lower().endswith(".ipynb"):
                    continue
                parts = name.split("/")
                if "__MACOSX" in parts:
                    continue
                if Path(name).name.startswith("._"):
                    continue
                candidates.append((name, info))
            if not candidates:
                return None, "zip:no_ipynb"
            candidates.sort(key=lambda x: x[0])
            chosen_name, chosen_info = candidates[0]
            basename = Path(chosen_name).name
            out_path = out_dir / basename
            with zf.open(chosen_info) as src, out_path.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            others = f"; others={len(candidates) - 1}" if len(candidates) > 1 else ""
            return out_path, f"zip:{zip_path.name}:{chosen_name}{others}"
    except (zipfile.BadZipFile, RuntimeError) as e:
        return None, f"zip_error:{zip_path.name}:{type(e).__name__}"
    except Exception as e:
        return None, f"zip_error:{zip_path.name}:{type(e).__name__}:{str(e)[:80]}"


def find_colab_id(onlinetext_dir: Path):
    """Парсит onlinetext.html, ищет первый Drive/Colab file_id среди произвольного текста."""
    html_file = onlinetext_dir / "onlinetext.html"
    if not html_file.exists():
        return None, "no_onlinetext_html"
    try:
        text = html_file.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return None, f"read_error:{type(e).__name__}"
    match = COLAB_RE.search(text)
    if not match:
        return None, "no_colab_link"
    return match.group(1), f"file_id:{match.group(1)}"


_BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_ipynb_name(name: str) -> str:
    """Чистит имя файла от запрещённых символов и гарантирует расширение .ipynb."""
    cleaned = _BAD_NAME_CHARS.sub("", name).strip().rstrip(".")
    if not cleaned:
        cleaned = "notebook"
    if not cleaned.lower().endswith(".ipynb"):
        cleaned += ".ipynb"
    return cleaned


def download_via_gdown(file_id: str, out_dir: Path):
    """gdown скачивает в out_dir, имя нормализуется до *.ipynb. Возвращает (saved_path | None, detail)."""
    try:
        result = gdown.download(id=file_id, output=str(out_dir) + "/", quiet=True)
    except Exception as e:
        return None, f"gdown_error:{type(e).__name__}:{str(e)[:120]}"
    if not result:
        return None, "gdown_no_link_or_private"
    saved = Path(result)
    if not saved.exists() or saved.stat().st_size == 0:
        if saved.exists():
            try:
                saved.unlink()
            except OSError:
                pass
        return None, "gdown_empty"
    # Нормализация имени (студенты на Drive часто называют файлы без .ipynb или с кавычками)
    desired = sanitize_ipynb_name(saved.name)
    if desired != saved.name:
        target = out_dir / desired
        if target.exists() and target != saved:
            target.unlink()
        saved.rename(target)
        saved = target
        return saved, f"gdown_ok:{saved.name}(renamed_from:{result.split('/')[-1]})"
    return saved, f"gdown_ok:{saved.name}"


def find_student_submissions(unpacked: Path):
    """
    Рекурсивно ищет папки *_assignsubmission_(file|onlinetext) внутри распакованного zip.
    Возвращает: { name_id: {'file_dir': Path|None, 'onlinetext_dir': Path|None} }
    """
    submissions: dict = {}
    for sub in unpacked.rglob("*"):
        if not sub.is_dir():
            continue
        base, sfx = strip_suffix(sub.name)
        if sfx is None:
            continue
        entry = submissions.setdefault(base, {"file_dir": None, "onlinetext_dir": None})
        entry[f"{sfx}_dir"] = sub
    return submissions


def process_student(name_id, file_dir, onlinetext_dir, student_output, zip_name, writer):
    """Возвращает True если в student_output появился файл."""
    surname = extract_surname(name_id)
    student_output.mkdir(parents=True, exist_ok=True)
    src_folder_name = file_dir.name if file_dir else (onlinetext_dir.name if onlinetext_dir else name_id)

    # П1: прямой ipynb
    direct = find_direct_ipynb(file_dir)
    if direct:
        chosen = direct[0]
        dst = student_output / chosen.name
        try:
            shutil.copy2(chosen, dst)
            others = f"; others={len(direct) - 1}" if len(direct) > 1 else ""
            writer.writerow([zip_name, src_folder_name, name_id, surname, "file", "ok", f"{chosen.name}{others}"])
            return True
        except Exception as e:
            writer.writerow([zip_name, src_folder_name, name_id, surname, "file", "error", f"copy_fail:{e}"])
            return False

    # П2: ipynb внутри zip
    zip_details = []
    for zp in find_zips(file_dir):
        saved, detail = extract_ipynb_from_zip(zp, student_output)
        if saved:
            writer.writerow([zip_name, src_folder_name, name_id, surname, "zip", "ok", detail])
            return True
        zip_details.append(detail)

    # П3: Colab
    if onlinetext_dir and onlinetext_dir.exists():
        file_id, link_detail = find_colab_id(onlinetext_dir)
        if file_id:
            saved, gd_detail = download_via_gdown(file_id, student_output)
            full_detail = f"{link_detail}; {gd_detail}"
            if saved:
                writer.writerow([zip_name, src_folder_name, name_id, surname, "colab", "ok", full_detail])
                return True
            writer.writerow([zip_name, src_folder_name, name_id, surname, "colab", "error", full_detail])
            return False

    # Ничего не нашли — пустая папка → missing
    if file_dir and file_dir.exists():
        files = sorted(p.name for p in file_dir.iterdir() if p.is_file())
        if files:
            detail = "files=" + ",".join(files[:5]) + (f"+{len(files) - 5}" if len(files) > 5 else "")
        else:
            detail = "empty_file_dir"
    else:
        detail = "only_onlinetext_no_link"
    if zip_details:
        detail += "; zip_attempts=" + " | ".join(zip_details)
    writer.writerow([zip_name, src_folder_name, name_id, surname, "none", "missing", detail])
    return False


def process_zip(zip_path: Path, zip_output: Path, writer):
    """Распаковывает zip, обрабатывает всех студентов, пишет missing.txt."""
    shutil.rmtree(zip_output, ignore_errors=True)
    zip_output.mkdir(parents=True)

    stats = {"ok": 0, "missing": 0, "error": 0}
    missing_names = []

    with tempfile.TemporaryDirectory(prefix="merge_ipynb_") as tmp:
        tmp_path = Path(tmp)
        try:
            with zipfile.ZipFile(zip_path) as zf:
                for info in zf.infolist():
                    name = decode_zip_name(info)
                    if not name:
                        continue
                    target = tmp_path / name
                    if info.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
        except Exception as e:
            print(f"  ! Ошибка распаковки {zip_path.name}: {type(e).__name__}: {e}")
            writer.writerow([zip_path.stem, "", "", "", "none", "error", f"unzip_error:{e}"])
            stats["error"] += 1
            return stats

        submissions = find_student_submissions(tmp_path)
        if not submissions:
            print(f"  ! В {zip_path.name} не найдено _assignsubmission_* папок")
            return stats

        for name_id in sorted(submissions.keys()):
            dirs = submissions[name_id]
            student_output = zip_output / name_id
            try:
                process_student(
                    name_id, dirs["file_dir"], dirs["onlinetext_dir"],
                    student_output, zip_path.stem, writer,
                )
            except Exception as e:
                writer.writerow([zip_path.stem, "", name_id, extract_surname(name_id), "none", "error", f"unhandled:{type(e).__name__}:{e}"])
                stats["error"] += 1
                print(f"  ! {name_id[:60]:60s} EXC: {type(e).__name__}")
                continue

            has_files = student_output.exists() and any(student_output.iterdir())
            if has_files:
                stats["ok"] += 1
                marker = "+"
            else:
                stats["missing"] += 1
                missing_names.append(name_id)
                marker = "-"
            print(f"  {marker} {name_id[:70]:70s}")

    if missing_names:
        missing_sorted = sorted(set(missing_names))
        (zip_output / "missing.txt").write_text("\n".join(missing_sorted) + "\n", encoding="utf-8")

    return stats


def main():
    parser = argparse.ArgumentParser(
        description="Объединение работ студентов из zip Moodle (см. docstring).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--input", default=str(SCRIPT_DIR / "input"), help="Папка с *.zip (default: ./input)")
    parser.add_argument("--output", default=str(SCRIPT_DIR / "output"), help="Папка для результатов (default: ./output)")
    parser.add_argument("--only", help="Имя одного zip без расширения для теста")
    parser.add_argument("--clean", action="store_true", help="Удалить весь output перед запуском")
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
    report_path = output_dir / "report.csv"

    zips = sorted(input_dir.glob("*.zip"))
    if args.only:
        zips = [z for z in zips if z.stem == args.only]

    if not zips:
        print(f"В {input_dir} нет zip" + (f" (фильтр --only {args.only})" if args.only else ""), file=sys.stderr)
        return 1

    total = {"ok": 0, "missing": 0, "error": 0}
    per_zip = {}

    with report_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["zip", "student_folder", "student_name_id", "surname", "source", "status", "detail"])

        for zip_path in zips:
            print(f"\n=== {zip_path.name} ===")
            zip_output = output_dir / zip_path.stem
            stats = process_zip(zip_path, zip_output, writer)
            per_zip[zip_path.stem] = stats
            for k, v in stats.items():
                total[k] = total.get(k, 0) + v
            print(f"  итого: ok={stats['ok']} missing={stats['missing']} error={stats['error']}")

    print("\n" + "=" * 70)
    print("СВОДКА:")
    for zip_stem, s in per_zip.items():
        print(f"  {zip_stem[:50]:50s} ok={s['ok']:3d} missing={s['missing']:3d} error={s['error']:3d}")
    print(f"  {'ВСЕГО':50s} ok={total['ok']:3d} missing={total['missing']:3d} error={total['error']:3d}")
    print(f"\nОтчёт: {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
