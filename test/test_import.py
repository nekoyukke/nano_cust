"""Tests for top-level ``import "path.nc";`` and partial-sprite merging."""

from __future__ import annotations

import tempfile
import unittest
import zipfile
import json
from pathlib import Path

from main import compile_source, load_program


def write(directory: str, name: str, source: str) -> Path:
    path = Path(directory) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return path


class ImportTests(unittest.TestCase):
    def test_import_merges_sprite_fields_and_functions(self):
        with tempfile.TemporaryDirectory() as directory:
            write(directory, "lib.nc", """
                sprite Main {
                    let counter: int = 40;
                    fn bump() -> int { counter += 1; return counter; }
                }
            """)
            game = write(directory, "game.nc", """
                import "lib.nc";
                sprite Main {
                    fn main() -> int { return bump(); }
                }
            """)
            output = Path(directory) / "game.sb3"
            compile_source(game, output)
            project = json.loads(zipfile.ZipFile(output).read("project.json"))
            targets = [t for t in project["targets"] if t["name"] == "Main"]
            self.assertEqual(len(targets), 1)

    def test_import_relative_to_importing_file_and_diamond_dedup(self):
        with tempfile.TemporaryDirectory() as directory:
            write(directory, "lib/base.nc", """
                sprite Main { fn base() -> int { return 1; } }
            """)
            write(directory, "lib/a.nc", """
                import "base.nc";
                sprite Main { fn a() -> int { return base(); } }
            """)
            write(directory, "lib/b.nc", """
                import "base.nc";
                sprite Main { fn b() -> int { return base(); } }
            """)
            game = write(directory, "game.nc", """
                import "lib/a.nc";
                import "lib/b.nc";
                import "lib/a.nc";
                sprite Main { fn main() -> int { return a() + b(); } }
            """)
            compile_source(game, Path(directory) / "game.sb3")

    def test_circular_import_is_an_error_naming_the_cycle(self):
        with tempfile.TemporaryDirectory() as directory:
            write(directory, "a.nc", 'import "b.nc";\nsprite Main { fn main() -> int { return 0; } }')
            write(directory, "b.nc", 'import "a.nc";\nsprite Other { fn f() -> int { return 1; } }')
            with self.assertRaisesRegex(ValueError, "循環 import"):
                load_program(Path(directory) / "a.nc")

    def test_missing_import_is_an_error_naming_the_path(self):
        with tempfile.TemporaryDirectory() as directory:
            game = write(directory, "game.nc",
                         'import "missing.nc";\nsprite Main { fn main() -> int { return 0; } }')
            with self.assertRaisesRegex(ValueError, "missing\\.nc"):
                load_program(game)

    def test_imported_class_is_usable(self):
        with tempfile.TemporaryDirectory() as directory:
            write(directory, "vec.nc", """
                class Vec {
                    let x: number;
                    fn len2() -> number { return x * x; }
                }
            """)
            game = write(directory, "game.nc", """
                import "vec.nc";
                sprite Main {
                    fn main() -> int {
                        let v: Vec = new Vec;
                        v.x = 3;
                        return v.len2();
                    }
                }
            """)
            compile_source(game, Path(directory) / "game.sb3")

    def test_duplicate_function_after_merge_is_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            write(directory, "lib.nc",
                  "sprite Main { fn f() -> int { return 1; } }")
            game = write(directory, "game.nc", """
                import "lib.nc";
                sprite Main {
                    fn f() -> int { return 2; }
                    fn main() -> int { return f(); }
                }
            """)
            with self.assertRaises(ValueError):
                compile_source(game, Path(directory) / "game.sb3")


if __name__ == "__main__":
    unittest.main()
