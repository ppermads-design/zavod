#!/usr/bin/env python3
"""Приёмка выгрузки от второго агента (выгрузчика).

Что делает:
  1. находит `manifest.json` в папке выгрузки и понимает её раскладку:
     - плоская (`<домен>.html` рядом с манифестом) — так собирает человек/агент вручную;
     - пайплайн (`download/manifest.json` + `<домен>/<slug>.html`) — так собирает `run_pipeline.py`;
  2. проверяет каждую страницу: файл на месте, размер, UTF-8, заголовок, HTTP-код, кириллица;
  3. раскладывает файлы в `<страница>/03-Исследование/Выгрузки/<дата>-<метка>/`;
  4. по желанию сравнивает с прошлой принятой выгрузкой (`--compare`) — доказательство, что страница
     отдана заново, а не принесена копия;
  5. пишет `ПРИЁМКА.md` — что принято, что с замечаниями, что дальше.

Коды выхода:
  0 — принято без замечаний;
  2 — принято, но есть замечания (см. ПРИЁМКА.md);
  3 — принять нельзя (нет манифеста, нет файлов, ни одной успешной страницы).

Примеры:
  python scripts/accept_export.py --source "/путь/к/выгрузке" \
      --page "Страницы-сайта/Волосковая-техника-бровей" --tag 2026-12-16-voloskovaya-real

  python scripts/accept_export.py --source "/путь/к/выгрузке" \
      --page "Страницы-сайта/Волосковая-техника-бровей" --tag 2026-12-17-ZAVOD-42 \
      --compare "Страницы-сайта/Волосковая-техника-бровей/03-Исследование/Выгрузки/2026-12-16-voloskovaya-real"
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import pathlib
import re
import shutil
import sys

OK, WARN, FAIL = 0, 2, 3
HTML_NAMES = ("home.html", "index.html")
MD_NAMES = ("home.md", "index.md")


def resolve_manifest(source: pathlib.Path) -> tuple[dict, list[dict], pathlib.Path, str]:
    """Возвращает (манифест, записи, база для относительных путей, название раскладки)."""
    flat = source / "manifest.json"
    pipelined = source / "download" / "manifest.json"
    if flat.exists():
        manifest_path, base, layout = flat, source, "плоская"
    elif pipelined.exists():
        manifest_path, base, layout = pipelined, source / "download", "пайплайн (download/)"
    else:
        print(f"нет manifest.json ни в {source}, ни в {source / 'download'}", file=sys.stderr)
        raise SystemExit(FAIL)

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"manifest.json не читается как JSON: {exc}", file=sys.stderr)
        raise SystemExit(FAIL)

    for key in ("pages", "results"):
        if isinstance(manifest.get(key), list):
            return manifest, manifest[key], base, layout
    print("в manifest.json нет списка страниц (ожидались ключи `pages` или `results`)", file=sys.stderr)
    raise SystemExit(FAIL)


def domain_of(url: str) -> str:
    return re.sub(r"^https?://", "", url or "").split("/")[0]


def pick(entry: dict, *names: str) -> str | None:
    for name in names:
        value = entry.get(name)
        if value:
            return str(value)
    return None


def locate(base: pathlib.Path, entry: dict, field: str, candidates: list[pathlib.Path]) -> pathlib.Path:
    """Ищет файл: сначала по своему полю манифеста (`html_file` или `markdown_file`), потом по типовым именам."""
    declared = pick(entry, field)
    if declared:
        found = base / declared
        if found.exists():
            return found
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def sha8(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


def check_page(entry: dict, base: pathlib.Path, previous: pathlib.Path | None) -> dict:
    url = pick(entry, "source_url", "url") or ""
    domain = domain_of(url)
    html_path = locate(base, entry, "html_file", [base / f"{domain}/home.html", base / f"{domain}.html", base / domain / "index.html"])
    if not html_path.exists() and not pick(entry, "html_file"):
        # поиск по имени домена где угодно внутри выгрузки
        matches = sorted(p for p in base.rglob("*.html") if domain and domain in p.name)
        if matches:
            html_path = matches[0]
    md_path = locate(base, entry, "markdown_file", [base / f"{domain}/home.md", base / f"{domain}.md", base / domain / "index.md"])

    row = {
        "url": url,
        "domain": domain,
        "http_status": entry.get("http_status"),
        "status": entry.get("status"),
        "html": html_path,
        "md": md_path,
        "declared_bytes": entry.get("html_bytes"),
        "size_check": "",
        "compare": "",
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
    row["actual_bytes"] = len(raw)
    row["sha8"] = sha8(html_path)
    declared = entry.get("html_bytes")
    if isinstance(declared, int) and declared > 0:
        no_crlf = len(raw) - raw.count(b"\r\n")
        if declared == len(raw):
            row["size_check"] = "совпало"
        elif declared == no_crlf:
            row["size_check"] = "совпало после нормализации переводов строк"
        else:
            delta = len(raw) - declared
            row["size_check"] = f"расхождение {delta:+d} Б ({100 * delta / declared:+.1f}%)"
            row["issues"].append(
                "размер файла не совпал с манифестом — файл писался не тем же кодом, что считал размер; "
                "на анализ текста не влияет, но доказательством байт-в-байт не является"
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
    title_match = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
    title = re.sub(r"\s+", " ", title_match.group(1)).strip() if title_match else ""
    row["title"] = pick(entry, "title") or title
    if not row["title"]:
        row["issues"].append("заголовок страницы пустой")
    if text and not re.search(r"[А-Яа-яЁё]", text):
        row["issues"].append("в тексте нет кириллицы — возможно, отдана заглушка или не та страница")
    if not md_path.exists():
        row["issues"].append("файла .md нет (метрики можно посчитать и по HTML, но обычно он есть)")

    if previous and previous.is_dir() and domain:
        old_files = sorted(p for p in previous.rglob("*.html") if domain in p.name)
        if not old_files:
            row["compare"] = "в прошлой выгрузке этой страницы нет"
        else:
            old = old_files[0]
            old_bytes = old.stat().st_size
            delta = len(raw) - old_bytes
            same = old.read_bytes() == raw
            row["compare"] = (
                f"идентична прошлой ({old_bytes} Б)" if same
                else f"отличается от прошлой: {delta:+d} Б, sha {sha8(old)} → {row['sha8']}"
            )
    return row


def render_report(rows: list[dict], manifest: dict, tag: str, base: pathlib.Path, layout: str, previous: pathlib.Path | None) -> str:
    clean = [r for r in rows if not r["issues"]]
    bad = [r for r in rows if r["issues"]]
    lines = [
        f"# Приёмка выгрузки `{tag}`",
        "",
        f"- Проверка: {dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"- Манифест: `run_at` = {manifest.get('run_at') or manifest.get('downloaded_at') or 'не указан'}",
        f"- Раскладка папки: {layout} · база относительных путей: `{base}`",
        f"- Страниц: {len(rows)} · без замечаний: {len(clean)} · с замечаниями: {len(bad)}",
        "",
        "## Построчно",
        "",
        "| Страница | HTTP | Заголовок | Размер: манифест / файл | Сверка |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        size = f"{r.get('declared_bytes', '—')} / {r.get('actual_bytes', '—')}"
        title = (r.get("title") or "—").replace("|", "/")
        lines.append(f"| {r['domain'] or '—'} | {r.get('http_status') or '—'} | {title} | {size} | {r['size_check']} |")

    if previous:
        lines += ["", f"## Сравнение с прошлой выгрузкой `{previous.name}`", ""]
        for r in rows:
            lines.append(f"- **{r['domain'] or '—'}**: {r['compare'] or 'сравнение не выполнялось'}")

    if bad:
        lines += ["", "## Замечания", ""]
        for r in bad:
            lines.append(f"**{r['domain'] or 'без URL'}**")
            lines += [f"- {issue}" for issue in r["issues"]]
            lines.append("")

    lines += [
        "## Что дальше",
        "",
        "```bash",
        "# метрики по принятым файлам (сеть не нужна)",
        f"python scripts/analyze_ru_pages.py --manifest \"<эта папка>/manifest.json\" --out \"<эта папка>/analysis\"",
        "```",
        "",
        "Выводы — в отчёт рядом с папкой выгрузки, а не внутри неё: `03-Исследование/Метрики-конкурентов-<дата>.md`.",
        "Выгрузка — сырьё, она не заменяет анализ: объём, темы и CTA берутся из отчёта.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Приёмка выгрузки от второго агента")
    parser.add_argument("--source", required=True, help="папка выгрузки (плоская или с download/)")
    parser.add_argument("--page", required=True, help="папка страницы, например Страницы-сайта/Волосковая-техника-бровей")
    parser.add_argument("--tag", required=True, help="метка выгрузки, например 2026-12-17-ZAVOD-42")
    parser.add_argument("--date", default=None, help="дата папки (по умолчанию берётся из --tag)")
    parser.add_argument("--compare", default=None, help="папка прошлой принятой выгрузки для сравнения")
    parser.add_argument("--dry-run", action="store_true", help="только проверить, ничего не копировать")
    parser.add_argument("--text-only", action="store_true",
                        help="не копировать HTML (когда выгрузка больше 5 МБ: в git идут только тексты, манифест и метрики)")
    args = parser.parse_args()

    source = pathlib.Path(args.source).expanduser().resolve()
    if not source.is_dir():
        print(f"Нет папки выгрузки: {source}", file=sys.stderr)
        return FAIL

    manifest, entries, base, layout = resolve_manifest(source)
    if not entries:
        print("В манифесте нет ни одной страницы", file=sys.stderr)
        return FAIL

    previous = pathlib.Path(args.compare).expanduser().resolve() if args.compare else None
    rows = [check_page(entry, base, previous) for entry in entries]

    # Две страницы одного сайта не должны указывать на один файл: при выгрузке по имени домена
    # вторая страница затирает первую, и в корпус попадает одна страница вместо двух.
    by_file: dict[pathlib.Path, list[dict]] = {}
    for row in rows:
        if row["html"].exists():
            by_file.setdefault(row["html"].resolve(), []).append(row)
    for path, group in by_file.items():
        if len(group) > 1:
            urls = " и ".join(r["url"] for r in group)
            for row in group:
                row["issues"].append(
                    f"на один файл `{path.name}` приходится несколько страниц ({urls}) — "
                    "при выгрузке они перезаписали друг друга, нужна повторная выгрузка с именами по номеру"
                )

    if all("файла HTML нет в папке выгрузки" in r["issues"] for r in rows):
        print("Ни одного файла HTML на месте — принимать нечего", file=sys.stderr)
        return FAIL

    date_match = re.match(r"\d{4}-\d{2}-\d{2}", args.tag)
    date = args.date or (date_match.group(0) if date_match else dt.date.today().isoformat())
    folder_name = args.tag if args.tag.startswith(date) else f"{date}-{args.tag}"
    target = pathlib.Path(args.page) / "03-Исследование" / "Выгрузки" / folder_name
    report = render_report(rows, manifest, args.tag, base, layout, previous)

    if args.dry_run:
        print(report)
        print(f"[dry-run] скопировал бы в {target}")
        return OK if all(not r["issues"] for r in rows) else WARN

    target.mkdir(parents=True, exist_ok=True)
    copied = 0
    for row in rows:
        files = (row["md"],) if args.text_only else (row["html"], row["md"])
        for path in files:
            if path.exists() and path.is_file():
                try:
                    relative = path.relative_to(base)
                except ValueError:
                    relative = pathlib.Path(path.name)
                destination = target / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)
                copied += 1
    shutil.copy2(base / "manifest.json" if (base / "manifest.json").exists() else source / "manifest.json", target / "manifest.json")
    (target / "ПРИЁМКА.md").write_text(report, encoding="utf-8")

    size_kb = sum(p.stat().st_size for p in target.rglob("*") if p.is_file()) / 1024
    mode = "только тексты (HTML остаётся на Диске)" if args.text_only else "HTML + тексты"
    print(f"Принято в {target} — файлов {copied + 2}, {size_kb:.0f} КБ, режим: {mode}")
    for row in rows:
        print(f"  {row['domain'] or '—':28} {'ok' if not row['issues'] else 'замечание'}")
    if any(r["issues"] for r in rows):
        print("Есть замечания — они в ПРИЁМКА.md. Анализ делать можно.", file=sys.stderr)
        return WARN
    return OK


if __name__ == "__main__":
    sys.exit(main())
