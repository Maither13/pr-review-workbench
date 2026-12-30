import { useEffect, useState } from "react";

export interface HighlightToken {
  content: string;
  color?: string;
}

export type HighlightedLine = HighlightToken[];

const EXT_TO_LANG: Record<string, string> = {
  py: "python",
  pyi: "python",
  ts: "typescript",
  tsx: "tsx",
  js: "javascript",
  jsx: "jsx",
  mjs: "javascript",
  cjs: "javascript",
  json: "json",
  sh: "shellscript",
  bash: "shellscript",
  yml: "yaml",
  yaml: "yaml",
  css: "css",
  html: "html",
  md: "markdown",
  sql: "sql",
  c: "c",
  cpp: "cpp",
};

const MAX_HIGHLIGHT_CHARS = 180_000;
const MAX_HIGHLIGHT_LINES = 2500;

export function detectLangFromPath(path: string): string | null {
  const clean = path.split("?")[0].trim().toLowerCase();
  const base = clean.split("/").pop() ?? "";
  const dot = base.lastIndexOf(".");
  if (dot < 0) return null;
  const ext = base.slice(dot + 1);
  return EXT_TO_LANG[ext] ?? null;
}

type ShikiWebModule = typeof import("shiki/bundle/web");
type HighlighterInstance = Awaited<ReturnType<ShikiWebModule["createHighlighter"]>>;

let highlighterPromise: Promise<HighlighterInstance> | null = null;
const loadedLangs = new Set<string>();

async function getHighlighterFor(lang: string): Promise<HighlighterInstance | null> {
  try {
    if (!highlighterPromise) {
      highlighterPromise = import("shiki/bundle/web").then((mod) =>
        mod.createHighlighter({
          themes: ["github-dark-default"],
          langs: ["python", "typescript", "javascript", "json"],
        })
      );
      loadedLangs.add("python");
      loadedLangs.add("typescript");
      loadedLangs.add("javascript");
      loadedLangs.add("json");
    }
    const hl = await highlighterPromise;
    if (!loadedLangs.has(lang)) {
      await hl.loadLanguage(lang as Parameters<HighlighterInstance["loadLanguage"]>[0]);
      loadedLangs.add(lang);
    }
    return hl;
  } catch {
    return null;
  }
}

/** Lazily tokenize code lines with Shiki web bundle; returns null until ready or if unsupported. */
export function useHighlightedLines(code: string, pathHint: string): HighlightedLine[] | null {
  const [tokens, setTokens] = useState<HighlightedLine[] | null>(null);

  useEffect(() => {
    const lang = detectLangFromPath(pathHint);
    if (!lang || !code || code.length > MAX_HIGHLIGHT_CHARS) {
      setTokens(null);
      return;
    }
    const lineCount = code.split("\n").length;
    if (lineCount > MAX_HIGHLIGHT_LINES) {
      setTokens(null);
      return;
    }

    let cancelled = false;
    void getHighlighterFor(lang).then((hl) => {
      if (cancelled || !hl) return;
      try {
        const res = hl.codeToTokens(code, {
          lang: lang as Parameters<HighlighterInstance["codeToTokens"]>[1]["lang"],
          theme: "github-dark-default",
        });
        if (!cancelled) {
          setTokens(
            res.tokens.map((line) =>
              line.map((tok) => ({
                content: tok.content,
                color: tok.color,
              }))
            )
          );
        }
      } catch {
        if (!cancelled) setTokens(null);
      }
    });

    return () => {
      cancelled = true;
    };
  }, [code, pathHint]);

  return tokens;
}
