#!/usr/bin/env python3
"""Один запуск: выгрузить страницы конкурентов и посчитать текстовые метрики.

Шаги:
  1. download_pages.py — скачивает HTML + MD + metadata по списку URL, пишет manifest.json
  2. analyze_ru_pages.py — считает метрики корпуса по этому manifest

Требует интернета. Запускать там, где сеть открыта: в сессии Arena с доступом,
в Google Colab или на своей машине. В окружении агента с белым списком шаг 1
упадёт с TLS-ошибкой — это не ошибка скрипта, а закрытая сеть.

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
    print(f"  {sys.executable} -m pip install -r {HERE.parent / 'requirements.txt'} -r {HERE.parent / 'requirements-download.txt'}")
    return False


def run(cmd: list[str], title: str) -> int:
    print(f"\n=== {title} ===")
    print(" ".join(cmd))
    sys.stdout.flush()
    proc = subprocess.run(cmd, text=True)
    return proc.returncode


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
    list_count = len([l for l in urls.read_text(encoding="utf-8").splitlines() if l.strip() and not l.strip().startswith("#")])
    if list_count == 0:
        print(f"В {urls} нет ни одного URL")
        return 2

    if not check_deps():
        return 2

    out = Path(args.out)
    dl_dir = out / "download"
    an_dir = out / "analysis"
    out.mkdir(parents=True, exist_ok=True)

    code = run(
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

    if ok == 0:
        errors = [r.get("error") for r in manifest.get("results", []) if r.get("error")]
        print("\nНи одна страница не скачалась.")
        for e in errors[:3]:
            print(f"  причина: {e}")
        print(
            "Если в причинах TLS/SSL или таймаут — сеть в этой сессии закрыта.\n"
            "Скрипт тут не виноват: запускайте в сессии с открытым интернетом, в Colab или на своей машине."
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
    summary = [
        f"# Выгрузка и анализ · {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
        f"- Список URL: `{urls}` ({list_count})",
        f"- Скачано: {ok}, не удалось: {failed}",
        f"- Манифест выгрузки: `{manifest_path}`",
        f"- Метрики: `{metrics}`" + ("" if metrics.exists() else " (не создались)"),
        f"- N-граммы: `{ngrams}`" + ("" if ngrams.exists() else " (не создались)"),
        f"- Пауза между запросами: {args.delay} с",
        "",
        "Дальше: разбор метрик — в скилле `Анализ-текстов-конкурентов`, требования к странице — на одобрение владельцу.",
    ]
    (out / "README.md").write_text("\n".join(summary) + "\n", encoding="utf-8")

    print("\n=== Готово ===")
    for line in summary[2:]:
        print(line)
    return 0 if metrics.exists() else 4


if __name__ == "__main__":
    sys.exit(main())
