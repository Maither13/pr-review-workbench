from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class SymbolSpan:
    name: str
    kind: str  # "function" | "async_function" | "class"
    lineno: int
    end_lineno: int


@dataclass(frozen=True)
class FileASTSummary:
    rel_path: str
    imports: tuple[str, ...] = field(default_factory=tuple)
    symbols: tuple[SymbolSpan, ...] = field(default_factory=tuple)
    touched_symbols: tuple[str, ...] = field(default_factory=tuple)
    syntax_error: str | None = None

    def to_prompt_context(self) -> str:
        if self.syntax_error:
            return f"[{self.rel_path}] AST parse failed: {self.syntax_error}"
        sym_desc = ", ".join(
            f"{s.kind}:{s.name}(L{s.lineno}-L{s.end_lineno})" for s in self.symbols[:12]
        ) or "none"
        imp_desc = ", ".join(self.imports[:12]) or "none"
        touched = ", ".join(self.touched_symbols) or "module-level"
        return (
            f"[{self.rel_path}] imports=[{imp_desc}] | symbols=[{sym_desc}] | touched=[{touched}]"
        )


def analyze_python_source(
    rel_path: str,
    source: str,
    changed_lines: tuple[int, ...] = (),
) -> FileASTSummary:
    """Extract Python imports, top-level/nested symbols, and impacted symbols via stdlib AST."""
    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        return FileASTSummary(rel_path=rel_path, syntax_error=f"Line {exc.lineno}: {exc.msg}")

    imports: list[str] = []
    symbols: list[SymbolSpan] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                imports.append(f"{module}.{alias.name}".strip("."))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            kind = (
                "class"
                if isinstance(node, ast.ClassDef)
                else ("async_function" if isinstance(node, ast.AsyncFunctionDef) else "function")
            )
            end_lineno = getattr(node, "end_lineno", None) or node.lineno
            symbols.append(
                SymbolSpan(name=node.name, kind=kind, lineno=node.lineno, end_lineno=end_lineno)
            )

    symbols.sort(key=lambda s: (s.lineno, s.end_lineno))
    unique_imports = tuple(dict.fromkeys(imports))

    touched: list[str] = []
    if changed_lines:
        for sym in symbols:
            if any(sym.lineno <= line <= sym.end_lineno for line in changed_lines):
                touched.append(sym.name)
    else:
        touched = [sym.name for sym in symbols[:6]]

    return FileASTSummary(
        rel_path=rel_path,
        imports=unique_imports,
        symbols=tuple(symbols),
        touched_symbols=tuple(dict.fromkeys(touched)),
    )


def analyze_repo_files(
    repo_root: Path,
    file_line_map: dict[str, tuple[int, ...]],
) -> dict[str, FileASTSummary]:
    """Analyze changed Python files inside repo_root safely."""
    resolved_root = repo_root.resolve()
    results: dict[str, FileASTSummary] = {}

    for rel_path, changed_lines in file_line_map.items():
        if not rel_path.endswith(".py"):
            continue
        candidate = (resolved_root / rel_path).resolve()
        if not candidate.is_relative_to(resolved_root) or not candidate.is_file():
            continue
        source = candidate.read_text(encoding="utf-8", errors="replace")
        results[rel_path] = analyze_python_source(rel_path, source, changed_lines=changed_lines)

    return results
