"""The ``hbassets`` command."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Optional, Sequence

from PIL import Image

from . import __version__
from .amd import AmdMap
from .pak import Frame, PakError, PakFile, write_pak
from .render import TileRegistry, TileSet, render_map

MANIFEST = "manifest.json"


def pak_info(args: argparse.Namespace) -> int:
    pak = PakFile.open(args.pak)
    print(f"{pak.name}: {len(pak)} sprites")
    failed = 0
    for index in range(len(pak)):
        try:
            width, height, bits = pak.sheet_info(index)
            print(f"  {index:3}  {width}x{height}  {bits}-bit  {len(pak.frames(index))} frames")
        except PakError as error:
            failed += 1
            print(f"  {index:3}  unreadable: {error}")
    return 1 if failed else 0


def pak_extract(args: argparse.Namespace) -> int:
    pak = PakFile.open(args.pak)
    wanted = args.sprite if args.sprite is not None else range(len(pak))
    output = args.output or Path(Path(args.pak).stem)
    if (output / MANIFEST).exists() and not args.force:
        raise ValueError(f"{output / MANIFEST} already exists; use --force to replace it")
    output.mkdir(parents=True, exist_ok=True)
    sprites = []
    for index in wanted:
        sprite = pak[index]
        image_name = f"sheet-{index:03}.png"
        (sprite.sheet if args.opaque else sprite.rgba()).save(output / image_name)
        if args.frames:
            for number in range(len(sprite.frames)):
                sprite.frame_image(number, args.opaque).save(output / f"frame-{index:03}-{number:03}.png")
        sprites.append({
            "source_index": index,
            "image": image_name,
            "color_key": list(sprite.color_key),
            "frames": [asdict(frame) for frame in sprite.frames],
        })
    manifest = {"schema": 1, "source": pak.name, "sprites": sprites}
    (output / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Extracted {len(sprites)} of {len(pak)} sprites to {output}")
    return 0


def pak_pack(args: argparse.Namespace) -> int:
    path = args.manifest / MANIFEST if args.manifest.is_dir() else args.manifest
    if args.output.exists() and not args.force:
        raise ValueError(f"{args.output} already exists; use --force to replace it")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        sprites = []
        for entry in manifest["sprites"]:
            with Image.open(path.parent / entry["image"]) as image:
                sheet = image.convert("RGBA")
            key = entry.get("color_key")
            if key is not None and (len(key) != 3 or any(not 0 <= int(level) <= 255 for level in key)):
                raise ValueError("color_key must be three numbers from 0 to 255")
            sprites.append((sheet, [Frame(**frame) for frame in entry["frames"]], key))
    except (KeyError, TypeError) as error:
        raise ValueError(f"{path}: invalid manifest ({error!r})") from error
    write_pak(args.output, sprites, args.allow_outside)
    if any(entry.get("source_index", number) != number for number, entry in enumerate(manifest["sprites"])):
        print("  warning: sprites were renumbered, because the manifest skips or reorders some", file=sys.stderr)
    print(f"Wrote {len(sprites)} sprites to {args.output}")
    return 0


def map_info(args: argparse.Namespace) -> int:
    amap = AmdMap.open(args.map)
    registry = TileRegistry.load(args.registry)
    counts: Counter = Counter()
    paks: Counter = Counter()
    for _, _, tile in amap.tiles():
        counts.update(name for name in ("blocked", "teleport", "farm") if getattr(tile, name))
        counts["objects"] += tile.object_sprite > 0
        paks[tile.terrain_sprite] += 1
        if tile.object_sprite > 0:
            paks[tile.object_sprite] += 1
    names: Counter = Counter()
    for sprite_id, uses in paks.items():
        try:
            names[registry.locate(sprite_id)[0]] += uses
        except LookupError:
            names[f"unregistered sprite {sprite_id}"] += uses
    print(f"{Path(args.map).name}: {amap.width}x{amap.height} tiles")
    for name in ("objects", "blocked", "teleport", "farm"):
        print(f"  {name}: {counts[name]}")
    print("  tile sources:")
    for name, uses in names.most_common():
        print(f"    {name}: {uses}")
    return 0


def _bounds(value: str) -> tuple[int, ...]:
    try:
        parts = tuple(int(part) for part in value.split(","))
    except ValueError:
        parts = ()
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("expected X,Y,WIDTH,HEIGHT in tiles")
    return parts


def map_render(args: argparse.Namespace) -> int:
    tiles = TileSet(args.sprites, TileRegistry.load(args.registry))
    image = render_map(AmdMap.open(args.map), tiles, args.bounds, args.shrink, not args.no_objects, args.flags)
    output = args.output or Path(Path(args.map).stem + ".png")
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output)
    print(f"Rendered {image.width}x{image.height} pixels to {output}")
    for problem in sorted(tiles.problems):
        print(f"  warning: {problem}", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hbassets", description="Tools for Helbreath PAK sprites and AMD maps.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    groups = parser.add_subparsers(dest="group", required=True)

    pak = groups.add_parser("pak", help="sprite archives").add_subparsers(dest="command", required=True)
    command = pak.add_parser("info", help="list the sprites in a PAK")
    command.add_argument("pak", type=Path)
    command.set_defaults(run=pak_info)
    command = pak.add_parser("extract", help="save sheets as PNG with an editable manifest")
    command.add_argument("pak", type=Path)
    command.add_argument("-o", "--output", type=Path, help="directory (default: the PAK's name)")
    command.add_argument("-s", "--sprite", type=int, action="append", help="only this sprite; repeatable")
    command.add_argument("--frames", action="store_true", help="also save every frame as its own PNG")
    command.add_argument("--opaque", action="store_true", help="ignore the colour key, as the game does for terrain")
    command.add_argument("--force", action="store_true", help="replace an earlier extraction")
    command.set_defaults(run=pak_extract)
    command = pak.add_parser("pack", help="build a PAK from a manifest")
    command.add_argument("manifest", type=Path, help="manifest.json, or the directory holding it")
    command.add_argument("output", type=Path)
    command.add_argument("--force", action="store_true", help="replace an existing PAK")
    command.add_argument("--allow-outside", action="store_true", help="accept frames that extend past their sheet")
    command.set_defaults(run=pak_pack)

    maps = groups.add_parser("map", help="AMD maps").add_subparsers(dest="command", required=True)
    command = maps.add_parser("info", help="summarise a map and the PAKs it needs")
    command.add_argument("map", type=Path)
    command.add_argument("--registry", type=Path, help="tile registry JSON (default: v3.82)")
    command.set_defaults(run=map_info)
    command = maps.add_parser("render", help="draw a map as PNG")
    command.add_argument("map", type=Path)
    command.add_argument("--sprites", type=Path, required=True, help="directory holding the game's PAK files")
    command.add_argument("-o", "--output", type=Path, help="PNG file (default: the map's name)")
    command.add_argument("--bounds", type=_bounds, metavar="X,Y,W,H", help="part of the map, in tiles")
    command.add_argument("--shrink", type=int, default=1, choices=(1, 2, 4, 8, 16, 32), help="divide the image size")
    command.add_argument("--flags", action="store_true", help="tint blocked red, teleport blue, farm green")
    command.add_argument("--no-objects", action="store_true", help="draw terrain only")
    command.add_argument("--registry", type=Path, help="tile registry JSON (default: v3.82)")
    command.set_defaults(run=map_render)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.run(args)
    except (OSError, ValueError, IndexError) as error:
        print(f"hbassets: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
