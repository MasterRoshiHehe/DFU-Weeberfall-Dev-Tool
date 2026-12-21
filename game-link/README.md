# Weeberfall Dev Tool Link

Companion mod for the Weeberfall Editor tab of the DFU Weeberfall Dev Tool. Install `weeberfall dev tool link.dfmod`
like any mod (Harmony mod recommended, optional). In the tool, open **Game link** (top right of the record menu).

- **Pick:** look at an NPC (or talk to one) and press **Numpad 0** (mod setting Link > PickKey, or **Set pick key** in the Game link panel: press the key in game). The tool opens the NPC
  Flat Replacer record the game used. The match uses the flat, the replacement and the portrait the game shows, then
  the region / building / faction / quality conditions. When several records fit, the panel lists them.
- **Follow my aim:** the tool opens the record of every NPC you look at.
- **Live records:** edited JSON files go to the game about once a second (saved or not). The mod rebuilds NPC Flat
  Replacer's record table from the game's `StreamingAssets/FlatReplacements` files with the tool's versions laid over
  them by file name, and replaces the NPCs in the current building or dungeon again.
- **Live images:** when a PNG of the shown record changes (paste, drop, your image editor), the game reloads every
  loaded texture with that name. With Harmony, textures loaded later (and new images that are not in any .dfmod yet)
  come from the tool too.

Localhost only (127.0.0.1, port 47630, setting Link > Port). Nothing is written to disk; restart the game to undo.
New portrait files (e.g. a first `_Low` portrait) work live with Dynamic Portraits: the mod puts them into its frame
cache (reopen the conversation). Lower click squares (PortraitFocus) sent from the tool update in Dynamic Portraits too.
Known limits: name bank / race / gender changes from an earlier record stay on the NPC until you re-enter; Conversation
Mode reads PortraitFocus from the files on disk, so its zoom spots follow after Save.

Build: `python build_dfmod.py --out <folder>` packs the committed `prebuilt/WeeberfallDevLink.dll.bytes`;
`--compile --managed <DaggerfallUnity_Data\Managed>` recompiles it with `mcs` first.

## Service boost (1.8.3, 1.8.4: a raised rank also restarts the 28-day rank check so it is not demoted)

`{"t":"spawn",...,"svc":key,"boost":true}` also raises membership/rank/rep/gold for that service (ServiceBoost.Apply);
`{"t":"svcboost","on":false}` puts everything back (ServiceBoost.Undo).

## Interior Shuffle (1.8.0 - 1.8.2)

1.8.2: Reload rules (sent on every Save) only re-reads the files; nothing moves. Only Shuffle again, Another day and Reroll + another day move NPCs (Interior Shuffle 1.2.3+).

For the tool's Interior Shuffle tab: describe the looked-at NPC (replacer, spot, pose, moved or not and why), reload the
rule files, shuffle the building again (today or another day's roll), list its quest spawn spots and show them as coloured posts (1.8.1), and give the floor point you look at (1.8.1, for extra spots). Calls Interior Shuffle
1.1.0+ by reflection; without it, the tab says so.

## Test room (1.3.0)

Messages `ctx` (on, region, btype, bfaction, quality; -1 = real), `spawn` (ta, tr, sgroup or faction, gender, seed, count),
`despawn` (what: aim / spawned / clear / restore), `goto` (x, y map pixel, type = building type, optional spawn) and `back`.
NPC Flat Replacer reads `PlayerGPS.CurrentRegionIndex` (overridden by a Harmony postfix) and
`PlayerEnterExit.BuildingDiscoveryData` (set directly; restored around `SerializablePlayer.GetSaveData`, on test mode off,
and dropped on every transition). Spawned NPCs are normal `StaticNPC`s under the room's `People Flats`, so NPCFR, Dynamic
Portraits and Conversation Mode treat them like the room's own. They are never saved.
