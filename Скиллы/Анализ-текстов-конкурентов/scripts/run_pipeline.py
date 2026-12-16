#!/usr/bin/env python3
"""Один запуск: выгрузить страницы конкурентов и посчитать текстовые метрики.

Шаги:
  1. download_pages.py — скачивает HTML + MD + metadata по списку URL, пишет manifest.json
  2. analyze_ru_pages.py — считает метрики корпуса по этому manifest

Требует интернета. Запускать там, где сеть открыта: в сессии Arena с доступом,
в Google Colab или на своей машине. В окружении агента с белым списком шаг 1
упадёт с TLS-ошибкой — это не ошибка скрипта, а закрытая сеть.

Коды выхода:
  0 — выгрузка и метрики готовы
  2 — неверные исходные данные (нет файла URL, нет библиотек, не создан manifest)
  3 — ни одна страница не скачалась (обычно закрытая сеть)
  4 — страницы скачались, но метрики не посчитались

Папка результата всегда получает README.md — даже если всё упало. Иначе
следующая сессия видит пустой каталог и не понимает, что произошло.

Пример:
  python scripts/run_pipeline.py --urls urls.txt --out Выгрузки/2026-12-16-voloskovaya
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOWNLOAD = HERE / "download_pages.py"
ANALYZE = HERE / "analyze_ru_pages.py"

DOWNLOAD_DEPS = ["bs4"]
ANALYZE_DEPS = ["pymorphy3", "razdel", "natasha"]


def check_deps() -> bool:
    missing = []
    for mod in DOWNLOAD_DEPS + ANALYZE_DEPS:
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if not missing:
        return True
    print("Не хватает библиотек: " + ", ".join(missing))
    print("Поставить одной командой:")
    print(
        f"  {sys.executable} -m pip install -r {HERE.parent / 'requirements.txt'} "
        f"-r {HERE.parent / 'requirements-download.txt'}"
    )
    return False


def run(cmd: list[str], title: str) -> int:
    print(f"\n=== {title} ===")
    print(" ".join(cmd))
    sys.stdout.flush()
    return subprocess.run(cmd, text=True).returncode


def write_readme(
    out: Path,
    urls: Path,
    list_count: int,
    manifest_path: Path,
    metrics: Path | None,
    ngrams: Path | None,
    delay: float,
    ok: int,
    failed: int,
    errors: list[str],
) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    if ok == 0:
        status = "ни одна страница не скачалась"
        hint = (
            "Похоже на закрытую сеть: если причина TLS/SSL или таймаут, "
            "запускайте в сессии с открытым интернетом, в Colab или на своей машине."
        )
    elif failed:
        status = f"скачано {ok}, не удалось {failed}"
        hint = "Провалившиеся адреса — в manifest.json, поле results."
    else:
        status = f"скачано {ok} из {list_count}"
        hint = "Дальше: разбор метрик по скиллу `Анализ-текстов-конкурентов`, требования к странице — на одобрение владельцу."

    lines = [
        f"# Выгрузка и анализ · {now}",
        "",
        f"- Итог: **{status}**",
        f"- Список URL: `{urls}` ({list_count})",
        f"- Манифест выгрузки: `{manifest_path}`",
        f"- Метрики: `{metrics}`" if metrics else "- Метрики: не считались",
        f"- N-граммы: `{ngrams}`" if ngrams else "- N-граммы: не считались",
        f"- Пауза между запросами: {delay} с",
        "",
        hint,
    ]
    if errors:
        lines += ["", "## Ошибки выгрузки", ""]
        lines += [f"- `{e}`" for e in errors]
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Выгрузка страниц конкурентов + текстовые метрики")
    ap.add_argument("--urls", required=True, help="Файл со списком URL (по одному в строке, # — комментарий)")
    ap.add_argument("--out", required=True, help="Папка результата, например Выгрузки/2026-12-16-voloskovaya")
    ap.add_argument("--delay", type=float, default=1.5, help="Пауза между запросами, сек (по умолчанию 1.5)")
    ap.add_argument("--top", type=int, default=40, help="Сколько n-грамм выводить на страницу")
    args = ap.parse_args()

    urls = Path(args.urls)
    if not urls.exists():
        print(f"Нет файла со списком URL: {urls}")
        return 2
    lines = [l for l in urls.read_text(encoding="utf-8").splitlines() if l.strip() and not l.strip().startswith("#")]
    list_count = len(lines)
    if list_count == 0:
        print(f"В {urls} нет ни одного URL")
        return 2

    if not check_deps():
        return 2

    out = Path(args.out)
    dl_dir = out / "download"
    an_dir = out / "analysis"
    out.mkdir(parents=True, exist_ok=True)

    run(
        [sys.executable, str(DOWNLOAD), "--urls-file", str(urls), "--out", str(dl_dir), "--delay", str(args.delay)],
        f"Шаг 1. Выгрузка страниц (в списке: {list_count})",
    )
    manifest_path = dl_dir / "manifest.json"
    if not manifest_path.exists():
        print("\nВыгрузка не создала manifest.json — смотрите вывод шага 1 выше.")
        return 2

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ok = manifest.get("pages_succeeded", 0)
    failed = manifest.get("pages_failed", 0)
    errors = [r.get("error") for r in manifest.get("results", []) if r.get("error")]

    if ok == 0:
        write_readme(out, urls, list_count, manifest_path, None, None, args.delay, ok, failed, errors)
        print("\nНи одна страница не скачалась.")
        for e in errors[:3]:
            print(f"  причина: {e}")
        print(
            "Если в причинах TLS/SSL или таймаут — сеть в этой сессии закрыта.\n"
            "Скрипт тут не виноват: запускайте в сессии с открытым интернетом, в Colab или на своей машине.\n"
            f"Объяснение записано в {out / 'README.md'}"
        )
        return 3

    print(f"\nСкачано страниц: {ok}, не удалось: {failed}")
    if failed:
        print("Провалившиеся адреса — в manifest.json, поле results.")

    run(
        [sys.executable, str(ANALYZE), "--manifest", str(manifest_path), "--out", str(an_dir), "--top", str(args.top)],
        "Шаг 2. Текстовые метрики",
    )

    metrics = an_dir / "metrics.json"
    ngrams = an_dir / "top_ngrams.csv"
    write_readme(
        out,
        urls,
        list_count,
        manifest_path,
        metrics if metrics.exists() else None,
        ngrams if ngrams.exists() else None,
        args.delay,
        ok,
        failed,
        errors,
    )

    print("\n=== Готово ===")
    print(f"Страниц: {ok}, ошибок: {failed}")
    print(f"Метрики: {metrics if metrics.exists() else 'не создались'}")
    print(f"Сводка: {out / 'README.md'}")
    return 0 if metrics.exists() else 4


if __name__ == "__main__":
    sys.exit(main())
