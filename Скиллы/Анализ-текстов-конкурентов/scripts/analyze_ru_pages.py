#!/usr/bin/env python3
"""Transparent Russian competitor-page corpus metrics.

Produces lexical/morphological measurements and extraction candidates. This is a
small-corpus helper, not an SEO/ranking evaluator; all entities and facts need review.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from importlib import metadata as importlib_metadata
from pathlib import Path

WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё]+(?:[-‑–][A-Za-zА-Яа-яЁё]+)*", re.UNICODE)
STOPWORDS = set("""
а без более бы был была были было быть в вам вас весь во вот все всего вы где да даже для до его ее её же за здесь и из или им их к как ко когда кто ли либо мне может мы на над надо наш наша наше наши нашу не него неё ней нем нет ни них но о об обо от очень по под при про раз с со так также такой там те тем то того той только том ты у уже что чтобы эта эти это я ваш ваша ваше ваши вашу наш наша наше наши нашу себя свой своя свое свои свою который которая которые которое которым которым кому чего чей если тогда здесь иногда возможно действительно кстати такой сам сама сами само самый этот эта это того этой этих этому этому такая сами иной другая другой другое такие любого любая любые любой каждый каждая каждое каждые она они оно их свой именно всегда только тоже ли ведь пусть бы же то есть будет будут было была были есть являясь является являются может могут можно нужно необходимо следует надо нельзя нельзя никогда никто ничто никакой никакая никакое нигде откуда куда почему зачем потому поэтому чтобы хоть хотя будто словно как будто между через перед после около возле возле вниз вверх рядом вперед назад внутри вне кроме вместо согласно несмотря включая например только особо максимально практически абсолютно более менее достаточно очень снова опять уже еще ещё всего всего лишь более менее просто именно каждый любой весь друг друга многие много мало несколько столько сколько чей где-то когда-то кто-то что-то кому-то кого-то чего-то каким-то какой-то какая-то какие-то какое-то таким образом например итак наконец прежде всего в том числе при этом во-первых во-вторых по-прежнему так как потому что для того чтобы за счет за счёт от имени по поводу в случае по мере с помощью на основе по сравнению в результате с точки зрения в целом в частности на самом деле в настоящее время как правило в данном случае по крайней мере и так далее и тому подобное
""".split())
ARTIFACT_LINE = re.compile(
    r"^(?:/?T\d+|/?t\d+|cover|t\d+\s+cover|new soclinks|old soclinks|end Add area|End single item|End testimonials end|Start Footer bottom Area|all js here|jquery latest version|bootstrap js|owl\.carousel js|jquery\.appear js|Mixitup js|wow js|counter js|plugins js|main js|\.entry-content \.clear|#post-##|VK Widget|VK Community Widget|inWidget.*|Настройки аналитики|Read More|Previous|Next|Назад|Далее|image|photo)$",
    re.I,
)
TRACKING_KEYWORD_LINE = re.compile(r"^tatuazh\s+перманентный\s+макияж\s+utm[_-]?term=", re.I)
PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().\-–—‑]{7,}\d)(?!\w)")
URL_RE = re.compile(r"https?://\S+", re.I)
PRICE_RE = re.compile(r"(?i)\b(?:от\s+|до\s+)?\d[\d\s\u00a0]*(?:[,.]\d+)?\s*(?:BYN|руб(?:лей|ля|ль)?\.?|белорусск\w*\s+руб\w*|%)(?:\b|$)")
TIME_RE = re.compile(r"(?i)\b(?:ежедневно|пн\s*[-–—.]\s*сб|с\s*\d{1,2}(?:[:.]\d{2})?\s*(?:до|[-–—])\s*\d{1,2}(?:[:.]\d{2})?|\d{1,2}[:.]\d{2}\s*[-–—]\s*\d{1,2}[:.]\d{2})\b")
NUM = r"(?:\d{1,3}(?:[\s\u00a0]\d{3})+(?:[,.]\d+)?|\d+(?:[,.]\d+)?)"
DURATION_RE = re.compile(r"(?i)\b(?:до\s+|около\s+|примерно\s+|от\s+)?" + NUM + r"(?:\s*[-–—]\s*" + NUM + r")?\s*(?:лет|года|год|месяц\w*|час\w*|минут\w*|дней|дня|суток|процедур\w*)\b")
CTA_RE = re.compile(r"(?i)\b(?:записаться|оставить\s+заявку|заказать\s+звонок|заказать\s+сертификат|узнать\s+цены|получить\s+(?:спеццену|скидку|прайс)|пройти\s+тест|отправить\s+заявку|связаться|позвонить)\b")


def package_version(name: str) -> str | None:
    try:
        return importlib_metadata.version(name)
    except importlib_metadata.PackageNotFoundError:
        return None


def strip_frontmatter(text: str) -> str:
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end >= 0:
            return text[end + 4:]
    return text


def plain_text(markdown: str) -> tuple[str, list[str]]:
    """Return an analytical text view with line breaks preserved plus stripped artifacts."""
    text = strip_frontmatter(markdown)
    artifacts: list[str] = []
    def image_alt(match):
        alt = match.group(1).strip()
        # Keep a meaningful descriptive alt, but not generic labels or filenames.
        if not alt or alt.casefold() in {"image", "photo", "фото", "изображение"} or re.fullmatch(r"[\w.-]+", alt):
            return " "
        return f" {alt} "
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", image_alt, text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r" \1 ", text)
    text = URL_RE.sub(" ", text)
    # Icon fonts can appear as private-use glyphs in scraped reviews.
    if re.search(r"[\ue000-\uf8ff]", text):
        artifacts.append("private-use icon glyphs")
        text = re.sub(r"[\ue000-\uf8ff]+", " ", text)
    lines = []
    for line in text.splitlines():
        original = line.strip()
        if ARTIFACT_LINE.match(original):
            artifacts.append(original)
            continue
        if TRACKING_KEYWORD_LINE.match(original):
            artifacts.append("tracking/keyword-tail block excluded from text metrics")
            continue
        if re.match(r"^\|?\s*:?-{3,}", original):
            continue
        line = re.sub(r"^\s{0,3}#{1,6}\s*", "", line)
        line = re.sub(r"[*_`~]+", "", line)
        lines.append(line.strip())
    text = re.sub(r"[ \t]+", " ", "\n".join(lines))
    text = re.sub(r"\n{2,}", "\n", text).strip()
    return text, artifacts


class Lemmatizer:
    def __init__(self):
        self.analyzer = None
        self.method = "surface-lowercase-fallback"
        try:
            from pymorphy3 import MorphAnalyzer
            self.analyzer = MorphAnalyzer()
            self.method = f"pymorphy3 {package_version('pymorphy3') or 'version-unavailable'}, normal_form, first-ranked analysis; ё→е in lemma view"
        except Exception:
            try:
                from nltk.stem.snowball import RussianStemmer
                self.analyzer = RussianStemmer()
                self.method = "NLTK Russian Snowball stemming (not lemmatization)"
            except Exception:
                pass

    def __call__(self, token: str) -> str:
        low = token.casefold().replace("ё", "е")
        # Protect acronyms/upper-case brands from accidental dictionary inflection.
        if token.isupper() and len(token) > 1:
            return low
        if not re.search(r"[а-я]", low):
            return low
        if self.analyzer is None:
            return low
        if self.method.startswith("pymorphy3"):
            try:
                return self.analyzer.parse(low)[0].normal_form.replace("ё", "е")
            except Exception:
                return low
        try:
            return self.analyzer.stem(low)
        except Exception:
            return low


def sentence_segments(text: str) -> list[str]:
    try:
        from razdel import sentenize
        out = [item.text.strip() for item in sentenize(text) if item.text.strip()]
        if out:
            return out
    except Exception:
        pass
    return [part.strip() for part in re.split(r"(?<=[.!?…])\s+|\n+", text) if part.strip()]


def word_tokens(text: str) -> list[str]:
    return [m.group(0) for m in WORD_RE.finditer(text)]


def is_content_gram(words: list[str]) -> bool:
    return bool(words) and words[0] not in STOPWORDS and words[-1] not in STOPWORDS and not all(w in STOPWORDS for w in words)


def collect_ngrams(text: str, lemma_fn, max_n: int = 3) -> tuple[Counter, Counter, Counter, Counter]:
    """Return surface/lemma n-gram counts and per-page unigram counts."""
    surface_grams, lemma_grams = Counter(), Counter()
    surface_unigrams, lemma_unigrams = Counter(), Counter()
    for sentence in sentence_segments(text):
        raw = word_tokens(sentence)
        surface = [t.casefold() for t in raw]
        lemmas = [lemma_fn(t) for t in raw]
        for token in surface:
            if token not in STOPWORDS:
                surface_unigrams[token] += 1
        for token in lemmas:
            if token not in STOPWORDS:
                lemma_unigrams[token] += 1
        for n in range(1, max_n + 1):
            for i in range(max(0, len(surface) - n + 1)):
                sgram, lgram = surface[i:i+n], lemmas[i:i+n]
                if is_content_gram(sgram):
                    surface_grams[(n, " ".join(sgram))] += 1
                if is_content_gram(lgram):
                    lemma_grams[(n, " ".join(lgram))] += 1
    return surface_grams, lemma_grams, surface_unigrams, lemma_unigrams


def snippet(text: str, start: int, end: int, radius: int = 65) -> str:
    return re.sub(r"\s+", " ", text[max(0, start-radius):min(len(text), end+radius)]).strip()


def snippets_for(pattern: re.Pattern, text: str, limit: int = 50, min_digits: int = 0) -> list[dict]:
    out = []
    for m in pattern.finditer(text):
        value = m.group(0).strip()
        if min_digits and len(re.sub(r"\D", "", value)) < min_digits:
            continue
        out.append({"value": value, "evidence": snippet(text, *m.span())})
        if len(out) >= limit:
            break
    return out


def repeated_sentences(text: str) -> list[dict]:
    counts = Counter()
    originals = {}
    for part in sentence_segments(text):
        norm = re.sub(r"[^\wа-яё]+", " ", part.casefold(), flags=re.I)
        norm = re.sub(r"\s+", " ", norm).strip()
        if len(norm) >= 28:
            counts[norm] += 1
            originals.setdefault(norm, re.sub(r"\s+", " ", part).strip())
    return [{"count": count, "text": originals[key]} for key, count in counts.most_common() if count > 1][:30]


def extract_ner(text: str) -> dict:
    try:
        from natasha import Doc, NewsEmbedding, NewsNERTagger, Segmenter
        doc = Doc(text)
        doc.segment(Segmenter())
        doc.tag_ner(NewsNERTagger(NewsEmbedding()))
        counts = Counter((span.type, span.text) for span in doc.spans)
        return {
            "status": "success",
            "candidate_entities_only": True,
            "model": f"Natasha NewsNERTagger {package_version('natasha') or 'version-unavailable'} / Slovnet news model",
            "entities": [
                {"type": typ, "text": value, "mentions": count}
                for (typ, value), count in counts.most_common(100)
            ],
        }
    except Exception as exc:
        return {"status": "unavailable", "reason": f"{type(exc).__name__}: {exc}", "entities": []}


def heading_list(markdown: str) -> list[dict]:
    result = []
    for line in markdown.splitlines():
        match = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$", line)
        if match:
            title = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", match.group(2)).strip()
            result.append({"level": len(match.group(1)), "text": title})
    return result


def repeated_headings(headings: list[dict]) -> list[dict]:
    counts = Counter()
    display = {}
    for heading in headings:
        norm = re.sub(r"\s+", " ", heading["text"].casefold()).strip()
        if norm:
            counts[norm] += 1
            display.setdefault(norm, heading["text"])
    return [{"count": count, "text": display[key]}
            for key, count in counts.most_common() if count > 1]


def cosine(a: dict, b: dict) -> float:
    dot = sum(value * b.get(key, 0.0) for key, value in a.items())
    na = math.sqrt(sum(value * value for value in a.values()))
    nb = math.sqrt(sum(value * value for value in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def build_tfidf_vectors(docs: list[Counter]) -> tuple[list[dict], Counter]:
    df = Counter()
    for doc in docs:
        df.update(doc.keys())
    n_docs = max(1, len(docs))
    vectors = []
    for grams in docs:
        totals_by_n = Counter()
        for (n, _phrase), count in grams.items():
            totals_by_n[n] += count
        scores = {}
        for key, count in grams.items():
            n, _phrase = key
            idf = math.log((1 + n_docs) / (1 + df[key])) + 1.0
            tf = count / max(1, totals_by_n[n])
            scores[key] = tf * idf
        vectors.append(scores)
    return vectors, df


def manifest_entries(manifest: dict) -> list[dict]:
    """Поддерживаются обе формы манифеста: `results` (наш download_pages) и `pages` (ручная выгрузка)."""
    for key in ("results", "pages"):
        if isinstance(manifest.get(key), list):
            return manifest[key]
    return []


def entry_ok(entry: dict) -> bool:
    return str(entry.get("status", "")).lower() in {"success", "ok", "200"}


def resolve_markdown(root: Path, entry: dict) -> Path | None:
    """Ищет markdown страницы: по полю манифеста, затем по домену и типовым именам."""
    for key in ("markdown_file", "md_file"):
        rel = entry.get(key)
        if rel and (root / rel).is_file():
            return root / rel
    url = entry.get("source_url") or entry.get("url") or ""
    domain = re.sub(r"^https?://", "", url).split("/")[0]
    if not domain:
        return None
    for candidate in (root / f"{domain}.md", root / domain / "home.md", root / domain / "index.md"):
        if candidate.is_file():
            return candidate
    hits = sorted(path for path in root.rglob("*.md") if domain in path.name)
    return hits[0] if hits else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, help="Download-run manifest.json")
    parser.add_argument("--out", required=True, help="Output directory for metrics.json and top_ngrams.csv")
    parser.add_argument("--top", type=int, default=40, help="Top n-grams per page and representation")
    parser.add_argument("--embedding-model", help="Optional local/approved SentenceTransformer model path or ID")
    parser.add_argument("--allow-model-download", action="store_true", help="Explicit permission to download a remote embedding model")
    args = parser.parse_args()

    manifest_path = Path(args.manifest).expanduser().resolve()
    root = manifest_path.parent
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    lemmatizer = Lemmatizer()

    entries = manifest_entries(manifest)
    if not entries:
        print("В манифесте нет списка страниц (`results` или `pages`) — считать нечего", file=sys.stderr)
        return 2

    pages, surface_docs, lemma_docs, missing, used_md = [], [], [], [], {}
    for result in entries:
        if not entry_ok(result):
            continue
        url = result.get("source_url") or result.get("url") or "без URL"
        md_path = resolve_markdown(root, result)
        if md_path is None:
            missing.append(url)
            continue
        if md_path in used_md:
            missing.append(f"{url} (тот же файл, что у {used_md[md_path]} — страница потеряна при выгрузке)")
            continue
        used_md[md_path] = url
        md = md_path.read_text(encoding="utf-8")
        text, artifacts = plain_text(md)
        raw_words = word_tokens(text)
        surface_grams, lemma_grams, surface_unigrams, lemma_unigrams = collect_ngrams(text, lemmatizer)
        surface_docs.append(surface_grams)
        lemma_docs.append(lemma_grams)
        heads = heading_list(md)
        ctas = [m.group(0) for m in CTA_RE.finditer(text)]
        content_lemmas = [lemmatizer(t) for t in raw_words]
        content_lemmas = [t for t in content_lemmas if t not in STOPWORDS]
        pages.append({
            "source_url": result["source_url"],
            "title": result.get("title"),
            "http_status": result.get("http_status"),
            "markdown_file": md_path.relative_to(root).as_posix(),
            "html_bytes_in_manifest": result.get("html_bytes"),
            "text_chars_after_cleaning": len(text),
            "sentence_count_after_cleaning": len(sentence_segments(text)),
            "word_tokens_after_cleaning": len(raw_words),
            "content_tokens_after_stopwords": len(content_lemmas),
            "unique_lemmas_after_stopwords": len(set(content_lemmas)),
            "lemma_type_token_ratio": round(len(set(content_lemmas)) / max(1, len(content_lemmas)), 4),
            "markdown_headings_detected": heads,
            "markdown_heading_count": len(heads),
            "repeated_headings_candidates": repeated_headings(heads),
            "cta_matches_candidates": ctas,
            "cta_match_count": len(ctas),
            "repeated_sentences_candidates": repeated_sentences(text),
            "extraction_artifacts_removed": sorted(set(artifacts)),
            "top_surface_unigrams": [{"term": t, "count": n} for t, n in surface_unigrams.most_common(25)],
            "top_lemma_unigrams": [{"lemma": t, "count": n} for t, n in lemma_unigrams.most_common(25)],
            "numeric_candidates": {
                "prices_discounts": snippets_for(PRICE_RE, text),
                "time_ranges": snippets_for(TIME_RE, text),
                "durations_counts": snippets_for(DURATION_RE, text),
                "phone_candidates_min_9_digits": snippets_for(PHONE_RE, text, min_digits=9),
            },
            "ner_candidates": extract_ner(text),
        })

    surface_vectors, surface_df = build_tfidf_vectors(surface_docs)
    lemma_vectors, lemma_df = build_tfidf_vectors(lemma_docs)

    pairwise = {}
    for i in range(len(pages)):
        for j in range(i + 1, len(pages)):
            pairwise[f"{i+1}|{j+1}"] = {
                "source_a": pages[i]["source_url"],
                "source_b": pages[j]["source_url"],
                "tfidf_cosine_lemma_ngrams": round(cosine(lemma_vectors[i], lemma_vectors[j]), 6),
                "tfidf_cosine_surface_ngrams": round(cosine(surface_vectors[i], surface_vectors[j]), 6),
                "interpretation_limit": "lexical n-gram overlap only; not contextual embeddings, semantic equivalence, SEO score, demand, or quality",
            }

    ngram_rows = []
    for rep_name, docs, vectors, df in [
        ("surface", surface_docs, surface_vectors, surface_df),
        ("lemma", lemma_docs, lemma_vectors, lemma_df),
    ]:
        for page, grams, vector in zip(pages, docs, vectors):
            ordered = sorted(vector, key=lambda key: vector[key], reverse=True)[:max(1, args.top)]
            for n, phrase in ordered:
                ngram_rows.append({
                    "source_url": page["source_url"],
                    "representation": rep_name,
                    "n": n,
                    "phrase": phrase,
                    "count_in_page": grams[(n, phrase)],
                    "document_frequency": df[(n, phrase)],
                    "tfidf_relative_within_ngram_order": round(vector[(n, phrase)], 8),
                })
    with (out_dir / "top_ngrams.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["source_url", "representation", "n", "phrase", "count_in_page", "document_frequency", "tfidf_relative_within_ngram_order"])
        writer.writeheader()
        writer.writerows(ngram_rows)

    shared = []
    for (n, phrase), freq in sorted(lemma_df.items(), key=lambda kv: (-kv[1], -sum(doc.get(kv[0], 0) for doc in lemma_docs), kv[0][1])):
        if freq >= 2:
            shared.append({
                "n": n,
                "phrase_lemma": phrase,
                "document_frequency": freq,
                "total_count": sum(doc.get((n, phrase), 0) for doc in lemma_docs),
            })
        if len(shared) >= 120:
            break

    embedding_result = {"status": "not_computed", "reason": "No embedding model was selected; quantitative similarity remains lexical only."}
    if args.embedding_model:
        model_path = Path(args.embedding_model)
        if not model_path.exists() and not args.allow_model_download:
            parser.error("Remote model requested without --allow-model-download; no model was downloaded.")
        try:
            from sentence_transformers import SentenceTransformer
            from sklearn.metrics.pairwise import cosine_similarity
            model = SentenceTransformer(args.embedding_model, device="cpu")
            source_texts = []
            for result in entries:
                if entry_ok(result):
                    path = resolve_markdown(root, result)
                    if path is not None:
                        source_texts.append(plain_text(path.read_text(encoding="utf-8"))[0])
            vectors = model.encode(source_texts, normalize_embeddings=True)
            sims = cosine_similarity(vectors)
            embedding_result = {
                "status": "computed",
                "model": args.embedding_model,
                "metric": "cosine_similarity",
                "scores": [[round(float(x), 6) for x in row] for row in sims],
                "interpretation_limit": "model- and domain-dependent; not a ranking, quality, or market-demand score",
            }
        except Exception as exc:
            embedding_result = {"status": "error", "model": args.embedding_model, "reason": f"{type(exc).__name__}: {exc}"}

    report = {
        "schema_version": "1.1",
        "analysis_run_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_manifest": str(manifest_path),
        "pages_analyzed": len(pages),
        "methods": {
            "surface_forms": "casefolded original word forms; ё retained; 1–3-grams counted within sentence segments",
            "lemmatization": lemmatizer.method,
            "normalization": "ё→е only in lemma view; original/surface view retained separately",
            "tfidf": "relative term frequency normalized within each n-gram order × smoothed inverse document frequency over this corpus",
            "lexical_similarity": "cosine over TF-IDF lemma and surface 1–3-gram vectors",
            "semantic_similarity": embedding_result,
            "ner": "Natasha NewsNERTagger candidates; manually verify because source model domain differs from beauty-service marketing pages",
            "packages": {name: package_version(name) for name in ["pymorphy3", "razdel", "natasha", "scikit-learn"]},
            "limitations": [
                "Corpus-level frequencies are not search-volume, ranking, or conversion estimates.",
                "Three pages are too few for stable unsupervised topic-model training.",
                "Marketing-domain NER and numeric/entity extraction require human review.",
                "Markdown heading counts depend on the page extractor and do not prove the source DOM heading hierarchy is complete.",
                "Text cleanup retains a trace of removed known extraction artifacts but does not reconstruct the original visual layout.",
            ],
        },
        "pages": pages,
        "pairwise_lexical_similarity": pairwise,
        "shared_lemma_ngrams": shared,
    }
    if not pages:
        print("Ни одной разобранной страницы: у всех записей статус не ok или не найден markdown", file=sys.stderr)
        for item in missing:
            print(f"  нет markdown: {item}", file=sys.stderr)
        return 2
    if missing:
        print("Пропущены страницы без markdown: " + ", ".join(missing), file=sys.stderr)

    (out_dir / "metrics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "metrics": str(out_dir / "metrics.json"),
        "top_ngrams": str(out_dir / "top_ngrams.csv"),
        "pages_analyzed": len(pages),
        "lemmatization": lemmatizer.method,
        "semantic_similarity": embedding_result["status"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
