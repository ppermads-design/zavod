#!/usr/bin/env python3
"""Приём выгрузки от второго агента (выгрузчика).

Что делает:
  1. читает `manifest.json` из папки выгрузки (поддерживаются обе формы: `pages` и `results`);
  2. проверяет каждую страницу: файл на месте, размер сходится, HTML декодируется как UTF-8,
     заголовок не пустой, HTTP-код 200;
  3. раскладывает файлы в папку исследования страницы:
     `<страница>/03-Исследование/Выгрузки/<дата>-<метка>/`;
  4. пишет `ПРИЁМКА.md` — что принято, что с замечаниями, какой командой считать метрики.

Коды выхода:
  0 — принято без замечаний;
  2 — принято, но есть замечания (см. ПРИЁМКА.md);
  3 — принять нельзя (нет манифеста, нет файлов, ни одной успешной страницы).

Пример:
  python scripts/accept_export.py \
      --source "/путь/к/2026-12-16-voloskovaya-real" \
      --page "Страницы-сайта/Волосковая-техника-бровей" \
      --tag 2026-12-16-voloskovaya-real
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
import shutil
import sys

OK, WARN, FAIL = 0, 2, 3


def read_manifest(source: pathlib.Path) -> tuple[dict, list[dict]]:
    path = source / "manifest.json"
    if not path.exists():
        print(f"нет manifest.json в {source}", file=sys.stderr)
        raise SystemExit(FAIL)
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"manifest.json не читается как JSON: {exc}", file=sys.stderr)
        raise SystemExit(FAIL)
    for key in ("pages", "results"):
        if isinstance(manifest.get(key), list):
            return manifest, manifest[key]
    print("в manifest.json нет списка страниц (ожидались ключи `pages` или `results`)", file=sys.stderr)
    raise SystemExit(FAIL)


def domain_of(url: str) -> str:
    return re.sub(r"^https?://", "", url).split("/")[0]


def pick(entry: dict, *names: str) -> str | None:
    for name in names:
        value = entry.get(name)
        if value:
            return str(value)
    return None


def check_page(entry: dict, source: pathlib.Path) -> dict:
    url = pick(entry, "source_url", "url") or ""
    stem = domain_of(url)
    html_name = pick(entry, "html_file", "file")
    md_name = pick(entry, "markdown_file", "md_file")
    html_path = source / html_name if html_name else source / f"{stem}.html"
    md_path = source / md_name if md_name else source / f"{stem}.md"

    row = {
        "url": url,
        "http_status": entry.get("http_status"),
        "status": entry.get("status"),
        "html": html_path,
        "md": md_path,
        "html_bytes_declared": entry.get("html_bytes"),
        "size_check": "",
        "issues": [],
    }

    if entry.get("error"):
        row["issues"].append(f"в манифесте ошибка: {entry['error']}")
    if str(entry.get("status", "")).lower() not in {"ok", "success", "200"}:
        row["issues"].append(f"статус страницы: {entry.get('status')!r}")
    if entry.get("http_status") not in (200, "200", None):
        row["issues"].append(f"HTTP {entry.get('http_status')}")

    if not html_path.exists():
        row["issues"].append("файла HTML нет в папке выгрузки")
        row["size_check"] = "нет файла"
        return row

    raw = html_path.read_bytes()
    row["html_bytes_actual"] = len(raw)
    declared = entry.get("html_bytes")
    if isinstance(declared, int) and declared > 0:
        no_crlf = len(raw) - raw.count(b"\r\n")
        if declared == len(raw):
            row["size_check"] = "совпало"
        elif declared == no_crlf:
            row["size_check"] = "совпало после нормализации переводов строк"
        else:
            delta = len(raw) - declared
            share = 100 * delta / declared
            row["size_check"] = f"расхождение {delta:+d} Б ({share:+.1f}%)"
            row["issues"].append(
                "размер файла не совпал с манифестом — файл писался не тем же кодом, "
                "что считал размер; на анализ текста не влияет, но доказательством байт-в-байт не является"
            )
    else:
        row["size_check"] = "в манифесте размер не указан"

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        row["issues"].append(f"HTML не декодируется как UTF-8: {exc}")
        text = ""

    if "<html" not in text.lower():
        row["issues"].append("в файле нет тега <html> — это не сохранённая страница")
    title = ""
    title_match = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
    if title_match:
        title = re.sub(r"\s+", " ", title_match.group(1)).strip()
    row["title"] = pick(entry, "title") or title
    if not row["title"]:
        row["issues"].append("заголовок страницы пустой")
    if text and not re.search(r"[А-Яа-яЁё]", text):
        row["issues"].append("в тексте нет кириллицы — возможно, отдана заглушка или не та страница")

    if not md_path.exists():
        row["issues"].append("файла .md нет (метрики можно посчитать и по HTML, но обычно он есть)")
    return row


def render_report(rows: list[dict], manifest: dict, tag: str) -> str:
    good = [r for r in rows if not r["issues"]]
    bad = [r for r in rows if r["issues"]]
    lines = [
        f"# Приёмка выгрузки `{tag}`",
        "",
        f"- Проверка: {dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"- Манифест выгрузки: `run_at` = {manifest.get('run_at') or manifest.get('downloaded_at') or 'не указан'}",
        f"- Страниц в манифесте: {len(rows)} · без замечаний: {len(good)} · с замечаниями: {len(bad)}",
        "",
        "## Построчно",
        "",
        "| Страница | HTTP | Заголовок | Размер: манифест / файл | Сверка |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        declared = r.get("html_bytes_declared")
        actual = r.get("html_bytes_actual")
        size = f"{declared if declared is not None else '—'} / {actual if actual is not None else '—'}"
        title = (r.get("title") or "—").replace("|", "/")
        lines.append(
            f"| {domain_of(r['url']) or '—'} | {r.get('http_status') or '—'} | {title} | {size} | {r['size_check']} |"
        )

    if bad:
        lines += ["", "## Замечания", ""]
        for r in bad:
            lines.append(f"**{domain_of(r['url']) or 'без URL'}**")
            lines += [f"- {issue}" for issue in r["issues"]]
            lines.append("")

    lines += [
        "## Что дальше",
        "",
        "```bash",
        "# метрики по принятым файлам (сеть не нужна)",
        f"python scripts/analyze_ru_pages.py --manifest <эта_папка>/manifest.json --out <эта_папка>/analysis",
        "```",
        "",
        "Разбор и выводы — в отчёт рядом с папкой выгрузки, а не внутри неё:",
        "`03-Исследование/Метрики-конкурентов-<дата>.md`.",
        "",
        "Правило: выгрузка — сырьё, она не заменяет анализ. Решения (объём, темы, CTA) берутся из отчёта.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Приём выгрузки от второго агента")
    parser.add_argument("--source", required=True, help="папка с manifest.json и файлами")
    parser.add_argument("--page", required=True, help="папка страницы, например Страницы-сайта/Волосковая-техника-бровей")
    parser.add_argument("--tag", required=True, help="метка выгрузки, например 2026-12-16-voloskovaya-real")
    parser.add_argument("--date", default=None, help="дата папки (по умолчанию берётся из --tag)")
    parser.add_argument("--dry-run", action="store_true", help="только проверить, ничего не копировать")
    args = parser.parse_args()

    source = pathlib.Path(args.source).expanduser().resolve()
    if not source.is_dir():
        print(f"Нет папки выгрузки: {source}", file=sys.stderr)
        return FAIL

    manifest, entries = read_manifest(source)
    if not entries:
        print("В манифесте нет ни одной страницы", file=sys.stderr)
        return FAIL

    rows = [check_page(entry, source) for entry in entries]
    fatal = [r for r in rows if "файла HTML нет в папке выгрузки" in r["issues"]]
    if len(fatal) == len(rows):
        print("Ни одного файла HTML на месте — принимать нечего", file=sys.stderr)
        return FAIL

    date = args.date or (re.match(r"\d{4}-\d{2}-\d{2}", args.tag).group(0) if re.match(r"\d{4}-\d{2}-\d{2}", args.tag) else dt.date.today().isoformat())
    folder_name = args.tag if args.tag.startswith(date) else f"{date}-{args.tag}"
    target = pathlib.Path(args.page) / "03-Исследование" / "Выгрузки" / folder_name
    report = render_report(rows, manifest, args.tag)

    if args.dry_run:
        print(report)
        print(f"[dry-run] скопировал бы в {target}")
        return OK if not any(r["issues"] for r in rows) else WARN

    target.mkdir(parents=True, exist_ok=True)
    copied = 0
    for row in rows:
        for path in (row["html"], row["md"]):
            if path.exists() and path.is_file():
                shutil.copy2(path, target / path.name)
                copied += 1
    shutil.copy2(source / "manifest.json", target / "manifest.json")
    (target / "ПРИЁМКА.md").write_text(report, encoding="utf-8")

    size_kb = sum(p.stat().st_size for p in target.iterdir() if p.is_file()) / 1024
    print(f"Принято в {target} — файлов {copied + 2}, {size_kb:.0f} КБ")
    for row in rows:
        mark = "ok" if not row["issues"] else "замечание"
        print(f"  {domain_of(row['url']) or '—':26} {mark}")
    if any(r["issues"] for r in rows):
        print("Есть замечания — они в ПРИЁМКА.md. Анализ делать можно.", file=sys.stderr)
        return WARN
    return OK


if __name__ == "__main__":
    sys.exit(main())
