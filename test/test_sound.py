"""Music-extension builtins and .wav embedding."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path

from main import compile_source


def write_wav(path: Path, samples: int = 2205, rate: int = 22050) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"".join(struct.pack("<h", 1000) for _ in range(samples)))


class SoundTests(unittest.TestCase):
    def compile(self, directory: str, body: str) -> dict:
        source = Path(directory) / "game.nc"
        source.write_text(
            f"sprite Main {{ fn main() -> int {{ {body} return 0; }} }}",
            encoding="utf-8",
        )
        output = Path(directory) / "game.sb3"
        compile_source(source, output)
        with zipfile.ZipFile(output) as archive:
            self.names = archive.namelist()
            return json.loads(archive.read("project.json"))

    def opcodes(self, project: dict) -> list[str]:
        return [
            block["opcode"]
            for target in project["targets"]
            for block in target["blocks"].values()
        ]

    def test_music_builtins_and_extension(self):
        with tempfile.TemporaryDirectory() as directory:
            project = self.compile(directory, """
                SetTempo(120);
                SetInstrument(2);
                PlayNote(60, 1);
                PlayDrum(1, 0.5);
                Rest(0.5);
                ChangeTempo(10);
                Say(ToString(Tempo()));
            """)
            self.assertIn("music", project["extensions"])
            for opcode in (
                "music_playNoteForBeats", "music_playDrumForBeats",
                "music_restForBeats", "music_setInstrument",
                "music_setTempo", "music_changeTempo", "music_getTempo",
            ):
                self.assertIn(opcode, self.opcodes(project))

    def test_wav_is_embedded_once_and_playable_by_name(self):
        with tempfile.TemporaryDirectory() as directory:
            write_wav(Path(directory) / "sounds" / "shot.wav")
            project = self.compile(directory, """
                PlaySound("sounds/shot.wav");
                PlaySound("sounds/shot.wav");
                let name: string = "shot";
                PlaySound(name);
                PlaySoundWait("shot");
                SetVolume(50);
                ChangeVolume(10);
                Say(ToString(Volume()));
                StopSounds();
            """)
            sprite = project["targets"][1]
            self.assertEqual(len(sprite["sounds"]), 1)
            sound = sprite["sounds"][0]
            self.assertEqual(sound["name"], "shot")
            self.assertEqual(sound["dataFormat"], "wav")
            self.assertEqual(sound["rate"], 22050)
            self.assertEqual(sound["sampleCount"], 2205)
            self.assertIn(sound["md5ext"], self.names)
            for opcode in (
                "sound_play", "sound_playuntildone", "sound_stopallsounds",
                "sound_setvolumeto", "sound_changevolumeby", "sound_volume",
                "sound_sounds_menu",
            ):
                self.assertIn(opcode, self.opcodes(project))
            menus = [
                block for target in project["targets"]
                for block in target["blocks"].values()
                if block["opcode"] == "sound_sounds_menu"
            ]
            self.assertTrue(all(m["shadow"] for m in menus))
            self.assertTrue(
                all(m["fields"]["SOUND_MENU"] == ["shot", None] for m in menus)
            )

    def test_missing_wav_is_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "サウンドファイルが見つかりません"):
                self.compile(directory, 'PlaySound("sounds/nope.wav");')

    def test_same_stem_different_files_is_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            write_wav(Path(directory) / "a" / "shot.wav")
            write_wav(Path(directory) / "b" / "shot.wav", samples=100)
            with self.assertRaisesRegex(ValueError, "サウンド名が衝突"):
                self.compile(
                    directory,
                    'PlaySound("a/shot.wav"); PlaySound("b/shot.wav");',
                )


if __name__ == "__main__":
    unittest.main()
