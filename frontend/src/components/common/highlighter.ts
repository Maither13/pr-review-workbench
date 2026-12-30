import { useEffect, useMemo, useState } from "react";
import { createHighlighterCoreSync, type HighlighterCore, type LanguageInput } from "shiki/core";
import { createJavaScriptRegexEngine } from "shiki/engine/javascript";
import langJavaScript from "shiki/langs/javascript.mjs";
import langJson from "shiki/langs/json.mjs";
import langPython from "shiki/langs/python.mjs";
import langTypeScript from "shiki/langs/typescript.mjs";
import githubDarkDefault from "shiki/themes/github-dark-default.mjs";

export interface HighlightToken {
  content: string;
  color?: string;
}

export type HighlightedLine = HighlightToken[];

export interface HighlightBlock {
  id: string;
  path: string;
  code: string;
}

const THEME_NAME = "github-dark-default";

const EXT_TO_LANG: Record<string, string> = {
  py: "python",
  pyi: "python",
  ts: "typescript",
  mts: "typescript",
  cts: "typescript",
  tsx: "tsx",
  js: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  jsx: "jsx",
  json: "json",
  sh: "shellscript",
  bash: "shellscript",
  zsh: "shellscript",
  yml: "yaml",
  yaml: "yaml",
  css: "css",
  html: "html",
  htm: "html",
  md: "markdown",
  sql: "sql",
  rs: "rust",
  go: "go",
  c: "c",
  h: "c",
  cpp: "cpp",
  cc: "cpp",
  cxx: "cpp",
  hpp: "cpp",
  java: "java",
  toml: "toml",
};

const LAZY_LANG_LOADERS: Record<string, () => Promise<{ default: LanguageInput }>> = {
  tsx: () => import("shiki/langs/tsx.mjs"),
  jsx: () => import("shiki/langs/jsx.mjs"),
  shellscript: () => import("shiki/langs/shellscript.mjs"),
  yaml: () => import("shiki/langs/yaml.mjs"),
  css: () => import("shiki/langs/css.mjs"),
  html: () => import("shiki/langs/html.mjs"),
  markdown: () => import("shiki/langs/markdown.mjs"),
  sql: () => import("shiki/langs/sql.mjs"),
  rust: () => import("shiki/langs/rust.mjs"),
  go: () => import("shiki/langs/go.mjs"),
  c: () => import("shiki/langs/c.mjs"),
  cpp: () => import("shiki/langs/cpp.mjs"),
  java: () => import("shiki/langs/java.mjs"),
  toml: () => import("shiki/langs/toml.mjs"),
};

const MAX_HIGHLIGHT_CHARS = 180_000;
const MAX_HIGHLIGHT_LINES = 2500;

export function detectLangFromPath(path: string): string | null {
  const clean = path.split("?")[0].trim().replace(/\\/g, "/").toLowerCase();
  const base = clean.split("/").pop() ?? "";
  const dot = base.lastIndexOf(".");
  if (dot < 0) return null;
  const ext = base.slice(dot + 1);
  return EXT_TO_LANG[ext] ?? null;
}

let coreInstance: HighlighterCore | null = null;
const loadedLangs = new Set<string>();
const pendingLangLoads = new Map<string, Promise<boolean>>();

/** Pure-JS Shiki core (zero WASM) so highlighting works strictly inside Tauri CSP. */
function getCoreSync(): HighlighterCore | null {
  if (coreInstance) return coreInstance;
  try {
    coreInstance = createHighlighterCoreSync({
      themes: [githubDarkDefault],
      langs: [langPython, langTypeScript, langJavaScript, langJson],
      engine: createJavaScriptRegexEngine({ forgiving: true }),
    });
    loadedLangs.add("python");
    loadedLangs.add("typescript");
    loadedLangs.add("javascript");
    loadedLangs.add("json");
    return coreInstance;
  } catch {
    return null;
  }
}

async function ensureLangLoaded(lang: string): Promise<boolean> {
  const hl = getCoreSync();
  if (!hl) return false;
  if (loadedLangs.has(lang)) return true;

  const existing = pendingLangLoads.get(lang);
  if (existing) return existing;

  const loader = LAZY_LANG_LOADERS[lang];
  if (!loader) return false;

  const task = loader()
    .then(async (mod) => {
      await hl.loadLanguage(mod.default);
      loadedLangs.add(lang);
      return true;
    })
    .catch(() => false)
    .finally(() => {
      pendingLangLoads.delete(lang);
    });

  pendingLangLoads.set(lang, task);
  return task;
}

function tokenizeIfReady(code: string, lang: string | null): HighlightedLine[] | null {
  if (!lang || !code || code.length > MAX_HIGHLIGHT_CHARS) return null;
  if (code.split("\n").length > MAX_HIGHLIGHT_LINES) return null;
  const hl = getCoreSync();
  if (!hl || !loadedLangs.has(lang)) return null;
  try {
    const res = hl.codeToTokens(code, { lang, theme: THEME_NAME });
    return res.tokens.map((line) =>
      line.map((tok) => ({
        content: tok.content,
        color: tok.color,
      }))
    );
  } catch {
    return null;
  }
}

/** Synchronously highlights code if its grammar is already loaded (preloaded: py/ts/js/json). */
export function highlightCodeSync(code: string, pathHint: string): HighlightedLine[] | null {
  return tokenizeIfReady(code, detectLangFromPath(pathHint));
}

/** Synchronously tokenizes core languages and lazily loads extended grammars on demand. */
export function useHighlightedLines(code: string, pathHint: string): HighlightedLine[] | null {
  const lang = useMemo(() => detectLangFromPath(pathHint), [pathHint]);
  const [langTick, setLangTick] = useState(0);

  useEffect(() => {
    if (!lang || !code || loadedLangs.has(lang)) return;
    let cancelled = false;
    void ensureLangLoaded(lang).then((ok) => {
      if (!cancelled && ok) setLangTick((v) => v + 1);
    });
    return () => {
      cancelled = true;
    };
  }, [lang, code]);

  return useMemo(() => {
    void langTick;
    return tokenizeIfReady(code, lang);
  }, [code, lang, langTick]);
}

/** Highlights multiple per-file diff sections, each using its own file extension grammar. */
export function useHighlightedFiles(blocks: HighlightBlock[]): Map<string, HighlightedLine[]> {
  const [langTick, setLangTick] = useState(0);

  const missingLangsKey = useMemo(() => {
    const needed = new Set<string>();
    for (const block of blocks) {
      const lang = detectLangFromPath(block.path);
      if (lang && block.code && !loadedLangs.has(lang)) needed.add(lang);
    }
    return Array.from(needed).sort().join(",");
  }, [blocks]);

  useEffect(() => {
    if (!missingLangsKey) return;
    let cancelled = false;
    const langs = missingLangsKey.split(",");
    void Promise.all(langs.map((l) => ensureLangLoaded(l))).then((results) => {
      if (!cancelled && results.some(Boolean)) setLangTick((v) => v + 1);
    });
    return () => {
      cancelled = true;
    };
  }, [missingLangsKey]);

  return useMemo(() => {
    void langTick;
    const map = new Map<string, HighlightedLine[]>();
    for (const block of blocks) {
      const tokens = tokenizeIfReady(block.code, detectLangFromPath(block.path));
      if (tokens) map.set(block.id, tokens);
    }
    return map;
  }, [blocks, langTick]);
}
