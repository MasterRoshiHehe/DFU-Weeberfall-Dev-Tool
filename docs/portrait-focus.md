# PortraitFocus (NPCFR JSON extension)

Where the upper and lower DynamicPortraits portrait sit on an NPC's replacement sprite. The Weeberfall Editor writes it
("Portrait spots" tick box under the portrait preview); the Oblivion-style dialogue mod reads it and zooms the camera to that spot.

## Format
An extra key on a FlatReplacements record (same object as `FlatPortrait`):

```json
"PortraitFocus": {
    "Upper": { "X": 0.5, "Y": 0.18, "Size": 0.30 },
    "Lower": { "X": 0.5, "Y": 0.55, "Size": 0.30 }
}
```

All values are fractions of the **billboard as shown in game** (the stretched quad: NPCFR Width/Height or vanilla size,
times the XML scale), so they keep working when the sprite size changes.

| Key  | Meaning |
|------|---------|
| `X`  | centre of the portrait square, 0 = left edge, 1 = right edge of the billboard |
| `Y`  | centre of the portrait square, **0 = top**, 1 = bottom (feet) of the billboard |
| `Size` | side of the square as a fraction of the billboard **height**; the square is square in world units |

`Upper` = the normal portrait, `Lower` = DynamicPortraits' `_Low` portrait (shown when the player looks down at the NPC).
The editor always writes both parts once either is changed. Values are rounded to 4 decimals.

## Using it in game (dialogue mod)
With the billboard's world width `w`, height `h`, bottom-centre `b` (feet), and the camera-facing right/up vectors:

```
centre = b + right * (X - 0.5) * w + up * (1 - Y) * h
side   = Size * h          // world units; frame the camera so this square fills the portrait area
```

Pick `Lower` when DynamicPortraits would show the `_Low` portrait (same camera-pitch test), else `Upper`.
If the record has no `PortraitFocus`, or a part is missing or not numeric, keep the mod's current default zoom.

## Compatibility
NPC Flat Replacer (numidium/dfu-mods `FlatReplacer.cs`) reads each file with FullSerializer
(`fsJsonParser.Parse` + `fsSerializer.TryDeserialize` into `List<FlatReplacementRecord>`). The reflected converter only
looks up the class's own fields, so unknown keys are skipped (the same is why `Replacement`, `Category` and `Description` work).

Finding the record for the clicked NPC is up to the reader: the loose `StreamingAssets/FlatReplacements/*.json` files hold it;
match on the record that NPCFR applied (e.g. its `ReplaceTextureArchive`/`ReplaceTextureRecord`, or `FlatPortrait`).
