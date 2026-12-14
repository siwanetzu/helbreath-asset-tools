"""All fixtures are generated here; the repository contains no game files."""

import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path

from PIL import Image

from hbassets import (AmdError, AmdMap, Frame, PakError, PakFile, Tile, TileRegistry, TileSet,
                      build_sheet, render_map, write_pak)
from hbassets.cli import main

RED, GREEN, BLUE = (255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255)


def run(*arguments):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main([str(argument) for argument in arguments])
    return code, out.getvalue(), err.getvalue()


class TempCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def sample(self, name="sample.pak"):
        sheet, frames = build_sheet([
            (Image.new("RGBA", (8, 6), RED), -4, -6),
            (Image.new("RGBA", (5, 9), GREEN), 2, 3),
        ])
        write_pak(self.root / name, [(sheet, frames, None)])
        return self.root / name


class PakTests(TempCase):
    def test_documented_byte_layout(self):
        data = self.sample().read_bytes()
        self.assertEqual(data[:20], b"<Pak file header>\0\0\0")
        self.assertEqual(struct.unpack_from("<III", data, 20), (1, 32, len(data) - 32))
        self.assertEqual(data[32:52], b"<Sprite File Header>")
        self.assertEqual(struct.unpack_from("<I", data, 132)[0], 2)
        self.assertEqual(struct.unpack_from("<6h", data, 136), (1, 1, 8, 6, -4, -6))
        self.assertEqual(data[136 + 24 + 4:][:2], b"BM")

    def test_round_trip_keeps_frames_pixels_and_pivots(self):
        sprite = PakFile.open(self.sample())[0]
        self.assertEqual([(f.pivot_x, f.pivot_y) for f in sprite.frames], [(-4, -6), (2, 3)])
        self.assertEqual(sprite.frame_image(0).size, (8, 6))
        self.assertEqual(sprite.frame_image(1).getpixel((4, 8)), GREEN)
        self.assertEqual(sprite.rgba().getpixel((0, 0))[3], 0)

    def test_artwork_using_the_default_key_is_not_erased(self):
        sheet, frames = build_sheet([(Image.new("RGBA", (4, 4), (255, 0, 255, 255)), 0, 0)])
        write_pak(self.root / "m.pak", [(sheet, frames, None)])
        self.assertEqual(PakFile.open(self.root / "m.pak")[0].frame_image(0).getpixel((1, 1)), (255, 0, 255, 255))

    def test_key_matches_at_rgb565_precision(self):
        sheet = Image.new("RGB", (3, 1), (248, 0, 248))
        sheet.putpixel((1, 0), (255, 3, 255))
        sheet.putpixel((2, 0), (255, 4, 255))
        write_pak(self.root / "k.pak", [(sheet, [Frame(0, 0, 3, 1)], None)])
        alpha = PakFile.open(self.root / "k.pak")[0].rgba().getchannel("A")
        self.assertEqual([alpha.getpixel((x, 0)) for x in range(3)], [0, 0, 255])

    def test_visible_top_left_pixel_is_rejected(self):
        sheet = Image.new("RGBA", (4, 4), RED)
        sheet.putpixel((3, 3), (0, 0, 0, 0))
        with self.assertRaisesRegex(PakError, "top-left"):
            write_pak(self.root / "x.pak", [(sheet, [Frame(0, 0, 4, 4)], None)])

    def test_bad_frames_are_rejected(self):
        for frame in (Frame(2, 0, 4, 4), Frame(0, 0, 4, 4, 40000)):
            with self.assertRaises(PakError):
                write_pak(self.root / "x.pak", [(Image.new("RGB", (4, 4)), [frame], None)])
        outside = Frame(2, 0, 4, 4)
        write_pak(self.root / "x.pak", [(Image.new("RGB", (4, 4), RED[:3]), [outside], None)], True)
        self.assertEqual(PakFile.open(self.root / "x.pak")[0].frames, [outside])

    def test_placeholder_frames_survive_and_draw_nothing(self):
        frames = [Frame(0, 0, -1, -1), Frame(0, 0, 0, 0)]
        write_pak(self.root / "p.pak", [(Image.new("RGB", (2, 2)), frames, None)])
        sprite = PakFile.open(self.root / "p.pak")[0]
        self.assertEqual(sprite.frames, frames)
        self.assertEqual(sprite.frame_image(0).getpixel((0, 0))[3], 0)

    def test_empty_and_slightly_short_bitmaps_are_readable(self):
        good = self.sample().read_bytes()
        self.assertEqual(PakFile(good[:-2])[0].sheet.size, PakFile(good)[0].sheet.size)
        empty = bytearray(good)
        struct.pack_into("<ii", empty, 164 + 18, 0, 0)
        self.assertEqual(len(PakFile(bytes(empty))[0].frames), 2)

    def test_damaged_files_raise_pak_error(self):
        good = self.sample().read_bytes()
        for data in (b"", b"nope" * 20, good[:28], good[:120], good[:150], good[:170], good[:260]):
            with self.subTest(size=len(data)), self.assertRaises(PakError):
                PakFile(data)[0]
        with self.assertRaises(IndexError):
            PakFile(good)[1]


class AmdTests(unittest.TestCase):
    def test_tile_layout(self):
        amap = AmdMap(3, 2)
        amap[2, 1] = Tile(1, 2, 3, 4, 0xC0, 7)
        self.assertEqual(amap.to_bytes()[256 + 5 * 10:], struct.pack("<4h2B", 1, 2, 3, 4, 0xC0, 7))
        self.assertTrue(amap[2, 1].blocked and amap[2, 1].teleport and not amap[2, 1].farm)
        self.assertEqual(list(amap.tiles())[5], (2, 1, amap[2, 1]))

    def test_unedited_map_is_byte_identical(self):
        header = b"MAPSIZEX =  2 MAPSIZEY =  1 TILESIZE = 10".ljust(256, b"\xcc")
        data = header + bytes(range(20)) + b"trailing"
        amap = AmdMap.from_bytes(data)
        self.assertEqual(amap.to_bytes(), data)
        amap[0, 0] = replace(amap[0, 0], flags=0)
        self.assertEqual(sum(a != b for a, b in zip(amap.to_bytes(), data)), 1)

    def test_invalid_maps(self):
        for data in (b"", bytes(300), b"MAPSIZEX = 9 MAPSIZEY = 9".ljust(300, b"\0"),
                     b"MAPSIZEX = 1 MAPSIZEY = 1 TILESIZE = 12".ljust(300, b"\0")):
            with self.assertRaises(AmdError):
                AmdMap.from_bytes(data)
        with self.assertRaises(IndexError):
            AmdMap(2, 2)[-1, 0]
        with self.assertRaises(AmdError):
            AmdMap(1, 1)[0, 0] = Tile(flags=300)


class RenderTests(TempCase):
    def tiles(self):
        terrain = Image.new("RGB", (32, 32), RED[:3])
        write_pak(self.root / "Ground.PAK", [(terrain, [Frame(0, 0, 32, 32)], None)])
        sheet, frames = build_sheet([(Image.new("RGBA", (32, 64), BLUE), 0, -32)])
        write_pak(self.root / "thing.pak", [(sheet, frames, None)])
        registry = TileRegistry([{"pak": "ground.pak", "start": 0, "count": 1},
                                 {"pak": "thing.pak", "start": 5, "count": 1}])
        return TileSet(self.root, registry)

    def test_terrain_ignores_key_and_objects_use_pivots(self):
        amap = AmdMap(3, 3)
        amap[1, 2] = Tile(object_sprite=5)
        image = render_map(amap, self.tiles())
        self.assertEqual(image.getpixel((0, 0)), RED[:3])
        self.assertEqual(image.getpixel((40, 40)), BLUE[:3])
        self.assertEqual(image.getpixel((40, 20)), RED[:3])

    def test_objects_outside_the_bounds_reach_in(self):
        amap = AmdMap(1, 3)
        amap[0, 2] = Tile(object_sprite=5)
        image = render_map(amap, self.tiles(), (0, 1, 1, 1), shrink=32)
        self.assertEqual((image.size, image.getpixel((0, 0))), ((1, 1), BLUE[:3]))

    def test_missing_tiles_are_reported(self):
        tiles = self.tiles()
        render_map(AmdMap(1, 1, Tile(terrain_sprite=99)), tiles)
        self.assertIn("tile sprite 99 is not in the registry", tiles.problems)

    def test_limits(self):
        for options in ({"bounds": (0, 0, 2, 1)}, {"shrink": 3}):
            with self.assertRaises(ValueError):
                render_map(AmdMap(1, 1), self.tiles(), **options)
        with self.assertRaises(ValueError):
            render_map(AmdMap(600, 1), self.tiles())

    def test_bundled_registry(self):
        registry = TileRegistry.load()
        self.assertEqual(registry.locate(0), ("maptiles1.pak", 0))
        self.assertEqual(registry.locate(238), ("Objects6.pak", 0))


class CliTests(TempCase):
    def test_extract_edit_pack(self):
        source, folder, output = self.sample(), self.root / "edit", self.root / "new.pak"
        self.assertEqual(run("pak", "extract", source, "-o", folder, "--frames")[0], 0)
        self.assertTrue((folder / "frame-000-001.png").exists())
        manifest = json.loads((folder / "manifest.json").read_text())
        manifest["sprites"][0]["frames"][0]["pivot_x"] = 11
        (folder / "manifest.json").write_text(json.dumps(manifest))
        self.assertEqual(run("pak", "pack", folder, output)[0], 0)
        before, after = PakFile.open(source)[0], PakFile.open(output)[0]
        self.assertEqual(after.frames[0].pivot_x, 11)
        self.assertEqual(after.sheet.tobytes(), before.sheet.tobytes())

    def test_files_are_not_overwritten_without_force(self):
        source, folder = self.sample(), self.root / "edit"
        run("pak", "extract", source, "-o", folder)
        self.assertEqual(run("pak", "extract", source, "-o", folder)[0], 1)
        self.assertEqual(run("pak", "pack", folder, source)[0], 1)
        self.assertEqual(run("pak", "pack", folder, source, "--force")[0], 0)

    def test_packing_a_partial_extraction_warns_about_numbering(self):
        sheet, frames = build_sheet([(Image.new("RGBA", (2, 2), RED), 0, 0)])
        write_pak(self.root / "two.pak", [(sheet, frames, None)] * 2)
        run("pak", "extract", self.root / "two.pak", "-s", "1", "-o", self.root / "part")
        self.assertIn("renumbered", run("pak", "pack", self.root / "part", self.root / "one.pak")[2])

    def test_info_and_errors(self):
        self.assertIn("1 sprites", run("pak", "info", self.sample())[1])
        AmdMap(4, 5).save(self.root / "m.amd")
        self.assertIn("4x5 tiles", run("map", "info", self.root / "m.amd")[1])
        code, _, error = run("pak", "info", self.root / "absent.pak")
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", error)


if __name__ == "__main__":
    unittest.main()
