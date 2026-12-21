"""Command-line compiler for nano_cust source files."""

from __future__ import annotations

import argparse
import io
import sys
import wave
from dataclasses import fields, is_dataclass
from pathlib import Path

from src.backend.irgen import IRGenerator
from src.frontend.ast import expr as _expr
from src.backend.tosb3 import compile_to_sb3
from src.frontend.ast import stmt as _stmt
from src.frontend.ast.context import Context
from src.frontend.lexer.lexer import Lexer
from src.frontend.parser.parser import Parser
from src.frontend.semantic.collector import Collector
from src.frontend.semantic.resolver import Resolver
from src.utils.error.base import KinakoBaseError


def _parse_file(path: Path) -> _stmt.ProgramStmt:
    source = path.read_text(encoding="utf-8")
    parser = Parser(Lexer(source).tokenize(), source)
    program = parser.parse()
    if parser.error:
        raise ValueError(f"{path}: " + "\n".join(map(str, parser.error)))
    return program


def load_program(source_path: Path) -> _stmt.ProgramStmt:
    """Parse ``source_path`` and expand its ``import`` declarations.

    Imports are a simple merge, not a module system: the imported file's
    top-level ``class``/``sprite`` declarations are spliced in where the
    ``import`` appeared, in one shared namespace (no prefixing).  Two
    ``sprite`` declarations with the same name are merged into one sprite
    (fields and functions are concatenated), which is what lets a library
    such as the game engine add fields and functions to the game's
    ``sprite Main``.  Duplicate class names, and duplicate field/function
    names inside a merged sprite, remain ordinary duplicate-declaration
    errors.

    Paths are resolved relative to the importing file's directory.
    Importing the same file twice (including diamond imports) loads it
    once.  Circular imports are an error naming the cycle.
    """
    loaded: set[Path] = set()

    def expand(path: Path, stack: list[Path]) -> list:
        resolved = path.resolve()
        if resolved in stack:
            cycle = stack[stack.index(resolved):] + [resolved]
            raise ValueError(
                "循環 import が検出されました: "
                + " -> ".join(str(p) for p in cycle)
            )
        if resolved in loaded:
            return []
        loaded.add(resolved)
        program = _parse_file(resolved)
        declarations: list = []
        for instr in program.instr:
            if isinstance(instr, _stmt.ImportNode):
                target = (resolved.parent / instr.source)
                if not target.is_file():
                    raise ValueError(
                        f"{resolved}: import 先が見つかりません: "
                        f"{instr.source!r}（{target} を探しました）"
                    )
                declarations.extend(expand(target, stack + [resolved]))
            else:
                declarations.append(instr)
        return declarations

    declarations = expand(source_path, [])
    # Merge same-name sprites (partial sprites) into the first occurrence.
    merged: list = []
    sprites_by_name: dict[str, _stmt.SpriteDeclStmt] = {}
    for decl in declarations:
        if isinstance(decl, _stmt.SpriteDeclStmt):
            existing = sprites_by_name.get(decl.name.ident)
            if existing is not None:
                existing.fields.extend(decl.fields)
                existing.functions.extend(decl.functions)
                continue
            sprites_by_name[decl.name.ident] = decl
        merged.append(decl)
    return _stmt.ProgramStmt(0, 0, 0, merged)


def collect_sounds(program: _stmt.ProgramStmt, source_dir: Path) -> list[dict]:
    """Embed .wav files named by PlaySound("path.wav") string literals.

    Paths resolve relative to the main source file's directory.  The sound
    is known inside Scratch by the file stem (``sounds/shot.wav`` -> the
    sound ``shot``), so ``PlaySound("shot")`` and a variable holding
    ``"shot"`` play it too.  The same file mentioned twice is embedded
    once; two different files with the same stem are an error.  Only .wav
    is supported.  A literal mention anywhere in the program (even in a
    function that is never called) embeds the file, which is how a game
    declares sounds it later plays by name through a wrapper.
    """
    sounds: list[dict] = []
    by_name: dict[str, Path] = {}

    def visit(node: object) -> None:
        if isinstance(node, _expr.CallExpr) and isinstance(node.call, _expr.Variable):
            if node.call.ident in ("PlaySound", "PlaySoundWait") and node.args:
                arg = node.args[0]
                if isinstance(arg, _expr.StringLiteral) and arg.string.lower().endswith(".wav"):
                    add(arg.string)
        # Walk AST nodes only: symbol objects form cycles and hold no calls.
        if is_dataclass(node) and type(node).__module__.startswith("src.frontend.ast"):
            for field in fields(node):
                if field.name != "sym":
                    visit(getattr(node, field.name))
        elif isinstance(node, (list, tuple)):
            for item in node:
                visit(item)

    def add(relative: str) -> None:
        path = (source_dir / relative).resolve()
        name = path.stem
        if name in by_name:
            if by_name[name] != path:
                raise ValueError(
                    f"サウンド名が衝突しています: {name!r} "
                    f"（{by_name[name]} と {path}）"
                )
            return
        if not path.is_file():
            raise ValueError(
                f"サウンドファイルが見つかりません: {relative!r}（{path} を探しました）"
            )
        data = path.read_bytes()
        try:
            with wave.open(io.BytesIO(data), "rb") as wav:
                rate = wav.getframerate()
                sample_count = wav.getnframes()
        except (wave.Error, EOFError) as error:
            raise ValueError(f"{path}: wavとして読めません: {error}") from error
        by_name[name] = path
        sounds.append({
            "name": name, "data": data,
            "rate": rate, "sample_count": sample_count,
        })

    visit(program)
    return sounds


def compile_source(source_path: Path, output_path: Path, *, check_only: bool = False, force_type: bool = False) -> Path | None:
    """Compile one nano_cust source file, raising ``ValueError`` on diagnostics."""
    source = source_path.read_text(encoding="utf-8")
    context = Context({}, {}, {}, {}, {}, {}, {}, {}, {}, {})
    program = load_program(source_path)
    collector = Collector(program, source, context)
    scope = collector.collect()
    if collector.error:
        raise ValueError("\n".join(map(str, collector.error)))
    resolver = Resolver(program, source, context, scope, force_type=force_type)
    resolver.resolve()
    if resolver.error:
        raise ValueError("\n".join(map(str, resolver.error)))
    sounds = collect_sounds(program, source_path.resolve().parent)
    if check_only:
        return None
    module = IRGenerator(program, source, context).visit()
    return compile_to_sb3(module, output_path, sounds)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="nano_cust",
        description="Compile nano_cust source code into a Scratch 3 project (.sb3).",
    )
    parser.add_argument("input", type=Path, help="input nano_cust source file")
    parser.add_argument(
        "-o", "--output", type=Path,
        help="output .sb3 path (default: input filename with .sb3 extension)",
    )
    parser.add_argument(
        "--check", action="store_true",
        help="parse and type-check only; do not create an .sb3 file",
    )
    parser.add_argument(
        "--force-type", "--forcetype", action="store_true",
        help="allow incompatible scalar types where Scratch coercion is supported",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    source_path: Path = args.input
    if not source_path.is_file():
        print(f"nano_cust: error: input file not found: {source_path}", file=sys.stderr)
        return 1
    output_path: Path = args.output or source_path.with_suffix(".sb3")
    try:
        generated = compile_source(source_path, output_path, check_only=args.check, force_type=args.force_type)
    except (OSError, ValueError, KinakoBaseError) as error:
        print(f"nano_cust: error: {error}", file=sys.stderr)
        return 1
    if args.check:
        print(f"{source_path}: check passed")
    else:
        assert generated is not None
        print(f"{source_path} -> {generated}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
