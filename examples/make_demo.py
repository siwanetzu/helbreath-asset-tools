"""Draw tiles, pack them, build a map and render it. Needs no game files.

Usage: python examples/make_demo.py [output directory]
"""

import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw

from hbassets import AmdMap, Frame, Tile, TileRegistry, TileSet, build_sheet, render_map, write_pak
from hbassets.amd import BLOCKED

GRASS, WATER, TREE, HOUSE = 0, 1, 10, 11


def ground(rng, base, spread):
    """One sheet of four 32x32 variations."""
    sheet = Image.new("RGB", (128, 32))
    for y in range(32):
        for x in range(128):
            shade = rng.randint(-spread, spread)
            sheet.putpixel((x, y), tuple(level + shade for level in base))
    return sheet, [Frame(column * 32, 0, 32, 32) for column in range(4)]


def tree():
    image = Image.new("RGBA", (64, 88))
    draw = ImageDraw.Draw(image)
    draw.rectangle((28, 60, 35, 86), fill=(92, 62, 38))
    for offset, color in ((0, (28, 78, 42)), (5, (42, 104, 54)), (11, (66, 134, 70))):
        draw.ellipse((2 + offset, 2 + offset, 61 - offset * 1.6, 66 - offset * 1.8), fill=color)
    return image


def house():
    image = Image.new("RGBA", (128, 112))
    draw = ImageDraw.Draw(image)
    draw.rectangle((12, 52, 115, 110), fill=(196, 174, 136))
    draw.polygon(((2, 54), (28, 6), (99, 6), (125, 54)), fill=(138, 58, 46))
    for y in range(14, 54, 8):
        draw.line((28 - (y - 6) * 0.54, y, 99 + (y - 6) * 0.54, y), fill=(112, 44, 36))
    draw.rectangle((54, 74, 73, 110), fill=(84, 56, 36))
    for x in (24, 88):
        draw.rectangle((x, 68, x + 15, 83), fill=(242, 214, 120), outline=(84, 56, 36), width=2)
    return image


def main():
    output = Path(sys.argv[1] if len(sys.argv) > 1 else "out")
    rng = random.Random(7)
    write_pak(output / "DemoGround.pak",
              [(*ground(rng, (84, 122, 62), 7), None), (*ground(rng, (48, 92, 138), 5), None)])
    # A pivot moves the picture so its base stands on the map tile.
    write_pak(output / "DemoThings.pak",
              [(*build_sheet([(tree(), -16, -56)]), None), (*build_sheet([(house(), -48, -80)]), None)])
    entries = [{"pak": "DemoGround.pak", "start": 0, "count": 2},
               {"pak": "DemoThings.pak", "start": 10, "count": 2}]
    (output / "demo-tiles.json").write_text(json.dumps({"entries": entries}, indent=2) + "\n")

    amap = AmdMap(20, 12)
    for x, y, _ in list(amap.tiles()):
        wet = y > 8 + (x % 7 > 3) - (x > 13)
        amap[x, y] = Tile(WATER if wet else GRASS, rng.randrange(4), flags=BLOCKED if wet else 0)
    for x, y, sprite in ((5, 5, HOUSE), (13, 6, HOUSE), (2, 4, TREE), (9, 3, TREE), (10, 7, TREE),
                         (17, 4, TREE), (18, 6, TREE), (1, 8, TREE)):
        amap[x, y] = Tile(GRASS, amap[x, y].terrain_frame, sprite, 0, BLOCKED)
    amap.save(output / "demo.amd")

    tiles = TileSet(output, TileRegistry(entries))
    render_map(amap, tiles).save(output / "demo.png")
    render_map(amap, tiles, show_flags=True).save(output / "demo-flags.png")
    print(f"Wrote the demo PAKs, map and renders to {output}")


if __name__ == "__main__":
    main()
