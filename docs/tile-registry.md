# Tile registry

Maps refer to tiles by a global sprite number. The client decides which PAK
supplies each number in its `MakeTileSpr` calls:

```cpp
MakeTileSpr("maptiles2", 300, 15, TRUE);
```

Here sprites 0 to 14 of `maptiles2.pak` become tiles 300 to 314.

The bundled [`tiles-v382.json`](../src/hbassets/tiles-v382.json) lists these calls
from a community v3.82 client source. Clients differ, so if renders show the wrong
tiles or warn about missing ones, compare the list with your own source.

## Adding your own tiles

Copy the bundled file, add one entry per PAK, and pass it with `--registry`:

```json
{
  "entries": [
    {"pak": "maptiles1.pak", "start": 0, "count": 32},
    {"pak": "MyVillage.pak", "start": 600, "count": 5}
  ]
}
```

Your file replaces the bundled list, so keep the original entries. Upper and lower
case in PAK names doesn't matter.

Order does. When two entries claim the same number, the later one wins, as in the
client. In v3.82 both `objects5` and `objects6` claim sprite 238, and `objects6`
gets it.
