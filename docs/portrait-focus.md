# PortraitFocus (NPCFR JSON extension)

Where the upper and lower DynamicPortraits portrait sit on an NPC's replacement sprite. The Weeberfall Editor writes it
("Portrait spots" tick box under the portrait preview); the Oblivion-style dialogue mod reads it and zooms the camera to that spot.

## Format
An extra key on a FlatReplacements record (same object as `FlatPortrait`):

```json
"PortraitFocus": {
    "Upper": { "X": 0.5, "Y": 0.18, "Size": 0.30, "Angle": "Skew", "SlideIn": true, "SlideDelay": 0.5 },
    "Lower": { "X": 0.5, "Y": 0.55, "Size": 0.30, "Anchor": "Left" }
}
```

All values are fractions of the **billboard as shown in game** (the stretched quad: NPCFR Width/Height or vanilla size,
times the XML scale), so they keep working when the sprite size changes.

| Key  | Meaning |
|------|---------|
| `X`  | centre of the portrait square, 0 = left edge, 1 = right edge of the billboard |
| `Y`  | centre of the portrait square, **0 = top**, 1 = bottom (feet) of the billboard |
| `Size` | side of the square as a fraction of the billboard **height**; the square is square in world units |
| `Angle` | optional, per part: `"None"` (default when missing), `"Skew"` = tilt the portrait to match the sprite's foreshortening (billboards only turn around the vertical axis), `"Level"` = during the zoom move the camera to the spot's height and look straight at it, back on exit. The editor omits the key for None. |
| `SlideIn` | optional, per part, default false: this portrait slides up into view while the camera zooms in and slides back down when the talk ends. Older files may have one top-level `SlideIn` instead: treat it as the value for both parts when a part has none. |
| `Anchor` | optional, per part: `"Left"`, `"Right"`, `"Top"`, `"Bottom"`, `"Dynamic"` or `"DynamicFollow"` (read case-insensitively; omitted = none). `Top`/`Bottom`: the portrait keeps the normal stretch/fit treatment but is pinned to the top or bottom edge of the screen (zoom/positioning compensates the same way); offered for every portrait. `Dynamic` (same conditions as Top/Bottom, fit-to-screen mode only, which is the default): the fitted portrait is centred on the point the player clicked inside this part's square on the sprite (worked out by the game at runtime, nothing stored), no effect with Stretch; `DynamicFollow` = like Dynamic, then the view follows the mouse cursor, clamped so the whole portrait always stays on screen (a click near an edge keeps that edge at the screen edge). `Left`/`Right`, only for portraits with solid (non-transparent) sides: pin the portrait to that screen edge instead of stretching or fitting it, and shift the zoom/positioning to match (like with the dialogue history). Such portraits do not move aside when the history is shown. The editor offers it when frame 0 of that part has opaque pixels (alpha >= 128) in its outermost pixel column on at least 2% of the height, on either side and anywhere along it (e.g. only at the top). When `Anchor` is set, the mod treats the portrait as solid-sided whatever its own detection says. |
| `Viewpoint` | optional, per part: the angle the portrait was drawn from; `"Front"` (default, omitted), `"Above"` (view looks down at the NPC, no crouch; like Skew but meant for Level), `"Below"` (player crouches and tilts the view up slightly), `"Left"`/`"Right"` (player circles around the NPC to face it from 90 degrees on that side, seen from the player: Left = camera circles 90 degrees to the player's left). Read case-insensitively. With Left/Right, optional `ViewAngle` (0..180 degrees, default 90, omitted at 90) sets how far the player circles around (180 = from behind). Any value but Front replaces `Angle` for that part (the editor shows Angle as n/a); anchors still apply. |
| `SlideDelay` | optional, per part, seconds (0..60, default 0): wait this long after the talk opens before the slide starts. Only written when `SlideIn` is true and the delay is above 0. |

`X`/`Y` may be outside 0..1 (range -2..3, `Size` up to 3): the spot does not have to lie on the sprite, e.g. for an NPC
that leans forward in its sprite but stands upright in its portrait.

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
A record whose portrait has no `_Low` files gets no `Lower` part (the editor drops it).

`SlideIn` (of the part being shown): after `SlideDelay` seconds (unscaled time; the game is paused), start the portrait one portrait-height below its final place (or below the screen edge, clipped) and ease it
up to its place over the camera zoom-in; on exit, ease it back down over the zoom-out. A global Mod Settings switch
(e.g. "Slide all portraits in") can override it.

## Compatibility
NPC Flat Replacer (numidium/dfu-mods `FlatReplacer.cs`) reads each file with FullSerializer
(`fsJsonParser.Parse` + `fsSerializer.TryDeserialize` into `List<FlatReplacementRecord>`). The reflected converter only
looks up the class's own fields, so unknown keys are skipped (the same is why `Replacement`, `Category` and `Description` work).

Finding the record for the clicked NPC is up to the reader: the loose `StreamingAssets/FlatReplacements/*.json` files hold it;
match on the record that NPCFR applied (e.g. its `ReplaceTextureArchive`/`ReplaceTextureRecord`, or `FlatPortrait`).

## PortraitTags (lower portrait tags, for voicelines)
A separate extra key on the same record, written by the editor when a Down (DynamicPortraits `_Low`) portrait is shown:

```json
"PortraitTags": {
    "Neutral": { "Show": ["Breasts", "Butt"], "Clothing": { "Breasts": "Exposed", "Butt": "Clothed" } },
    "Happy":   { "Show": ["Crotch"] }
}
```

Keys are the lower portrait's expression: `Neutral` (`_Low`), `Happy` (`_Low_Hap`), `Angry` (`_Low_Ang`); a missing expression = untagged.
`Show`: any of `Breasts`, `Butt`, `Crotch` (what the portrait shows). `Clothing`: an object keyed by shown parts, values
`Clothed`, `Exposed` (clothed but revealing), `Not clothed` or `Covering` (not clothed but covering with the arms); a shown part
without an entry = clothing not set. Keys and values are case-insensitive. Older files with one `Clothing` string apply it to
every shown part (still read). Copied to every record with the same sprite + portrait.

## MouthOverlay (lip-sync mouth placement)
A separate extra key on the same record, written by the editor's **Mouth** mode. It places the 8 mouth shapes drawn after
[Rhubarb Lip Sync](https://github.com/DanielSWolf/rhubarb-lip-sync) (A "P B M", B "K S T EE", C "EH AE", D "AA", E "AO ER",
F "UW OW W", G "F V", H "L"; X = idle = the portrait's own mouth, no texture) on a portrait.
Textures (16x16 PNG): `F:\Moddings\DFU\OblivionConversation\src\MouthOverlay` (the dialogue mod bundles them as `CMMouth_A`..`H`);
how the mod plays them: `src\MouthOverlay\README.md` there.

```json
"MouthOverlay": {
    "Upper": {
        "Neutral": { "X": 0.5, "Y": 0.62, "Size": 0.12, "Rotation": 4,
                     "Frames": { "3": { "X": 0.51, "Y": 0.63, "Size": 0.12 } } }
    },
    "Lower": { "Happy": { "X": 0.48, "Y": 0.2, "Size": 0.09 } }
}
```

Parts `Upper`/`Lower`, moods `Neutral` (no suffix), `Happy` (`_Hap`), `Angry` (`_Ang`). An entry present = overlay on for that
portrait (no fallback between moods). `X`/`Y` = centre as fractions of the portrait image (0 = top/left), `Size` = mouth width
and height as a fraction of the portrait height, `Rotation` = degrees clockwise, -180 to 180 (negative = counterclockwise; left out at 0). `Frames` (optional, animated
portraits) is keyed by the file frame number (`-N` in the png name) and overrides the base values for that frame. Keys are
case-insensitive. The game reads it per `FlatPortrait`, so the editor copies it to every record with that portrait
(filter "Mouth differs per portrait" finds mismatches).
