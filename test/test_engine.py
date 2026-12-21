"""The bundled game engine and its demos must compile."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from main import compile_source

ROOT = Path(__file__).resolve().parent.parent


class EngineTests(unittest.TestCase):
    def compile(self, source: Path) -> Path:
        # Demo .wav files are generated, not kept in git.
        sounds = ROOT / "examples" / "sounds"
        if not (sounds / "shot.wav").is_file():
            import subprocess
            import sys
            subprocess.run(
                [sys.executable, str(sounds / "make_sounds.py")], check=True
            )
        directory = tempfile.mkdtemp()
        output = Path(directory) / "game.sb3"
        compile_source(source, output)
        self.assertTrue(output.is_file())
        return output

    def test_fps_demo_compiles(self):
        self.compile(ROOT / "examples" / "fps_demo.nc")


    def test_fps_spawn_is_not_inside_a_wall(self):
        # Regression: the player used to spawn at (2.5, 2.5), which is a
        # wall cell in the demo map, so WASD movement was always blocked.
        source = (ROOT / "examples" / "fps_demo.nc").read_text(encoding="utf-8")
        map_s = re.search(r'let map_s: string = "([0-9]+)"', source).group(1)
        width = 14
        spawns = re.findall(r"\bpx = ([0-9.]+);\s*py = ([0-9.]+);", source)
        field = re.search(
            r"let px: number = ([0-9.]+);\s*let py: number = ([0-9.]+);", source
        )
        spawns.append(field.groups())
        self.assertTrue(spawns)
        for px_s, py_s in spawns:
            px, py = float(px_s), float(py_s)
            cell = map_s[int(py) * width + int(px)]
            self.assertEqual(cell, "0", f"spawn ({px}, {py}) is inside a wall")
            # Facing east (ang = 0): the cell ahead must be open too.
            ahead = map_s[int(py) * width + int(px) + 1]
            self.assertEqual(ahead, "0", "cell east of spawn is a wall")

    def test_platformer_demo_compiles(self):
        self.compile(ROOT / "examples" / "platformer_demo.nc")

    def test_engine_minimal_game_compiles(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "game.nc"
            engine = (ROOT / "engine" / "engine.nc").as_posix()
            source.write_text(f"""
                import "{engine}";
                import "{engine}";
                sprite Main {{
                    @unwarp
                    fn main() -> int {{
                        eng_init();
                        eng_map_set("111101111", 3, 3, 32);
                        eng_ray_map_set("111101111", 3, 3);
                        let id: int = eng_ent_spawn(1, 0, 0, 1, 0, 3, 0);
                        while eng_frame() < 3 {{
                            eng_frame_begin();
                            eng_ent_update();
                            eng_part_spawn(0, 0, 2, 3, 10, "#ffffff", 4);
                            eng_part_update(0);
                            eng_clear("#000000");
                            eng_map_draw();
                            eng_part_draw2d();
                            eng_text(-200, 160, 3, "#ffffff", "SCORE 100");
                            if eng_key_pressed("space") {{ eng_shake(4); }}
                        }}
                        return id;
                    }}
                }}
            """, encoding="utf-8")
            self.compile(source)


if __name__ == "__main__":
    unittest.main()
