# DFU Weeberfall Dev Tool

One Windows exe (`DfmodPacker.exe`) with two tabs: **Projects** (save/load projects and build .dfmod files without Unity; the start page) and
**Weeberfall Editor** (edit NPC Flat Replacer JSON with live previews). Build it with `build-exe.bat`
(uv + Python 3.12 + PyInstaller); output is `dist\DfmodPacker.exe`. Wishlist: [TODO.md](TODO.md).

![Weeberfall Editor](docs/editor-preview.png)

## Projects tab

The start page, in the same style as the editor (menus on the pillars, Daggerfall font and buttons, the same tavern background). A project saves every folder of both tabs (Mods/Output, NPCFR, arena2, StreamingAssets, Weeberfall, censor patch,
patch folder, other mods, game report), the platforms, which mods are selected to build, and notes, as
`%APPDATA%\DfmodPacker\projects\<name>.dfproj.json`. Pick one from the list to switch everything at once; New starts one from
the current folders, Save (or Ctrl+S on this tab) / Save as… / Load… (any .dfproj.json, e.g. shared by someone) / Delete (keeps a .bak). A project holds settings only; the NPCFR JSON files are saved in the editor. Quitting with unsaved JSON files lists them: Save all and quit / Quit without saving / Cancel.
Updates: at start the app asks GitHub for the latest release. If it's newer than the app (version button next to the tabs), the button turns red; click it for the release notes, Open on GitHub, Skip this version, or Download and install (needs `DfmodPacker.exe` attached to the release: it downloads next to the running exe, swaps it in after the app closes and restarts it). Releasing: bump `VERSION` in dfmod_pack_gui.py and push to main; the Release workflow sees a version without a release, builds the exe and publishes it as `v<VERSION>` (tag included) with `SHA256SUMS.txt`; the zip also carries the game link mod as `StreamingAssets/Mods/weeberfall dev tool link.dfmod`.

Below it is the packer:


Packs a mod straight from its `<Mod>.dfmod.json` (the same file Mod Builder uses) into a Unity 2019.4.40f1
AssetBundle. Unity doesn't have to be open or even installed. It was made for Weeberfall-style mods.

| File type in "Files" | Becomes | Notes |
|---|---|---|
| .png | Texture2D | RGBA32, no mipmaps, Point, Clamp, readable (the 2dSpriteDefault result). Sprite sub-assets are skipped because DFU only loads textures. |
| .wav | AudioClip | Uncompressed PCM, peak-normalized like Unity's import default. Unity itself used Vorbis, so these files are bigger but lossless. 8/16/24/32-bit and float WAVs work. |
| .json .xml .txt .csv .bytes .html .yaml .fnt | TextAsset | Byte-for-byte. |
| .cs | `<name>.cs.txt` TextAsset | Same as Mod Builder. DFU compiles it at runtime. |
| anything else | error | Build that mod in Unity. |

**Open .dfmod…** (packer tab): unpacks any .dfmod into a workspace folder you pick, under its original
`Assets\Game\Mods\...` paths: textures as PNG, text assets byte-for-byte (json, xml, .cs, .dll.bytes), audio as WAV
(the manifest entry is renamed to .wav). The workspace can then be shown in the mod list and, optionally, used as the
editor's Weeberfall folder. Building it afterwards offers to save back into the original .dfmod (the old one is kept
as `.bak`). Types the packer can't write (models, prefabs, materials...) are listed as skipped; packing back would drop them.
Tested: a round trip of "Weebs of Hammerfell - censored" gives identical pixels.

## Use (Windows)
1. Install `uv` (https://docs.astral.sh/uv/) or Python 3.9+. The .bat installs the dependencies itself.
2. Drag a `*.dfmod.json` onto `pack-dfmod.bat`, or run `pack-dfmod.bat all`.
3. Output goes to `<DFU project>\ModBuilds\StandaloneWindows\<mod title lowercase>.dfmod`. That's the same name Mod Builder suggests.

Options (add after the json path): `--targets win,osx,linux`, `--out D:\somewhere`, `--name "custom name"`.
`--write-metas <folder>` writes 2dSpriteDefault `.meta` files for PNGs that don't have one yet, only needed if you'll open them in Unity later.

## How it was checked (2026-12-11)
- I rebuilt "Weebs of Hammerfell - SFW" (219 files) and compared it with your Unity-built .dfmod. The same 219 asset paths and the same bundle name came out. All 208 textures had the same size, format and settings, with identical alpha and visible pixels. All text assets matched (the manifest only differs because the json was edited after your last Unity build).
- The only texture difference: the hidden colour under fully transparent pixels. Unity's "Alpha Is Transparency" bleeds edge colours there. The tool does a similar bleed, but the values aren't identical.
- I decoded the WAV output with the real FMOD library (what Unity uses) and it was bit-exact against the source.
- 4,657 textures took about 2 minutes and about 5 GB of RAM peak. WeeberfallDefinitiveEdition (about 5k PNGs) will be similar.
- **Not yet tested in-game.** Load one in DFU before you publish anything built with it.

## NPC Editor tab (was "Weeberfall Editor")

Second tab of the same exe. Edits NPC Flat Replacer JSON (`Weeberfall-NPCFR-jsons/FlatReplacements`).

- **Folders…**: the FlatReplacements folder, the Weeberfall mod folder (default `D:\Modding\DFU\mods\WeeberfallMain`; its Textures/Sound are used for the original NPCs: sprite from its PNGs, portrait from the record that replaces that vanilla NPC with itself), optionally the Daggerfall `arena2` folder (vanilla flats, portraits and FLATS.CFG face indexes for the "original NPC" preview) and DFU `StreamingAssets` (loose files). PNG/WAV are also looked up in the packer's Mods folder.
- Record form with dropdowns: regions, faction, building type, social group, name bank, gender, priority. Optional fields have a checkbox; unticked means the key is left out.
- **Save file** writes strict JSON (no trailing commas or blank values). Records you did not change keep their text exactly as written (your own indentation and layout); changed or new records use the file's indentation, with nested data such as `PortraitFocus` and `PortraitTags` spread over indented lines (older one-line versions of those get tidied when their file is saved). Files that were invalid JSON load with fixes (leading zeros, missing/trailing commas) and are marked ⚠.
- **Check**: invalid JSON, blank/missing fields, stale labels, missing PNGs/portraits, duplicate records, and records that compete for the same NPC at the same priority.
- **Import PNG folder…**: one new record per `archive_record-0.png` (others get the next free record numbers and are copied in), copied from the selected record.
- Sprite size follows NPC Flat Replacer's own rules ([numidium/dfu-mods](https://github.com/numidium/dfu-mods/tree/master/FlatReplacer) `ReplacementBillboard.SetMaterial`): Width or Height not 0 = exactly Width x Height world units; else with "Exact dimensions" off = the replaced vanilla NPC's billboard size (arena2 TEXTURE header size + scale, x 0.025); with it on = the PNG's pixel size x 0.025. Then times the replacement's XML `scaleX`/`scaleY` (`<archive>_<record>-0.xml`; without one the original's XML stays; this also applies on top of Width/Height). The PNG is stretched into that box like in game. The preview updates live when Width, Height or Exact dimensions change. Both NPCs use one fixed view scale (2.6 world units = sprite box height) so records compare; it only shrinks for sprites that would not fit. Without arena2 the vanilla size is a guess (1.9 units tall).
- Problems: flagged files and records are coloured in the left lists (orange = error, yellow = warning); hover one for the reasons. Fields on the right that cause a problem turn red, with the reason on hover. Missing sprite or portrait PNGs are checked too (and it says when Auto would point at portraits that exist).
- Filter (top left): Region, Building type, Faction and a text search across every value. The lists show only files/records that can appear there (records allowing 'any' count, unless "exact only" is ticked); files show matches/total. A property dropdown under it keeps only records with/without a lower portrait, portrait spots, Down tags, missing portrait/sprite files, or in unsaved files; both sprite browsers follow the filter.
- Fit (next to Width): sets Width/Height from the replacement PNG so 320 px = the original NPC's in-game height and the width follows the PNG's aspect ratio (taller PNGs come out taller); divides out the XML scale since NPCFR applies it on top.
- Drag the replacement sprite up/down to resize it in the preview: the aspect ratio stays, and on release Width/Height are written (XML scale divided out, not saved until Save).
- Copy (next to Height): copies Width / Height / Exact dimensions to every other Weeberfall or patch record with the same original NPC and the same replacement PNG (e.g. duplicates for other regions or priorities). Shift/Ctrl-click several records first and each one copies its own size to its own duplicates; records with a different replacement sprite are never touched. One undo step.
- Sprite sounds ([SpriteSoundFramework](https://github.com/MasterRoshiHehe/SpriteSoundFramework)): the key is the replacement's texture name (`{archive}_{record}`, or FlatTextureName). "Sprite sound…" under the platforms lists `{key}.wav` / `{key}-*.wav` (random variants, musician songs) in `StreamingAssets/Sound/SpriteSounds` (or the Weeberfall folder's Sound/SpriteSounds) and edits `{key}.json` (loop, volume, min/max distance, rolloff, musician, random, frame triggers). Drop WAVs on the replacement sprite to add them. "Play sprite sound" plays it with the preview and fires frame triggers on their frames (one sound at a time, Windows). Missing trigger sounds and broken configs are flagged; Export zip can include SpriteSounds.
- Shortcuts (editor tab): Ctrl+S save file, Ctrl+Shift+S save all changed files, Ctrl+N New NPC, Ctrl+D copy record, Del delete record, Ctrl+F filter text, Up/Down next/previous record, Ctrl+Up/Down move record, F5 reload (Del and the arrows act on records only while you're not typing in a field).
- Fix all… (in Check): lists every Auto fix across your files (stale Replacement labels, Portrait IDs whose portraits only exist under the Auto number); untick what you don't want, Apply (one undo step, not saved until Save).
- Ctrl+Z / Ctrl+Y (or Ctrl+Shift+Z): undo / redo record edits (typing in one field is one step; New, Copy, Delete, Up/Dn, Fit, XML, drag-resize, Import, Patch, New NPC each one step). Files moved or copied on disk are not undone.
- XML (next to Fit): a replacement PNG that still ships a texture XML (scaleX/scaleY, from before NPCFR had Width/Height) gets a warning. XML writes the current in-game size into Width/Height and can move the XML(s) to `_replaced` (also the censor patch's copy) and drop them from the .dfmod.json manifest, since NPCFR multiplies the XML scale on top.
- Mouse wheel over the sprites zooms both previews by the same scale, up to the point where the original NPC fills its box (tall replacements get cropped at the top). Right-click a sprite to fit again. The podiums use the same scale as the sprites (a very tall sprite shrinks both NPCs and their podiums; zooming brings them back), growing around the feet until they would leave their half of the scene; past that only the sprites grow.
- Export zip…: one zip laid out like StreamingAssets: `FlatReplacements/*.json` (strict JSON, as shown in the editor), optionally `Mods/<mod>.dfmod` and `Sound/PortraitSounds/*.wav`.
- Censored toggle (under the portraits): set the censor patch folder (e.g. WeeberfallSFW) under Folders…; ticked, the preview shows the patch's version wherever it has one. Wherever both versions exist, a different frame count or PNG size is flagged as a problem on the record.
- NPC tags (fixed pickers, never typed; written into the record's `NpcTags`, read by Conversation Mode): Khajiit form (Khajiit name bank only), Age, Vampire, and **Creature race** for creatures/daedra/monsters whose name bank gives the wrong race (Flame/Frost/Storm Atronach, Daedra Seductress, Dremora, Spriggan, Centaur, Giant, Ghost, Goblin, Harpy, Nymph, Lamia; stored as `Race:<Key>`, e.g. `Race:DaedraSeductress`). The Race list comes from Conversation Mode's `Web.txt` `[List:CreatureRaces]` when the editor finds one (StreamingAssets loose override, or the CM source folder), else the built-in copy. Age, Vampire and Race follow the NPC into every file. Dropdown lists open as wide as their longest entry.
- Censored (Weeberfall DE `_Cen` twins, the separate SFW patch is retired): the **Regular / Censored** button above the replacement portrait switches the portrait window to the `_Cen` set (`<name>_Cen-N.png`, `<name>_Low_Cen-N.png`, moods too) with every feature: drop/paste frames (saved under the `_Cen` name), spots, mouth and tags (kept as `PortraitFocusCen` / `MouthOverlayCen` / `PortraitTagsCen`). the same button switches the sprite too (dropped sprites are saved as `_Cen` frames; the replace dialog says REGULAR or CENSORED). The view follows the game: `_Cen-0` present = only the `_Cen` chain, no `_Low_Cen` = the portrait stays Upper. **Mirror** copies spots/mouth/tags between the two versions. **Hide when censored** writes `"CensoredHide": true`. Fill frames (padding) is gone: the game ends a `_Cen` chain at its last frame.
- New file (next to Category files): type a name; the archive number is filled with the next one after the highest Weeberfall archive in use (gaps stay free for each category's part 2). Create file writes an empty `<archive>_<Name>.json` into the NPCFR folder and selects it. Click New file again to close the form.
- New NPC: pick the faction/category file and the vanilla NPC it replaces, drop (or browse) the sprite frames and portrait frames. When the dropped files are already named for a free number (69069_6-0.png, TFAC00I0.RCI_6906906-0.png) it uses that number and does not copy a frame that is already there with the same picture; otherwise it takes the next free number in that file's archive (e.g. 69036_9, Portrait ID 6903609), and copies the PNGs into the Weeberfall folder with the right names, and adds a record that copies the settings of a record for the same NPC (or the file's first record). Save file afterwards.
- Patches for other mods: Mods (top left) takes other mods as folders, .zip or .dfmod. Any FlatReplacements JSON inside shows in the list as `[mod] file.json` (read-only), and their .dfmod graphics are unpacked once into `%APPDATA%\DfmodPacker\cache` so they preview. The dropdown above the list shows All, only Weeberfall, only one mod, or only your patch. Patch copies the selected record into `Patch_<mod>.json` in your patch folder with Priority +1, so it wins over the original; change it to your content and Save. Export then offers to zip just the patch.
- Sprite browsers: the big red buttons over the podiums flip each side. "Browse NPCs" turns the left side into a browser of the original NPCs in the current view (file filter, Region/Building/Faction and Source apply); "Browse replacers" turns the right side into a browser of the replacement sprites. Grid (squares with the texture name) or List (name, description, small sprite on the right). Clicking an original shows its record and narrows the right browser to the replacers used for it ("Show all" undoes that); clicking a replacer shows it on the podiums, clicking again steps through other records using the same sprite (hover lists them); double-click (or Enter) on a replacer, or "Edit record", flips the right side back to the fields. Both browsers keep their place while flipped. Arrow keys move the selection.
- Player height: red arrows at the left and right edge of the scene point at the player's height (1.8 units standing, the same for every race in DFU's PlayerHeightChanger), on the sprites' baseline and at their scale, so they follow the zoom. Hover shows "Player Height: 1.8 Units". "Player height" in the portrait controls hides them.
- Nothing opens in a separate window for the portrait: "+" in a portrait frame shows it large over the scene, on the tavern background zoomed in (click or Esc closes, double-click edits it).
- Game report (load-order sync): `report-mod\` is a tiny DFU mod ("Weeberfall Report"; source .cs plus a precompiled .dll.bytes, since DFU's runtime compiler can crash with big load orders). Rebuild the DLL with `mcs` against DFU's `DaggerfallUnity_Data\Managed` DLLs, pack it with the packer tab (Mods folder = `report-mod`), put the .dfmod in DFU's Mods, start the game with your load order, open the console (`) and run `weeb_report`. It walks every region/location through DFU's own loaders, so interior/location mods are applied, and writes `WeeberfallReport.json` (load order + which interior NPC flats appear in which region, location type, building type, quality and building faction) into DFU's persistent data folder. Tick "in game" next to Filter (it finds the file in `%USERPROFILE%\AppData\LocalLow\Daggerfall Workshop\Daggerfall Unity` or asks): Region / Building / Faction (their lists then only offer what the chosen Source actually uses) then keep only records whose original NPC really appears there and whose own conditions allow it. Hovering a record shows where its NPC is placed. Report 2 also runs a vanilla pass (asset injection off) and tags every modded interior with the mod whose WorldData (building / block / location override) made it: the Source box under the filter picks Game (as loaded), Vanilla, Vanilla or game, Changed by mods, or one mod, and "Not covered" lists NPCs placed in those interiors that no Weeberfall record replaces there (checks archive/record, Regions, BuildingType, Quality), so a patch can cover both the vanilla and the modded interior. "Patch mod" (next to Source) switches the left panel into patch mode for the Source mod: every NPC that mod places which no record replaces is listed with its role (Report 3 records each NPC's own faction, e.g. "Kynareth: Training", and the report's `roles` names them) and a proposed waifu: one of your records whose original NPC has the same role in that building type in vanilla (ticked), or, without a role match, one from the same kind of building (unticked, so nothing is replaced blindly). Click a line to see it on the podiums (fields on the right edit the proposal), pick another waifu in the lower list, Skip to untick, then Create patch writes the ticked ones into `Patch_<mod>.json` and saves it. Back returns to the normal lists. Your patch records count as covering. Variants are not followed. Dungeons (RDB) and NPCs spawned by other mods' code are not included. Report 4 (mod 1.4) adds `places` (every location with region and map pixel) and `factionTowns` (every town that has a building of each building faction). Tested in game 2026-12-12 (313 mods: 160k game rows, 110k vanilla rows).
- Right-click the replacement sprite, portrait or an Up/Down mood box: **Add frame…** / **Add frames…** pick PNGs in Explorer; they become frames -0, -1, ... in file-name order (2 before 10), like a drop (Censored on = `_Cen` frames).
- Double-click a sprite or portrait to open the frame being shown in your default image editor; the preview reloads when you save it (watched for 30 min).
- The + button in the corner of each portrait frame pops the portrait out in its own window (resize it to scale; it follows the record, variant and Greeting/Win/Lose; Esc closes).
- Drag & drop: drop PNGs (or a folder of them) from Explorer onto the replacement's portrait frame (current variant), one of the six variant boxes, or its sprite. They are copied into the Weeberfall folder's Textures (portraits into CifRci) with the right names, e.g. `TFAC00I0.RCI_6903607_Low_Ang-0.png` or `69036_7-0.png`, sorted by name as frames. Frames they replace move to `_replaced\<time>\` in the Weeberfall folder (not indexed, not packed).
- Portraits sit in the bottom tray corners (gold frame on the dialogue marble). The replacement's variants show in a labelled 3x2 grid (Neutral/Happy/Angry x Up/Down; click one to preview it; dimmed = no own files, falls back like the game).
- Look: portrait controls sit on a parchment tray (`src\tray.png`, 9-sliced) under the platforms. The scene is built at runtime from `src\Editor background NEW.png` (tavern), `PillarL/PillarR.png` (only the brick shaft, scaled to fill each menu; the menus are written on it) and two `Platform.png`. Text uses `src\daggerfall.otf`; buttons and frames come from `src\dfui`; portraits sit in a gold frame on `portrait_bg.png`.
- Previews: the original and replacement sprites stand on the two platforms (portraits and controls in the tray below), animated at the game rates (static flats 5 fps; mobile NPCs 4 fps walking, 1 fps idle; DynamicPortraits 0.2 s per frame). Up/Down (`_Low`), Neutral/Happy/Angry, and Greeting/Win/Lose follow DynamicPortraits' lookup and fallback order, overlays and sounds included. "Portrait files…" lists which DynamicPortraits files exist for the portrait.

### Game link

**Game link** (bottom of the record column) connects to a running game through the companion mod in
[game-link/](game-link/README.md): press the pick key (Numpad 0, settable) on an NPC in game to open its record here, and see record and image edits
in game live, without restarting.

The "Game link" button at the bottom of the record column opens and closes it (lit while open); Connect and the port sit beside it. Below it, one page at a time (like the portrait pages): **Find** (open the
looked-at NPC, pick key, follow aim, candidate records), **Live** (live records/images, send now, replace NPCs again),
**Spawn**, **Place**, **Travel** and **Clean** (remove looked-at / spawned NPCs, hide and unhide the room's NPCs, forget
sent edits). The status line and log stay under every page; the last page is remembered.

Test room:
- **Spawn NPCs**: **Spawn this record** puts exactly the open record in front of you anywhere, ignoring its conditions
  (link 1.7+); **Spawn original NPC** spawns the vanilla NPC and lets NPC Flat Replacer choose; **Spawn service NPC**
  spawns any guild, temple, order, shop, bank, tavern, coven or mod service NPC with a working service window (link 1.5+).
  **Boost me for it (rank, rep, gold)** (link 1.8.3, off by default) also gives you what the game checks before that NPC
  serves you, read from DFU 1.1.1 (`Guild.CanAccessService` per guild, `Guild.rankReqReputation`, training wait, greeting
  roll): membership and the lowest rank that opens the service, the rep that rank needs, rep 20 with the NPC's own faction,
  the 12 h training wait cleared and gold up to 100,000. Being in another temple/order steps you out of it for now.
  Unticking undoes it all; this one IS kept in a save made while it is on. Not changed: Mages Guild daedra summoning days,
  skills above a trainer's maximum.
- **Fake place**: region, building type, building faction and quality the game should believe, plus **Reroll replacers**.
- **Travel**: teleport into a building of the chosen type in Daggerfall, Wayrest, Sentinel or Orsinium, and back outside.

Nothing is saved: leaving the building, loading a save or switching Fake place off undoes it (the real building data is
also put back around every save). The region override needs Harmony.

## Interior Shuffle tab

Edits the rule and pose files of the Interior Shuffle mod (1.1.0+), in the NPC Editor's layout.
Format: `research/interior-shuffle-rules-contract.md` in the project files.

- **Left:** right-click a file for Rename (or F2), Duplicate, Open, Open in Notepad, Show in Explorer, copy path/name, Delete (Recycle Bin), Properties. Rule files (`StreamingAssets/InteriorShuffle/*.json`) and pose files (`StreamingAssets/NpcPoses/*.json`), and the rules or pose lines of the selected file. Files are read in name order; the last matching rule wins.
- **Folders** (also in the NPC Editor's Folders dialog): set the rules folder and the poses folder. Empty means `<StreamingAssets>/InteriorShuffle` and `<StreamingAssets>/NpcPoses`. When the game is connected, empty folders follow the StreamingAssets folder the game really reads; if a set folder differs, a red warning and **Use the game's folders** (switches and copies your files there) appear. An MO2 mod folder (a folder with meta.ini holding InteriorShuffle / NpcPoses) is fine: MO2 maps it onto StreamingAssets. MO2 may only see new files after the game restarts.
- **Middle:** two podiums like the NPC Editor. The left one previews the checked NPC or selected rule; after Lock NPC the locked NPC stays on the left and the NPC you look at next shows on the right.
- **Right:** the selected rule's fields: who (replacer texture key, replacer archive/record, original flat), where (map, building, building type, spot) and Stays put / May move. A quest spot rule blocks one quest spawn spot instead.
- **Game link** (needs Weeberfall Dev Tool Link 1.8.1, Interior Shuffle 1.2.1 and the NPC Editor's link connection). Everything is done with buttons in the tool, no keys in game:
  - **NPC:** Check NPC (or Follow aim) shows the looked-at NPC's replacer, spot, pose, whether it moved today and why, and which rule decided it. Stays put / May move adds a rule for its replacer (this spot only, anywhere in this building, this building type, or everywhere), saves it, and the game reloads it; nobody moves until you press Shuffle again or Another day. Set its pose writes Stand/Sit/Fixed.
  - **Rule files are laid out like the NPC Flat Replacer files** (0.7.24): one record per NPC and place with its Stay and extra spots together and a `Description` first (copied from the NPC's NPC Flat Replacer record, else its texture name), in a file named like the NPC Flat Replacer file its replacer comes from (e.g. `69169_The_Red_Lantern.json`; vanilla NPCs and unknown replacers in `Other.json`). Since 0.7.28 (link 1.8.6) everything about one building, its quest spots included, goes in one file named after the building as the game names it (e.g. `The Red Lantern - Daggerfall.json`); only building-type and everywhere rules use the NPC Flat Replacer file names. The list shows Description: state; hover a rule for what it matches and where. Right-click a rule file > **Tidy all rule files…** puts older files into this layout once (emptied files go to the Recycle Bin). New files made while the game runs from MO2 are only seen after restarting the game from MO2.
  - **Everyone home** (0.7.27, link 1.8.5): Shuffle page button that puts every NPC in the building back on its own vanilla spot. Nothing is saved; Shuffle again, Another day or entering the building again shuffles as usual.
  - **Jump between the two editors** (0.7.25): right-click an NPC Editor file > **Open in Shuffle editor** opens the rule file of the same name; right-click an NPC Editor record > **Open in Shuffle editor** selects that replacer's rule. Back the other way, right-click a rule file > **Open in NPC Editor** opens the NPC Flat Replacer file of the same name, and right-click a rule > **Open in NPC Editor** selects the record that uses its texture.
- **Spots:** Lock NPC ("I am configuring this NPC"), then look at the game and add spots the locked NPC may also go to (rule key `AlsoAt`): **Add custom spot** = the floor point you look at, anywhere; **Add this spot** asks the game what you look at right now: an NPC (not the locked one) gives its own spot, otherwise the quest spawn spot you look at. Results show under the Spots buttons. Remove spot takes one out.
  - **Shuffle:** Shuffle again, Another day, Reload rules, and NPC Flat Replacer rerolls (Reroll replacers, or Reroll + another day for new replacers and new positions).
  - **Quest spots:** Show in game (coloured posts), Select looked-at, List, and Not for NPCs / Allow NPCs for the selected spot.

## Is this safe?

- **What runs:** `DfmodPacker.exe` is a Python app (PyInstaller bundle). It reads and writes only the folders you set in it (your mods, NPCFR JSON, output folder) and its own settings and projects in `%APPDATA%\DfmodPacker`. Files it replaces or removes go to the Recycle Bin.
- **Network:** the only connection is the update check against the GitHub releases API of this repo (`api.github.com`), and the download if you click Update. No telemetry, no accounts.
- **Permissions:** no admin rights, no installer, no registry changes, nothing runs in the background after you close it. The updater swaps the exe in the same folder using a small temporary .bat.
- **Built in public:** releases are built by the workflow in `.github/workflows/release.yml` from the tagged source on a GitHub Windows runner and come with `SHA256SUMS.txt`. Compare it with `Get-FileHash DfmodPacker.exe`.
- **Warnings:** the exe is unsigned, so SmartScreen may show "unknown publisher", and a few antivirus engines may give a generic heuristic hit (PyInstaller + self-update). If in doubt, run from source: `pip install UnityPy numpy pillow tkinterdnd2` then `python dfmod_pack_gui.py`.
- **Source and license:** this repo, MIT (code only, see License below).
- **AI-assisted:** much of the code was written with Claude (Anthropic) under the author's direction and testing.

## Requirements
Windows, plus [uv](https://docs.astral.sh/uv/) (or Python 3.9+ with `UnityPy`, `numpy`, `pillow`). `build-exe.bat` builds the exe with PyInstaller; `pack-dfmod.bat` runs the packer from the command line. Python files: `dfmod_pack.py` (bundle writer), `dfmod_pack_gui.py` (window + packer tab), `weeberfall_editor.py` (editor tab), `npcfr.py` (NPCFR JSON load/check/save), `dfdata.py` (Daggerfall data, readers, DynamicPortraits rules), `dfui.py` (Daggerfall UI textures).

## License
Code: MIT, see [LICENSE](LICENSE). The MIT license covers the code only. Daggerfall UI textures in `src/dfui/` and `src/portrait_bg.png` come from The Elder Scrolls II: Daggerfall (Bethesda); `src/daggerfall.otf` is a fan font; the tavern, pillar, platform and tray art belong to their author. Those files are not MIT-licensed.

## Backups and saving

The tool makes no automatic backups (no `.bak`, no `_replaced` folders). Files it removes or replaces (leftover XMLs, replaced sprite frames, an overwritten .dfmod, a deleted project) go to the Windows Recycle Bin. Make a backup yourself with **Backup** on the Projects page: a zip of the NPCFR JSONs, the Weeberfall mod's JSON/XML/manifests (tick "with textures" for every PNG/WAV too) and the project, written to a folder you pick once. The last saved project loads automatically at startup.

Texture XMLs (scaleX/scaleY) are only read from the Weeberfall mod folder (the censor patch first when Censored is on) and StreamingAssets, never from other mods in the Mods folder, so a same-named XML in WeeberfallSFW/WeeberfallBase no longer comes back as a warning or changes the preview size.

### Build panel (Weeberfall Editor)
The **Build** button under the file list swaps the right menu for the Build panel (Close swaps it back). It holds the sources (Weeberfall mod, NPCFR JSONs, censor patch; changing one reloads the editor) and every output, each with a tick box:
- **.dfmod**: folder (same as the Projects page Output folder; empty = ModBuilds), platforms, and "Also build the censor patch" (off at every start).
- **Split into Sprites + Portraits** (remembered): builds `<mod> Sprites.dfmod` (everything except CifRci) and `<mod> Portraits.dfmod` (CifRci files), each with its own manifest (title + GUID derived from the mod's). Unity 2019 bundles can't pass 4 GB of texture data, which Weeberfall DE does (~4.1 GB raw RGBA). Players install both.
- **NPCFR JSONs**: copied to the JSON folder (empty = StreamingAssets/FlatReplacements). NPCFR only reads loose JSONs, never from a .dfmod.
- **Sounds**: the mod's Sound/PortraitSounds and Sound/SpriteSounds WAV/JSON files go into those subfolders of the sound folder (empty = StreamingAssets/Sound).

- **Release builds (Windows + macOS + Linux)** (remembered, off by default): next to the normal build, also writes all three platforms into the **Release folder** (`StandaloneWindows` / `StandaloneOSX` / `StandaloneLinux64`, split as set). Empty folder = `Builds~` in the Weeberfall mod's git checkout (Unity skips folders ending in `~`). The folder is added to that checkout's local `.git/info/exclude`, because each .dfmod is far over GitHub's 100 MB file limit and can't be pushed in a commit. The textures are converted once; each extra platform is only rewritten.

Untick **Platform subfolders** to have the Windows .dfmod written straight into the **.dfmod folder** (e.g. your game's `StreamingAssets\Mods` while testing), replacing the old one. **Save & build** saves all changed files, adds new / drops missing files in the `.dfmod.json` file list, builds, then copies (only changed files).

### Right-click menus
Click one of the 6 Up/Down portrait boxes, then **Ctrl+C** copies its image and **Ctrl+V** pastes the clipboard into it (an image from any program, or PNG files copied in Explorer: several files = all frames in name order; one image onto an animated portrait replaces frame 0). Replaced files go to the Recycle Bin. Also in the box's right-click menu.
Right-click any picture (sprites, small and enlarged portraits, the Up/Down variant boxes, browser tiles): Open, Edit (Paint or your image editor), Open with…, **Highlight JSONs using it** (marks the files and records that use the image and jumps to the first), Clear highlight, Show in Explorer, Copy image, Copy full path, Copy file name, Copy all frame paths, Duplicate, Delete… (Recycle Bin, confirm in the submenu), Properties. Sprites also get Fit zoom, portraits Enlarge, the enlarged portrait Fit/Close. Right-click a JSON file in the list: Open, Open in Notepad, Open with…, Show in Explorer, Copy full path, Copy file name, Delete…, Properties. Opened images reload in the preview when saved.

### Portrait controls (tab bar under the portrait preview)
**Preview** (reactions, Sound, Censored, Player height, sprite sound), **Spots** (portrait spots: slide in, angle, view, anchor), **Tags** (Down portrait tags), **Mouth** (lip-sync mouth placement), **Files** (portrait files, Fill frames, Sprite sound, Original from). Opening Spots or Mouth switches the scene into that editing mode; the last page is remembered. All pages share one fixed-size box; on narrow windows the box moves to its own row under the portraits.

### Portrait spots (PortraitFocus)
Open the **Spots** page (tab bar under the portrait preview) to overlay the portrait picked in the Up/Down selector (Up = Upper, Down = Lower) on the replacement sprite; spots are copied to every record with the same sprite + portrait; drag to move, drag the corner handle to resize (square). Per portrait: **Angle** (None/Skew/Level), **Anchor** (Left/Right for portraits with solid sides, Top/Bottom/Dynamic/DynamicFollow for any), **Down tags** per expression (Breasts/Butt/Crotch, each with Clothed/Exposed/Not clothed/Covering, saved as `PortraitTags`), **View** (Front/Above/Below/Side; Side = Left/Right + 0-180 degree slider), **Slide in** and its **delay** in seconds. Saved as `PortraitFocus` in the record, read by the Oblivion-style dialogue mod to aim its zoom. Spec: [docs/portrait-focus.md](docs/portrait-focus.md).

### Mouth overlay (MouthOverlay)
The enlarged portrait (**+** in a portrait frame) zooms with the mouse wheel around the cursor (up to 24x); drag to pan, right-click to fit, a plain click or Esc closes it. Mouth placement works while zoomed.
Open the **Mouth** page to place the lip-sync mouth shapes (they play in a loop) on the portrait picked in the Up/Down selector. **On for this portrait** toggles it; drag to move, drag a corner to resize, arrow keys nudge, `+`/`-` resize, point just outside a corner of the mouth box and drag to roll it (Shift = 15 degree steps), `[`/`]` roll too, **Level** resets the roll. **Copy to** Neutral/Happy/Angry/All copies the placement (with roll and per-frame values) to other expressions of the same part, **Up/Down** to the other part; existing placements need a second click to overwrite. For animated portraits tick **Per frame**, step frames with `<`/`>`, **Copy to next** carries the placement on, **Use base** drops a frame override.  Placement is per portrait (FlatPortrait), copied to every record using it; filter "Mouth differs per portrait" finds mismatches. Saved as `MouthOverlay`; spec in [docs/portrait-focus.md](docs/portrait-focus.md#mouthoverlay-lip-sync-mouth-placement).
