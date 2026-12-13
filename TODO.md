# Wishlist

Ideas from Glarthon. Not built yet: wait until the current version has been tested and they say go.

- [x] Double-click a sprite or portrait to open it in the default image editor; the GUI reloads it when the file is saved.
- [x] "New NPC" button: opens a blank record page; drag & drop the PNGs (sprite frames, portraits) in, choose the vanilla NPC it replaces, and the name/numbers are set automatically from the next free index in the chosen faction file (archive_record, Portrait ID, label).
- [x] Auto-pair sprites and portraits by the naming rule: sprite `69xxx_R-F.png` <-> portrait `TFAC00I0.RCI_{69xxx*100+R}-0.png` in CifRci (reserved banks: 69000+ PNG archives, 6900000+ portrait IDs).
- [x] Open an existing .dfmod (e.g. Weeberfall's) directly: unpack to a chosen workspace folder, edit, save back into the .dfmod. Parts only Unity can build (DLLs, prefabs) stay untouched.
- [x] Export to a zip with the FlatReplacements folder, the mod (.dfmod) and Sound if needed.
- [x] Weeberfall patches for other mods (e.g. Redguards of Hammerfell): load other .dfmod files, view them on their own or merged into the file overview, read any NPCFR they carry, change those records to Weeberfall content, export as a patch.
- [x] Filter/sort the left lists by JSON values across all files, e.g. every record that can spawn or be replaced in a region (Orsinium), every shopkeeper of a building type (alchemists selling potions), every record for guild halls (faction / building type), etc.
- [x] Sync with the real DFU load order for the category views (interior/location mods change which NPCs spawn where). Plan: a small DFU report mod adds a console command that walks every region/location/block through the game's own loading (so mod overrides of RMB/RDB blocks, buildings and locations are applied) and writes one JSON: load order + hash, and per location/building: region, building type, quality, faction, every NPC flat (archive/record). The editor imports the newest report, runs the NPCFR match rules on it (which record would replace each flat), and warns when the current load order no longer matches the report.
- [x] Report: vanilla vs modded interiors per mod (Source box + "Not covered" list) so patches cover both (2026-12-12).
- [x] Censored/uncensored toggle: when a sprite (or portrait) exists in both the uncensored mod and the censored patch (WeeberfallSFW), flip the preview between the two versions, and flag differences (frame count, PNG size, XML scale) so the censor patch matches the uncensored settings exactly.
- [x] "Fit" button: set the record's Width/Height from the replacement PNG's aspect ratio (320 px baseline = the replaced NPC's height).
- [x] Detect leftover texture XMLs next to replacement PNGs and import their scale into Width/Height (XML button) (2026-12-12).
- [x] Undo / redo with Ctrl+Z / Ctrl+Y (2026-12-12).
- [x] Copy Width/Height to duplicate records of the same NPC (2026-12-12).
- [x] Fix: the Auto / Fit / XML buttons were pushed out of view by the entry fields.
- [x] SpriteSoundFramework support: sound key, WAV list/drop, config editor, preview playback with frame triggers, checks, export (2026-12-12).
- [x] Keyboard shortcuts; Fix all with a pick list (2026-12-12).
- [x] Character browser (now: podium buttons flip the left side to original NPCs and the right side to replacers): view of every NPC sprite in the current view (filters apply), as a grid or a list with the sprite on the right, replacer or original sprites; click shows the record, click again goes to the next record using it (2026-12-13).
- [x] Player height ruler next to the sprites (2026-12-13).
- [x] Fill frames: copy a sprite/portrait's own frames to match the censored/uncensored frame count, listed in the .dfmod.json (2026-12-13).
- [ ] Rule: nothing opens in a new window. Done: portrait enlarger. To convert into in-window panels: Folders, Mods, Check, Fix all, Regions, New NPC, Sprite sound, Portrait files, Update, quit prompt, message boxes.
- [ ] NPCs view per mod (no automatic replacers; show each NPC's role, the user picks the waifu): list every NPC a chosen mod places (role, building, coverage), Make replacer into that mod's JSON with the next free record in the chosen category archive (part-2 archive when full).
- [ ] QoL ideas (proposed 2026-12-12, not chosen yet): conflict view for same-NPC records with overlapping conditions and equal Priority; bulk edit of several records; diff before save; dark/dungeon preview background.
- [x] Projects page as the start page: save/load projects (all folders, build selection, notes) + the packer (2026-12-12). Covers the "workspace profiles" idea.
- [x] Update check against GitHub releases + one-click install (2026-12-12).
