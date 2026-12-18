#!/usr/bin/env node
// Контент-завод: локальный движок прогона.
// Гоняет статью по графу этапов, считает гарды, ведёт журнал шагов и пишет данные для канвы.
// Запуск: node Инструменты/Канва-прогона/движок.mjs --policy strict

import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "../..");
const RUNS_DIR = path.join(HERE, "прогоны");
const PAGES_DIR = path.join(HERE, "публикации");
const MAT = path.join(HERE, "материалы");
const SOURCE = path.join(REPO, "Страницы-сайта/Волосковая-техника-бровей/05-Текст-страницы.md");

const GRAPH = JSON.parse(fs.readFileSync(path.join(HERE, "граф.json"), "utf8"));
const NODE = new Map(GRAPH.nodes.map((n) => [n.id, n]));
fs.mkdirSync(RUNS_DIR, { recursive: true });
fs.mkdirSync(PAGES_DIR, { recursive: true });

// ---------------------------------------------------------------- аргументы
const argv = process.argv.slice(2);
function arg(name, def = null) {
  const i = argv.indexOf("--" + name);
  if (i < 0) return def;
  const v = argv[i + 1];
  return !v || v.startsWith("--") ? true : v;
}
const OPT = {
  policy: arg("policy", "strict"),
  topic: arg("topic", "Аппаратная волосковая техника бровей в Бресте"),
  pace: Math.max(1, Number(arg("pace", 4)) || 4),
  skipResearch: argv.includes("--skip-research"),
  resume: arg("resume", null),
  decision: arg("decision", null),
  comment: arg("comment", ""),
  autoApprove: argv.includes("--auto-approve"),
  cancel: arg("cancel", null),
  delete: arg("delete", null),
  json: argv.includes("--json"),
};

const policy = { ...(GRAPH.policies[OPT.policy] || GRAPH.policies.strict) };
for (const [flag, field] of [["key-min", "keyMin"], ["words-min", "wordsMin"], ["seo-min", "seoMin"], ["loops", "repairLoops"]]) {
  const v = arg(flag, null);
  if (v !== null && !Number.isNaN(Number(v))) policy[field] = Number(v);
}
const POLICY_SLUG = GRAPH.policies[OPT.policy] ? OPT.policy : "strict";
const KEY = GRAPH.keyPhrase;
const KEY_WORDS = KEY.split(/\s+/).length;

// ---------------------------------------------------------------- утилиты
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const nowMs = () => Date.now();
const iso = (ms) => new Date(ms).toISOString();
const clamp = (s, n) => (s.length > n ? s.slice(0, n - 1) + "…" : s);
const readText = (p) => fs.readFileSync(p, "utf8");
const WORD_RE = /[А-Яа-яЁёA-Za-z0-9-]+/g;
const wordsOf = (s) => s.match(WORD_RE) || [];

function resolvePath(obj, p) {
  if (!p) return undefined;
  return p.split(".").reduce((acc, key) => {
    if (acc == null) return undefined;
    return acc[/^\d+$/.test(key) ? Number(key) : key];
  }, obj);
}

function countKey(text, key = KEY) {
  const t = text.toLowerCase();
  const k = key.toLowerCase();
  let n = 0, i = 0;
  while ((i = t.indexOf(k, i)) >= 0) { n++; i += k.length; }
  return n;
}

function stripMd(s) {
  return s
    .replace(/\{\{[^}]*\}\}/g, " ")
    .replace(/`[^`]*`/g, " ")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/[*#>|]/g, " ");
}

function sentencesOf(text) {
  return text.split(/(?<=[.!?…])\s+/).map((s) => s.trim()).filter((s) => wordsOf(s).length > 2);
}

function avgSentenceWords(text) {
  const s = sentencesOf(text);
  if (!s.length) return 0;
  return +(s.reduce((a, x) => a + wordsOf(x).length, 0) / s.length).toFixed(1);
}

function paragraphsOf(md) {
  return md.split(/\n{2,}/).map((p) => p.trim()).filter(Boolean);
}

function duplicatesOf(md) {
  const seen = new Map();
  const dup = [];
  for (const p of paragraphsOf(md)) {
    const t = stripMd(p).replace(/\s+/g, " ").trim().toLowerCase();
    if (wordsOf(t).length < 6) continue;
    if (seen.has(t)) dup.push(clamp(p.replace(/\s+/g, " "), 80));
    else seen.set(t, true);
  }
  return dup;
}

function slugify(s) {
  const map = { а: "a", б: "b", в: "v", г: "g", д: "d", е: "e", ё: "e", ж: "zh", з: "z", и: "i", й: "y", к: "k", л: "l", м: "m", н: "n", о: "o", п: "p", р: "r", с: "s", т: "t", у: "u", ф: "f", х: "h", ц: "c", ч: "ch", ш: "sh", щ: "sch", ъ: "", ы: "y", ь: "", э: "e", ю: "yu", я: "ya" };
  return s.toLowerCase().split("").map((c) => (map[c] !== undefined ? map[c] : c)).join("")
    .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "stranica";
}

// ---------------------------------------------------------------- источник текста
function loadSourceBody() {
  const raw = readText(SOURCE);
  const a = raw.indexOf("## Текст страницы");
  const b = raw.indexOf("## Редакторские заметки");
  if (a < 0 || b < 0) throw new Error("В файле статьи не найдены границы публичной части");
  return raw.slice(a + "## Текст страницы".length, b)
    .replace(/^###\s+Первый экран\s*$/m, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function loadSeoMeta() {
  const raw = readText(SOURCE);
  const grab = (name) => {
    const m = raw.match(new RegExp("\\*\\*" + name + ":\\*\\*\\s*(.+)"));
    return m ? m[1].trim() : "";
  };
  return { title: grab("Title"), description: grab("Description") };
}

function h1Of(md) {
  const m = md.match(/^#\s+(.+)$/m);
  return m ? m[1].trim() : "";
}

// ---------------------------------------------------------------- модель черновика
function draftMetrics(md) {
  const clean = stripMd(md);
  const wc = wordsOf(clean).length;
  const keyCount = countKey(clean);
  const keyDensityPct = wc ? +((keyCount * KEY_WORDS) / wc * 100).toFixed(2) : 0;
  const stopWords = GRAPH.stopList.filter((w) => clean.toLowerCase().includes(w.toLowerCase()));
  const duplicateParagraphs = duplicatesOf(md);
  const h1 = h1Of(md);
  return {
    wordCount: wc,
    paragraphCount: paragraphsOf(md).length,
    keyCount,
    keyDensityPct,
    stopWords,
    duplicateParagraphs,
    h1,
    h1Length: h1.length,
    h1HasKey: h1.toLowerCase().includes(KEY.split(" ").slice(0, -1).join(" ").toLowerCase()) && h1.toLowerCase().includes("бровей"),
    avgSentenceWords: avgSentenceWords(clean),
    bodyWords: wordsOf(stripMd(md)).length,
  };
}

function structureMetrics(md) {
  const headings = [...md.matchAll(/^###\s+(.+)$/gm)].map((m) => m[1].trim());
  const sections = headings.map((title) => ({ title, required: GRAPH.requiredSections.some((r) => title.toLowerCase().includes(r.toLowerCase())) }));
  const missingSections = GRAPH.requiredSections.filter((r) => !headings.some((h) => h.toLowerCase().includes(r.toLowerCase())));
  const h1 = h1Of(md);
  return { sections, missingSections, h1, h1Length: h1.length, h1HasKey: /волосков/i.test(h1) && /бров/i.test(h1) };
}

function seoMetrics(md, meta) {
  const clean = stripMd(md);
  // лид — это текст без заголовков и таблиц: ключ в H1 не должен «закрывать» проверку лида
  const bodyLines = md.split("\n").filter((l) => !/^\s*#{1,6}\s/.test(l) && !/^\s*\|/.test(l));
  const leadWords = wordsOf(stripMd(bodyLines.join("\n"))).slice(0, 100).join(" ").toLowerCase();
  const keyCount = countKey(clean);
  const wc = wordsOf(clean).length;
  const density = wc ? (keyCount * KEY_WORDS) / wc * 100 : 0;
  const title = meta.title || `${KEY[0].toUpperCase()}${KEY.slice(1)} в Бресте`;
  const description = meta.description || "";
  const scoreParts = {
    keyInTitle: title.toLowerCase().includes(KEY.toLowerCase()) ? 20 : 0,
    keyInDescription: description.toLowerCase().includes(KEY.toLowerCase()) ? 15 : 0,
    keyInH1: (h1Of(md) || "").toLowerCase().includes(KEY.toLowerCase()) ? 15 : 0,
    keyInLead: leadWords.includes(KEY.toLowerCase()) ? 15 : 0,
    densityOk: density >= 0.3 && density <= 3 ? 10 : 0,
    titleLengthOk: title.length >= 30 && title.length <= 70 ? 5 : 0,
    descriptionLengthOk: description.length >= 70 && description.length <= 200 ? 5 : 0,
    sentencesOk: avgSentenceWords(clean) <= 22 ? 10 : 0,
    volumeOk: wc >= policy.wordsMin ? 5 : 0,
  };
  return {
    title, description,
    titleLength: title.length,
    descriptionLength: description.length,
    keyInLead: leadWords.includes(KEY.toLowerCase()),
    avgSentenceWords: avgSentenceWords(clean),
    score: Object.values(scoreParts).reduce((a, b) => a + b, 0),
    scoreParts,
  };
}

// ---------------------------------------------------------------- HTML-сборка
function inlineMd(s) {
  let out = s;
  out = out.replace(/\*\*\s*→\s*([^*]+?)\s*\*\*/g, (_, t) => `<a class="cta" href="#zapis">${t}</a>`);
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
  out = out.replace(/\{\{[^}]*\}\}/g, "");
  return out;
}

function renderMarkdown(md) {
  const lines = md.split("\n");
  const out = [];
  let listOpen = false, tableOpen = false, tableRows = [];
  const closeList = () => { if (listOpen) { out.push("</ul>"); listOpen = false; } };
  const flushTable = () => {
    if (!tableOpen) return;
    const rows = tableRows.filter((r) => !/^\|[\s:|-]+\|$/.test(r));
    const body = rows.map((r, idx) => {
      const cells = r.replace(/^\||\|$/g, "").split("|").map((c) => inlineMd(c.trim()));
      const tag = idx === 0 ? "th" : "td";
      return `<tr>${cells.map((c) => `<${tag}>${c}</${tag}>`).join("")}</tr>`;
    }).join("");
    out.push(`<div class="table-wrap"><table>${body}</table></div>`);
    tableRows = []; tableOpen = false;
  };
  for (const raw of lines) {
    const line = raw.trimEnd();
    if (/^\|/.test(line.trim())) { closeList(); tableOpen = true; tableRows.push(line.trim()); continue; }
    flushTable();
    if (!line.trim()) { closeList(); continue; }
    if (/^#\s+/.test(line)) { closeList(); out.push(`<h1>${inlineMd(line.replace(/^#\s+/, ""))}</h1>`); continue; }
    if (/^###\s+/.test(line)) { closeList(); out.push(`<h2>${inlineMd(line.replace(/^###\s+/, ""))}</h2>`); continue; }
    if (/^\[\d+\]\s+/.test(line)) { closeList(); out.push(`<h2>${inlineMd(line.replace(/^\[\d+\]\s+/, ""))}</h2>`); continue; }
    if (/^-\s+/.test(line)) {
      if (!listOpen) { out.push("<ul>"); listOpen = true; }
      out.push(`<li>${inlineMd(line.replace(/^-\s+/, ""))}</li>`);
      continue;
    }
    closeList();
    const rendered = inlineMd(line).replace(/<code>\s*<\/code>/g, "").trim();
    if (!rendered || /^<p>\s*<\/p>$/.test(`<p>${rendered}</p>`)) continue;
    out.push(`<p>${rendered}</p>`);
  }
  closeList(); flushTable();
  return out.join("\n");
}

function buildHtml(md, seo, ctx) {
  const bodyHtml = renderMarkdown(md);
  const h1 = h1Of(md) || seo.title;
  const withoutH1 = bodyHtml.replace(/<h1>[\s\S]*?<\/h1>/, "");
  return `<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${seo.title}</title>
<meta name="description" content="${seo.description}">
<style>
:root{--ink:#1d1a17;--muted:#6b625a;--line:#e6ded4;--accent:#a2593f;--bg:#fbf8f4}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.65 Georgia,"Times New Roman",serif}
.wrap{max-width:760px;margin:0 auto;padding:44px 22px 72px}
h1{font-size:34px;line-height:1.22;margin:0 0 18px}
h2{font-size:23px;line-height:1.3;margin:38px 0 12px}
p{margin:0 0 14px}
ul{margin:0 0 16px;padding-left:22px}
li{margin:0 0 7px}
strong{font-weight:700}
code{background:#f0e9e0;padding:1px 5px;border-radius:4px;font-size:.92em}
.cta{display:inline-block;margin:6px 8px 6px 0;padding:11px 20px;background:var(--accent);color:#fff;text-decoration:none;border-radius:8px;font:600 16px/1 system-ui,sans-serif}
.cta:hover{background:#8b4a34}
.table-wrap{overflow-x:auto;margin:0 0 18px}
table{border-collapse:collapse;width:100%;font:15px/1.5 system-ui,sans-serif}
th,td{border:1px solid var(--line);padding:9px 11px;text-align:left;vertical-align:top}
th{background:#f3ece3}
footer{margin-top:44px;padding-top:18px;border-top:1px solid var(--line);color:var(--muted);font:14px/1.6 system-ui,sans-serif}
</style></head>
<body><div class="wrap">
${h1 ? `<h1>${h1}</h1>` : ""}
${withoutH1.replace(/<h1>[\s\S]*?<\/h1>/g, "")}
<footer>Студия перманентного макияжа, Брест, ул. Ленина, 22, каб. 39 · ежедневно 9:00–21:00 по записи · мастер Екатерина Логвинюк</footer>
</div></body></html>`;
}

function qaMetrics(html) {
  const h1Count = (html.match(/<h1[\s>]/gi) || []).length;
  const imgWithoutAlt = (html.match(/<img(?=[\s/>])(?![^>]*\salt=)/gi) || []).length;
  const linksWithoutHref = (html.match(/<a(?=[\s/>])(?![^>]*\shref=)/gi) || []).length;
  const inlineJsCount = (html.match(/<[^>]+\son[a-z]+\s*=/gi) || []).length + (html.match(/<script[\s>]/gi) || []).length;
  return { h1Count, imgWithoutAlt, linksWithoutHref, inlineJsCount, bytes: Buffer.byteLength(html), blockers: [] };
}

// ---------------------------------------------------------------- ремонт
function repairContent(ctx, violations) {
  const changes = [];
  let md = ctx.draftMarkdown;

  const forKey = violations.some((v) => v.id === "key-count");
  if (forKey) {
    const pool = readText(path.join(MAT, "фразы-ключа.md"))
      .split("\n").map((l) => l.trim()).filter((l) => l.startsWith("- ")).map((l) => l.slice(2).trim());
    let used = ctx.repairUsedKeySentences || 0;
    const need = policy.keyMin - draftMetrics(md).keyCount;
    for (let i = 0; i < need && used < pool.length; i++, used++) {
      md += "\n\n" + pool[used];
      changes.push(`Добавлена фраза с ключом: «${clamp(pool[used], 70)}»`);
    }
    ctx.repairUsedKeySentences = used;
  }

  if (violations.some((v) => v.id === "volume-min")) {
    const pool = readText(path.join(MAT, "абзацы-объёма.md"))
      .split(/\n{2,}/).map((p) => p.trim()).filter((p) => p && !p.startsWith("#"));
    let used = ctx.repairUsedParagraphs || 0;
    let guardLoop = 0;
    while (draftMetrics(md).wordCount < policy.wordsMin && used < pool.length && guardLoop++ < 12) {
      md += "\n\n" + pool[used];
      changes.push(`Добавлен абзац объёма (${wordsOf(stripMd(pool[used])).length} слов)`);
      used++;
    }
    ctx.repairUsedParagraphs = used;
  }

  if (violations.some((v) => v.id === "duplicates")) {
    const seen = new Set();
    const kept = [];
    for (const p of paragraphsOf(md)) {
      const t = stripMd(p).replace(/\s+/g, " ").trim().toLowerCase();
      if (wordsOf(t).length >= 6 && seen.has(t)) { changes.push(`Удалён повтор абзаца: «${clamp(p, 60)}»`); continue; }
      seen.add(t); kept.push(p);
    }
    md = kept.join("\n\n");
  }

  if (violations.some((v) => v.id === "stoplist")) {
    const before = md;
    for (const w of GRAPH.stopList) {
      md = md.replace(new RegExp("\\b" + w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\b", "gi"), "");
    }
    if (md !== before) changes.push("Убраны обещания из стоп-листа");
  }

  ctx.draftMarkdown = md;
  return changes;
}

function repairSeo(ctx, violations) {
  const changes = [];
  if (violations.some((v) => v.id === "key-in-lead")) {
    const lead = "Волосковая техника бровей в Бресте — это перманентный макияж, при котором мастер прорисовывает отдельные штрихи аппаратом, а не заливает бровь сплошным цветом.";
    const lines = ctx.draftMarkdown.split("\n");
    const i = lines.findIndex((l) => /^#\s+/.test(l));
    lines.splice(i + 1, 0, "", lead);
    ctx.draftMarkdown = lines.join("\n");
    changes.push("В начало текста добавлен лид с ключом (первые 100 слов)");
  }
  if (violations.some((v) => v.id === "title-length")) {
    ctx.seoMeta.title = "Волосковая техника бровей в Бресте — перманентный макияж 190 BYN";
    changes.push(`Title переписан: ${ctx.seoMeta.title.length} символов`);
  }
  if (violations.some((v) => v.id === "description-length")) {
    ctx.seoMeta.description = "Аппаратная волосковая техника бровей в Бресте: 2,5 часа, 190 BYN, коррекция 90 BYN отдельно. Мастер Екатерина Логвинюк, запись по звонку.";
    changes.push(`Description переписан: ${ctx.seoMeta.description.length} символов`);
  }
  if (violations.some((v) => v.id === "avg-sentence")) {
    const parts = ctx.draftMarkdown.split(/(?<=[.!?])\s+/);
    let fixed = 0;
    const out = parts.map((s) => {
      const w = wordsOf(s).length;
      if (w <= 22 || fixed > 20) return s;
      const comma = s.indexOf(", ", Math.floor(s.length * 0.35));
      if (comma < 0) return s;
      fixed++;
      const head = s.slice(0, comma) + ".";
      const tail = s.slice(comma + 2);
      return head + " " + tail.charAt(0).toUpperCase() + tail.slice(1);
    });
    ctx.draftMarkdown = out.join(" ");
    if (fixed) changes.push(`Разбито длинных предложений: ${fixed}`);
  }
  if (violations.some((v) => v.id === "seo-score") && !changes.length) {
    changes.push("Балл добрается за счёт лида и title — отдельных правок не потребовалось");
  }
  return changes;
}

function repairOutline(ctx, violations) {
  const changes = [];
  let md = ctx.draftMarkdown;
  if (violations.some((v) => v.id === "h1-key" || v.id === "h1-length")) {
    const h1 = ctx.topic && wordsOf(ctx.topic).length <= 9 ? ctx.topic : "Волосковая техника бровей в Бресте";
    md = md.replace(/^#\s+.*$/m, "# " + h1);
    changes.push(`H1 переписан: «${h1}» (${h1.length} символов, ключ внутри)`);
  }
  if (violations.some((v) => v.id === "required-sections")) {
    const st = structureMetrics(md);
    const stubs = {
      "Цена": "### Цена и что входит\n\nПервичная процедура — 190 BYN, коррекция — 90 BYN отдельно. Точный состав услуги подтверждает мастер.",
      "Вопросы": "### Частые вопросы\n\nСколько стоит процедура и сколько она длится — коротко: 190 BYN и около 2,5 часов.",
      "Отзывы": "### Отзывы\n\nБлок отзывов собирается только из подтверждённых отзывов студии.",
      "Мастер": "### Мастер\n\nПроцедуру выполняет мастер студии; стаж и сертификаты публикуются после подтверждения.",
    };
    for (const miss of st.missingSections) {
      if (stubs[miss]) { md += "\n\n" + stubs[miss]; changes.push(`Добавлен раздел «${miss}»`); }
    }
  }
  if (violations.some((v) => v.id === "sections-count")) {
    md += "\n\n### Как записаться\n\nЗапись по телефону студии или через форму на сайте — контакты подтверждает владелец.";
    changes.push("Добавлен раздел «Как записаться»");
  }
  ctx.draftMarkdown = md;
  return changes;
}

// ---------------------------------------------------------------- проверки
function evalChecks(node, ctx) {
  return (node.checks || []).map((c) => {
    const raw = resolvePath(ctx, c.path);
    let norm = c.params?.value;
    if (typeof norm === "string" && norm.startsWith("@")) norm = policy[norm.slice(1)];
    let fact, ok = false;
    switch (c.op) {
      case "gte": fact = Number(raw); ok = fact >= Number(norm); break;
      case "lte": fact = Number(raw); ok = fact <= Number(norm); break;
      case "eq": fact = raw; ok = raw === norm; break;
      case "inRange": fact = Number(raw); ok = fact >= c.params.min && fact <= c.params.max; norm = `${c.params.min}–${c.params.max}`; break;
      case "lengthGte": fact = Array.isArray(raw) ? raw.length : Number(raw); ok = fact >= Number(norm); break;
      case "lengthLte": fact = Array.isArray(raw) ? raw.length : Number(raw); ok = fact <= Number(norm); break;
      default: fact = raw; ok = false;
    }
    if (Array.isArray(fact)) fact = fact.length ? fact.slice(0, 3).join("; ") : "—";
    return {
      id: c.id, label: c.label, op: c.op, path: c.path,
      fact, norm: norm === undefined ? "—" : norm, ok: !!ok,
      remedy: c.remedy, policyDriven: typeof c.params?.value === "string" && String(c.params.value).startsWith("@"),
    };
  });
}

// ---------------------------------------------------------------- состояние прогона
function newRun(topic) {
  const id = "run-" + crypto.randomBytes(4).toString("hex");
  const ms = nowMs();
  return {
    run: {
      id, pipelineSlug: POLICY_SLUG, topic, status: "queued", currentNodeId: null,
      input: { topic, pace: OPT.pace, skipResearch: OPT.skipResearch || policy.skipResearch },
      ctx: { brief: { topic, city: GRAPH.city, slug: slugify(topic), skipResearch: OPT.skipResearch || policy.skipResearch } },
      output: null, metrics: null, error: null,
      startedAt: null, finishedAt: null, createdAt: ms, updatedAt: ms,
      provider: "local", seq: 0, eventSeq: 0, pace: OPT.pace,
      repairLoops: { outline: 0, content: 0, seo: 0, layout: 0 },
    },
    steps: [],
    events: [],
    page: null,
  };
}

function loadRun(id) {
  const p = path.join(RUNS_DIR, id + ".json");
  if (!fs.existsSync(p)) throw new Error("Прогон не найден: " + id);
  return JSON.parse(readText(p));
}

function saveRun(state) {
  state.run.updatedAt = nowMs();
  fs.writeFileSync(path.join(RUNS_DIR, state.run.id + ".json"), JSON.stringify(state, null, 2));
  rebuildData();
}

function rebuildData() {
  const files = fs.readdirSync(RUNS_DIR).filter((f) => f.endsWith(".json"));
  const runs = files.map((f) => {
    try { return JSON.parse(readText(path.join(RUNS_DIR, f))); } catch { return null; }
  }).filter(Boolean).sort((a, b) => b.run.createdAt - a.run.createdAt).slice(0, 5);

  // не дублируем HTML: опубликованным прогонам хватает page.html, старым — не нужен вовсе
  runs.forEach((r, i) => {
    if (!r.run.ctx) return;
    if (r.run.ctx.html && (r.page || i > 2)) delete r.run.ctx.html;
    delete r.run.ctx.draftMarkdown; // канве хватает метрик и HTML
  });
  const pages = fs.existsSync(PAGES_DIR)
    ? fs.readdirSync(PAGES_DIR).filter((f) => f.endsWith(".html")).map((f) => ({
        slug: f.replace(/\.html$/, ""),
        title: (readText(path.join(PAGES_DIR, f)).match(/<title>([^<]*)<\/title>/) || [, f])[1],
        size: fs.statSync(path.join(PAGES_DIR, f)).size,
      }))
    : [];
  const payload = { graph: GRAPH, runs, pages, generatedAt: nowMs() };
  fs.writeFileSync(path.join(HERE, "данные.js"), "window.ZAVOD = " + JSON.stringify(payload) + ";\n");
}

// ---------------------------------------------------------------- шаги и события
function logEvent(state, level, phase, message, data = null, nodeId = null) {
  state.run.eventSeq += 1;
  state.events.push({ seq: state.run.eventSeq, nodeId, level, phase, message, data, at: nowMs() });
}

function beginStep(state, node, fromNodeId, edgeId, edgeLabel) {
  state.run.seq += 1;
  const attempt = state.steps.filter((s) => s.nodeId === node.id).length + 1;
  const step = {
    id: "st-" + state.run.seq, seq: state.run.seq, nodeId: node.id, nodeName: node.name,
    nodeKind: node.kind, fromNodeId: fromNodeId || null, edgeId: edgeId || null, edgeLabel: edgeLabel || null,
    status: "running", attempt, maxAttempts: node.maxAttempts || 1,
    command: null, output: null, diagnostics: null, note: null,
    durationMs: 0, startedAt: nowMs(), finishedAt: null,
  };
  state.steps.push(step);
  state.run.currentNodeId = node.id;
  logEvent(state, "info", node.kind, `Старт: ${node.name}${attempt > 1 ? ` (попытка ${attempt})` : ""}`, null, node.id);
  return step;
}

function endStep(state, step, patch) {
  Object.assign(step, patch || {});
  step.finishedAt = nowMs();
  step.durationMs = step.finishedAt - step.startedAt;
  state.run.currentNodeId = step.nodeId;
}

// ---------------------------------------------------------------- команда агенту
function renderCommand(node, ctx, patch) {
  const cmd = node.command;
  if (!cmd) return null;
  const lines = [];
  lines.push(`РОЛЬ: ${cmd.role}`);
  lines.push(`СИСТЕМА: ${cmd.system}`);
  lines.push(`ЗАДАЧА: ${cmd.objective}`);
  lines.push(`ОГРАНИЧЕНИЯ:\n${cmd.constraints.map((c) => "— " + c).join("\n")}`);
  lines.push(`КОНТРАКТ ВЫХОДА: ${cmd.output}`);
  lines.push(`ТЕМА: ${ctx.brief?.topic || ctx.topic || ""}`);
  lines.push(`ПОЛИТИКА: ${policy.title} (ключ ≥ ${policy.keyMin}, объём ≥ ${policy.wordsMin}, SEO ≥ ${policy.seoMin}, петель ремонта ${policy.repairLoops})`);
  if (patch && patch.violations?.length) {
    lines.push(`ПАТЧ ПОСЛЕ НАРУШЕНИЯ (${patch.violations.length}):`);
    for (const v of patch.violations) {
      lines.push(`— [${v.id}] ${v.label}: факт ${v.fact}, норма ${v.norm}. Что делать: ${v.remedy}`);
    }
  }
  return {
    role: cmd.role, system: cmd.system, objective: cmd.objective,
    constraints: cmd.constraints, contract: cmd.output,
    provider: "local", model: "детерминированный движок", tokens: null,
    prompt: lines.join("\n\n"),
    patch: patch?.violations?.length ? patch.violations : null,
  };
}

// ---------------------------------------------------------------- исполнение узлов
async function executeNode(state, node) {
  const ctx = state.run.ctx;
  switch (node.id) {
    case "brief": {
      ctx.brief = { ...ctx.brief, topic: state.run.topic, city: GRAPH.city, slug: slugify(state.run.topic), skipResearch: state.run.input.skipResearch };
      return { status: "passed", note: `Тема принята: ${state.run.topic}`, output: ctx.brief, when: "pass" };
    }
    case "research": {
      const facts = readText(path.join(MAT, "факты-студии.md")).split("\n").filter((l) => l.trim().startsWith("- "));
      const gaps = facts.filter((l) => /не подтверждено/i.test(l));
      ctx.research = { factsCount: facts.length, gaps: gaps.length, source: "материалы/факты-студии.md" };
      return { status: "passed", note: `Фактов собрано: ${facts.length}, пробелов: ${gaps.length}`, output: ctx.research, when: "pass" };
    }
    case "outline": {
      if (!ctx.draftMarkdown) ctx.draftMarkdown = loadSourceBody();
      ctx.structure = structureMetrics(ctx.draftMarkdown);
      return { status: "passed", note: `Разделов запланировано: ${ctx.structure.sections.length}`, output: { sections: ctx.structure.sections.map((s) => s.title), h1: ctx.structure.h1 }, when: "pass" };
    }
    case "draft": {
      if (!ctx.draftMarkdown) ctx.draftMarkdown = loadSourceBody();
      ctx.draft = draftMetrics(ctx.draftMarkdown);
      ctx.structure = structureMetrics(ctx.draftMarkdown);
      return { status: "passed", note: `Черновик: ${ctx.draft.wordCount} слов, ключ ${ctx.draft.keyCount}`, output: { wordCount: ctx.draft.wordCount, keyCount: ctx.draft.keyCount, h1: ctx.draft.h1 }, when: "pass" };
    }
    case "seo": {
      if (!ctx.seoMeta) ctx.seoMeta = loadSeoMeta();
      ctx.seo = seoMetrics(ctx.draftMarkdown, ctx.seoMeta);
      return { status: "passed", note: `SEO-балл ${ctx.seo.score}, ключ в лиде: ${ctx.seo.keyInLead ? "да" : "нет"}`, output: { title: ctx.seo.title, score: ctx.seo.score }, when: "pass" };
    }
    case "build": {
      ctx.html = buildHtml(ctx.draftMarkdown, ctx.seo || seoMetrics(ctx.draftMarkdown, ctx.seoMeta || loadSeoMeta()), ctx);
      ctx.qa = qaMetrics(ctx.html);
      return { status: "passed", note: `HTML собран: ${ctx.qa.bytes} байт, h1: ${ctx.qa.h1Count}`, output: { bytes: ctx.qa.bytes, h1Count: ctx.qa.h1Count }, when: "pass" };
    }
    case "repair": {
      const route = ctx.route || "content";
      const violations = (ctx.lastGuard?.violations || []);
      const patch = {
        violations,
        stepId: null,
      };
      let changes = [];
      if (route === "content") changes = repairContent(ctx, violations);
      else if (route === "seo") changes = repairSeo(ctx, violations);
      else if (route === "outline") changes = repairOutline(ctx, violations);
      else if (route === "layout") {
        ctx.html = buildHtml(ctx.draftMarkdown, ctx.seo, ctx);
        changes = ["HTML пересобран после правки разметки"];
      }
      ctx.draft = draftMetrics(ctx.draftMarkdown);
      ctx.structure = structureMetrics(ctx.draftMarkdown);
      const command = renderCommand(node, ctx, patch);
      return {
        status: "passed",
        note: `Маршрут «${route}»: правок ${changes.length}. ${changes.slice(0, 2).join("; ")}`,
        output: { route, changes },
        command,
        when: "pass",
      };
    }
    case "publish": {
      const slug = ctx.brief.slug;
      const file = path.join(PAGES_DIR, slug + ".html");
      fs.writeFileSync(file, ctx.html);
      const page = {
        id: "pg-" + slug, runId: state.run.id, slug, title: (ctx.seo?.title) || h1Of(ctx.draftMarkdown),
        status: "published", html: ctx.html, meta: { description: ctx.seo?.description, key: KEY, words: ctx.draft.wordCount },
        createdAt: nowMs(),
      };
      state.page = page;
      ctx.published = { slug, path: path.relative(REPO, file), bytes: Buffer.byteLength(ctx.html) };
      return { status: "passed", note: `Опубликовано: /p/${slug}`, output: ctx.published, when: "pass", terminal: true };
    }
    case "rejected": {
      return { status: "failed", note: `Отклонено: ${ctx.rejectReason || "петли ремонта исчерпаны"}`, output: null, when: "fail", terminal: true };
    }
    default: {
      return { status: "passed", note: "Узел без обработчика", output: null, when: "pass" };
    }
  }
}

// ---------------------------------------------------------------- выбор ребра
function pickEdge(node, result, ctx) {
  const all = GRAPH.edges.filter((e) => e.from === node.id);
  const byWhen = all.filter((e) => e.when === (result.when || "pass"));
  if (!byWhen.length) return null;
  if (result.status === "blocked") {
    return byWhen.find((e) => e.kind === "exit") || byWhen[0];
  }
  if (byWhen.length === 1) return byWhen[0];
  const routeEdge = byWhen.find((e) => e.route && e.route === ctx.route);
  return routeEdge || byWhen.find((e) => e.kind === "main") || byWhen[0];
}

// ---------------------------------------------------------------- главный цикл
async function runLoop(state, startNodeId, resume) {
  const ctx = state.run.ctx;
  let node = NODE.get(startNodeId);
  let prevEdge = resume?.edge || null;
  let fromNodeId = resume?.fromNodeId || null;

  state.run.status = "running";
  if (!state.run.startedAt) state.run.startedAt = nowMs();
  logEvent(state, "system", "run", `Прогон пошёл: политика «${policy.title}», темп ${OPT.pace}×, движок локальный`, { policy: POLICY_SLUG }, startNodeId);
  saveRun(state);

  while (node) {
    if (state.run.seq >= policy.maxSteps) {
      state.run.status = "failed";
      state.run.error = "Бюджет шагов исчерпан (maxSteps=" + policy.maxSteps + ")";
      logEvent(state, "error", "run", state.run.error, null, node.id);
      break;
    }
    if (fs.existsSync(path.join(RUNS_DIR, state.run.id + ".cancel"))) {
      state.run.status = "canceled";
      state.run.error = "Отменено владельцем";
      logEvent(state, "warn", "run", "Прогон отменён", null, node.id);
      break;
    }

    // проезд по ребру между шагами
    if (prevEdge) await sleep(Math.round(320 / OPT.pace));

    const step = beginStep(state, node, fromNodeId, prevEdge?.id, prevEdge?.label);
    await sleep(Math.round((node.typicalMs || 500) / OPT.pace));

    let result;
    const skip = node.skipIf && resolvePath(ctx, node.skipIf);
    if (skip) {
      result = { status: "skipped", note: node.skipReason || "Пропущено по условию", output: { skipped: true }, when: "pass", durationMs: null };
      logEvent(state, "skip", node.kind, `Пропуск: ${node.name} — ${result.note}`, { skipIf: node.skipIf }, node.id);
    } else if (node.kind === "guard") {
      const results = evalChecks(node, ctx);
      const violations = results.filter((r) => !r.ok);
      const route = node.route || "content";
      ctx.lastGuard = { nodeId: node.id, route, results, violations };
      if (violations.length) {
        ctx.repairLoops = ctx.repairLoops || state.run.repairLoops;
        state.run.repairLoops[route] = (state.run.repairLoops[route] || 0) + 1;
        const loops = state.run.repairLoops[route];
        const exhausted = loops >= policy.repairLoops + 1;
        logEvent(state, "guard", node.kind, `Гард «${node.name}»: нарушений ${violations.length}${exhausted ? " — лимит петель исчерпан" : ""}`, { violations: violations.map((v) => ({ id: v.id, fact: v.fact, norm: v.norm })) }, node.id);
        if (exhausted) {
          ctx.route = route;
          ctx.rejectReason = `Гард «${node.name}»: лимит петель ремонта ${policy.repairLoops} исчерпан, остались нарушения: ${violations.map((v) => v.label).join("; ")}`;
          result = { status: "blocked", note: ctx.rejectReason, output: { results }, diagnostics: { route, checks: results, violations }, when: "fail" };
        } else {
          ctx.route = route;
          result = { status: "failed", note: `Нарушено проверок: ${violations.length}. Петля ремонта ${loops}/${policy.repairLoops}`, output: { results }, diagnostics: { route, checks: results, violations }, when: "fail" };
        }
      } else {
        logEvent(state, "guard", node.kind, `Гард «${node.name}»: все ${results.length} проверок пройдены`, { passed: results.length }, node.id);
        result = { status: "passed", note: `Все ${results.length} проверок пройдены`, output: { results }, diagnostics: { route, checks: results, violations: [] }, when: "pass" };
      }
    } else if (node.kind === "approval") {
      const decided = resume?.decision || (OPT.autoApprove ? "approve" : null);
      if (!decided) {
        endStep(state, step, { status: "waiting", note: "Ждём решения человека: одобрить или вернуть в ремонт", output: { waiting: true } });
        state.run.status = "waiting_approval";
        state.run.currentNodeId = node.id;
        state.run.pending = { nodeId: node.id, edgeId: prevEdge?.id || null, fromNodeId: fromNodeId || null };
        logEvent(state, "warn", "approval", "Прогон остановлен: ждём апрува человека", { runId: state.run.id }, node.id);
        saveRun(state);
        return { waiting: true };
      }
      const ok = decided === "approve";
      result = {
        status: ok ? "passed" : "failed",
        note: `Решение человека: ${ok ? "одобрено" : "возврат в ремонт"}${OPT.comment ? ` — «${OPT.comment}»` : ""}`,
        output: { decision: decided, comment: OPT.comment || null },
        command: renderCommand(node, ctx, null),
        when: ok ? "pass" : "fail",
      };
      if (!ok) ctx.rejectReason = "Владелец вернул текст на доработку: " + (OPT.comment || "без комментария");
      logEvent(state, ok ? "success" : "warn", "approval", result.note, null, node.id);
    } else {
      result = await executeNode(state, node);
      if (node.command) result.command = result.command || renderCommand(node, ctx, null);
      logEvent(state, result.status === "failed" ? "error" : "success", node.kind, `${node.name}: ${result.note}`, null, node.id);
    }

    endStep(state, step, {
      status: result.status, note: result.note, output: result.output || null,
      diagnostics: result.diagnostics || null,
      command: result.command || (node.command ? renderCommand(node, ctx, null) : null),
    });
    saveRun(state);

    if (result.terminal) {
      state.run.status = result.status === "failed" ? "failed" : "succeeded";
      if (result.status === "failed") state.run.error = result.note;
      break;
    }

    const edge = pickEdge(node, result, ctx);
    if (!edge) {
      state.run.status = "failed";
      state.run.error = `Тупик: у узла «${node.name}» нет исходящего ребра для исхода ${result.when}`;
      logEvent(state, "error", "run", state.run.error, null, node.id);
      break;
    }
    step.edgeId = edge.id;
    step.edgeLabel = edge.label || null;
    logEvent(state, "info", "edge", `Переход: ${node.name} → ${NODE.get(edge.to).name}${edge.label ? ` (${edge.label})` : ""}`, { edgeId: edge.id, kind: edge.kind, when: edge.when }, node.id);
    fromNodeId = node.id;
    prevEdge = edge;
    node = NODE.get(edge.to);
    saveRun(state);
  }

  state.run.finishedAt = nowMs();
  state.run.status = state.run.status === "running" ? "succeeded" : state.run.status;
  const counts = state.steps.reduce((acc, s) => { acc[s.status] = (acc[s.status] || 0) + 1; return acc; }, {});
  state.run.metrics = {
    steps: state.steps.length,
    retries: state.steps.filter((s) => s.attempt > 1).length,
    skipped: counts.skipped || 0,
    guardFails: state.steps.filter((s) => s.diagnostics?.violations?.length).length,
    repairLoops: Object.values(state.run.repairLoops || {}).reduce((a, b) => a + b, 0),
    durationMs: state.run.finishedAt - state.run.startedAt,
    provider: "local",
  };
  state.run.output = state.page ? { slug: state.page.slug, title: state.page.title } : { words: state.run.ctx?.draft?.wordCount || 0, keyCount: state.run.ctx?.draft?.keyCount || 0 };
  logEvent(state, state.run.status === "succeeded" ? "success" : state.run.status === "canceled" ? "warn" : "error",
    "run", `Прогон завершён: ${state.run.status}`, state.run.metrics, null);
  saveRun(state);
  return { waiting: false };
}

// ---------------------------------------------------------------- команды CLI
async function main() {
  if (argv.includes("--rebuild")) {
    rebuildData();
    console.log("[данные] данные.js пересобраны");
    return;
  }

  if (OPT.cancel) {
    const st = loadRun(OPT.cancel);
    if (st.run.status === "waiting_approval" || st.run.status === "queued" || st.run.status === "running") {
      fs.writeFileSync(path.join(RUNS_DIR, OPT.cancel + ".cancel"), "1");
      st.run.status = "canceled";
      st.run.error = "Отменено владельцем";
      st.run.finishedAt = nowMs();
      logEvent(st, "warn", "run", "Прогон отменён владельцем", null, null);
      saveRun(st);
      console.log(`[отмена] ${OPT.cancel}`);
    } else {
      console.log(`[отмена] прогон уже в статусе ${st.run.status}`);
    }
    return;
  }

  if (OPT.delete) {
    for (const p of [path.join(RUNS_DIR, OPT.delete + ".json"), path.join(RUNS_DIR, OPT.delete + ".cancel")]) {
      if (fs.existsSync(p)) fs.unlinkSync(p);
    }
    rebuildData();
    console.log(`[удаление] ${OPT.delete}`);
    return;
  }

  if (OPT.resume) {
    const st = loadRun(OPT.resume);
    const waitingStep = st.steps.find((s) => s.status === "waiting");
    if (!waitingStep) throw new Error("В прогоне нет шага, ожидающего решения");
    const decision = OPT.decision === "reject" ? "reject" : "approve";
    const ok = decision === "approve";
    awaitingDecision = null;
    const pending = st.run.pending || { nodeId: waitingStep.nodeId, edgeId: waitingStep.edgeId, fromNodeId: waitingStep.fromNodeId };
    Object.assign(waitingStep, {
      status: ok ? "passed" : "failed",
      note: `Решение человека: ${ok ? "одобрено" : "возврат в ремонт"}${OPT.comment ? ` — «${OPT.comment}»` : ""}`,
      output: { decision, comment: OPT.comment || null },
      finishedAt: nowMs(),
    });
    waitingStep.durationMs = waitingStep.finishedAt - waitingStep.startedAt;
    if (!ok) st.run.ctx.rejectReason = "Владелец вернул текст на доработку: " + (OPT.comment || "без комментария");
    logEvent(st, ok ? "success" : "warn", "approval", waitingStep.note, { decision }, waitingStep.nodeId);
    st.run.status = "running";
    saveRun(st);

    const edge = GRAPH.edges.find((e) => e.id === pending.edgeId && (ok ? e.when === "pass" : e.when === "fail"))
      || GRAPH.edges.find((e) => e.from === pending.nodeId && e.when === (ok ? "pass" : "fail"));
    if (!edge) throw new Error("Не найдено ребро после апрува");
    st.run.pending = null;
    const res = await runLoop(st, edge.to, { edge, fromNodeId: pending.nodeId, decision });
    if (!res.waiting) printSummary(st);
    return;
  }

  const state = newRun(OPT.topic);
  rebuildData();
  const res = await runLoop(state, GRAPH.startNode, null);
  printSummary(state);
}

let awaitingDecision = null;

function printSummary(state) {
  const r = state.run;
  console.log("");
  console.log(`прогон      ${r.id}  (политика ${r.pipelineSlug})`);
  console.log(`статус      ${r.status}${r.error ? " — " + r.error : ""}`);
  console.log(`шагов       ${state.steps.length}, петель ремонта ${Object.values(r.repairLoops || {}).reduce((a, b) => a + b, 0)}, пропусков ${state.steps.filter((s) => s.status === "skipped").length}`);
  console.log(`метрики     ${JSON.stringify(r.metrics)}`);
  if (state.page) console.log(`страница    публикации/${state.page.slug}.html  → /p/${state.page.slug}`);
  console.log(`данные      данные.js обновлены — откройте канва.html`);
  if (r.status === "waiting_approval") {
    console.log("");
    console.log("ЖДЁМ РЕШЕНИЯ. Одобрить:  node Инструменты/Канва-прогона/движок.mjs --resume " + r.id + " --decision approve --comment \"годно\"");
    console.log("Вернуть:                  node Инструменты/Канва-прогона/движок.mjs --resume " + r.id + " --decision reject --comment \"переписать первый экран\"");
  }
}

main().catch((e) => {
  console.error("Ошибка движка:", e.message);
  process.exitCode = 1;
});
