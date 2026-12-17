// Weeberfall Report: a tiny DFU mod for the Weeberfall Dev Tool.
// Console command "weeb_report" walks every region/location through the game's own loaders (so interior/location mods
// in the current load order are applied: RMB block overrides, building replacements) and writes
// <persistent data>/WeeberfallReport.json: the load order plus, aggregated, which interior NPC flats (archive/record)
// appear in which region / location type / building type / quality / building faction, and how often.
// Report 2: every row also names the mod whose WorldData (building / block / location override) made that interior
// ("" = untouched), and a second pass with asset injection off lists the same for vanilla ("vanillaRows"), so a
// patch can be checked against both the vanilla and the modded interiors. Variants are not followed.
// MIT licence (see the repository). Written against DFU 1.1.1.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using UnityEngine;
using DaggerfallConnect;
using DaggerfallConnect.Arena2;
using DaggerfallWorkshop;
using DaggerfallWorkshop.Game;
using DaggerfallWorkshop.Game.Utility.ModSupport;
using DaggerfallWorkshop.Utility;
using DaggerfallWorkshop.Utility.AssetInjection;
using Wenzil.Console;

namespace WeeberfallReport
{
    public class WeeberfallReportMod : MonoBehaviour
    {
        static Mod mod;

        [Invoke(StateManager.StateTypes.Start, 0)]
        public static void Init(InitParams initParams)
        {
            mod = initParams.Mod;
            ConsoleCommandsDatabase.RegisterCommand("weeb_report",
                "Writes WeeberfallReport.json (load order + where every interior NPC flat appears) for the Weeberfall Dev Tool.",
                "weeb_report [regionIndex]", Run);
            // v1.4: live hitch monitor (the user's dev/debug mod; keeps diagnostics out of shipped mods).
            var hitchGo = new GameObject("WeeberfallHitchMonitor");
            hitchGo.AddComponent<HitchMonitor>();
            hitchGo.AddComponent<ScriptTimer>();   // v1.6
            hitchGo.AddComponent<MarkRecorder>();
            EngineTimer.Install();   // v1.7
            OpinionDebug.Install();  // v1.8: Conversation Mode disposition tools
            ConsoleCommandsDatabase.RegisterCommand("weeb_opinion",
                "Conversation Mode NPC opinion: show the current/last NPC's record, log of recent changes, set/reset/forget.",
                "weeb_opinion [show | log [n] | set <n> | reset | forget]", OpinionDebug.Command);
            ConsoleCommandsDatabase.RegisterCommand("weeb_mark",
                "Mark: saves the screen + the last frames to WeeberfallMarks and a 'Screenshot: saved' log line (also F7). weeb_mark off|on, weeb_mark auto off|on.",
                "weeb_mark [note|on|off|auto on|auto off]", MarkRecorder.Command);
            ConsoleCommandsDatabase.RegisterCommand("weeb_hitch",
                "Hitch monitor: logs every frame slower than N ms (default 60) to Player.log with the open window and the log lines just before it.",
                "weeb_hitch [ms|off]", HitchMonitor.Command);
            mod.IsReady = true;
        }

        struct Key
        {
            public int Region, LocType, BldType, Quality, Faction, Archive, Record, NpcFaction;
            public string Mod;
            public override int GetHashCode() { return (((((Region * 31 + LocType) * 31 + BldType) * 31 + Quality) * 131 + Faction) * 1031 + Archive * 257 + Record) * 7919 + NpcFaction ^ (Mod ?? "").GetHashCode(); }
            public override bool Equals(object o)
            {
                if (!(o is Key)) return false; var k = (Key)o;
                return k.Region == Region && k.LocType == LocType && k.BldType == BldType && k.Quality == Quality && k.Faction == Faction && k.Archive == Archive && k.Record == Record && k.NpcFaction == NpcFaction && (k.Mod ?? "") == (Mod ?? "");
            }
        }

        class Val { public int Count; public List<string> Examples = new List<string>(); }

        static string Esc(string s)
        {
            if (s == null) return "";
            var sb = new StringBuilder();
            foreach (char c in s)
            {
                if (c == '"' || c == '\\') sb.Append('\\').Append(c);
                else if (c < 32) sb.Append(' ');
                else sb.Append(c);
            }
            return sb.ToString();
        }

        // Which enabled mod (highest priority first) or loose WorldData file provides a world data override file; null = none.
        static Dictionary<string, string> provider = new Dictionary<string, string>();
        static string Provider(string file)
        {
            string p;
            if (provider.TryGetValue(file, out p)) return p;
            p = null;
            if (!string.IsNullOrEmpty(WorldDataReplacement.WorldDataPath) && File.Exists(Path.Combine(WorldDataReplacement.WorldDataPath, file)))
                p = "StreamingAssets/WorldData";
            else if (ModManager.Instance != null)
            {
                Mod[] mods = ModManager.Instance.GetAllMods();
                for (int i = mods.Length - 1; i >= 0 && p == null; i--)
                    if (mods[i].Enabled && mods[i].AssetBundle != null && mods[i].AssetBundle.Contains(file)) p = mods[i].Title;
            }
            provider[file] = p;
            return p;
        }

        static void Add(Dictionary<Key, Val> data, int r, DFLocation loc, DFLocation.BuildingData bd, DFBlock.RmbSubRecord sub, string modName)
        {
            // interior NPCs are the RMB "people" records (DaggerfallInterior.AddPeople); a few NPC textures also sit in the flat list
            var people = sub.Interior.BlockPeopleRecords;
            if (people != null)
                foreach (var pr in people) Count(data, r, loc, bd, pr.TextureArchive, pr.TextureRecord, pr.FactionID, modName);
            var flats = sub.Interior.BlockFlatObjectRecords;
            if (flats != null)
                foreach (var fl in flats)
                    if (RDBLayout.IsNPCFlat(fl.TextureArchive)) Count(data, r, loc, bd, fl.TextureArchive, fl.TextureRecord, -1, modName);
        }

        static void Count(Dictionary<Key, Val> data, int r, DFLocation loc, DFLocation.BuildingData bd, int archive, int record, int npcFaction, string modName)
        {
            var k = new Key { Region = r, LocType = (int)loc.MapTableData.LocationType, BldType = (int)bd.BuildingType,
                              Quality = bd.Quality, Faction = bd.FactionId, Archive = archive, Record = record, NpcFaction = npcFaction, Mod = modName ?? "" };
            Val v;
            if (!data.TryGetValue(k, out v)) data[k] = v = new Val();
            v.Count++;
            if (v.Examples.Count < 3 && !v.Examples.Contains(loc.Name)) v.Examples.Add(loc.Name);
        }

        class Pool { public DFLocation.BuildingData Data; public bool Used; }

        // Vanilla pass: own MAPS.BSA / BLOCKS.BSA readers with asset injection off, then the same named-building merge as
        // RMBLayout.GetLocationBuildingData (minus the replacement data).
        static int Vanilla(Dictionary<Key, Val> data, string arena2, int only)
        {
            int locations = 0;
            var maps = new MapsFile(Path.Combine(arena2, MapsFile.Filename), FileUsage.UseMemory, true);
            var blocksFile = new BlocksFile(Path.Combine(arena2, BlocksFile.Filename), FileUsage.UseMemory, true);
            for (int r = 0; r < maps.RegionCount; r++)
            {
                if (only >= 0 && r != only) continue;
                DFRegion region = maps.GetRegion(r);
                for (int l = 0; l < region.LocationCount; l++)
                {
                    DFLocation loc;
                    try { loc = maps.GetLocation(r, l); } catch (Exception) { continue; }
                    if (!loc.Loaded) continue;
                    locations++;
                    var pool = new List<Pool>();
                    for (int i = 0; i < loc.Exterior.BuildingCount; i++)
                        if (RMBLayout.IsNamedBuilding(loc.Exterior.Buildings[i].BuildingType)) pool.Add(new Pool { Data = loc.Exterior.Buildings[i] });
                    for (int y = 0; y < loc.Exterior.ExteriorData.Height; y++)
                        for (int x = 0; x < loc.Exterior.ExteriorData.Width; x++)
                        {
                            DFBlock block = blocksFile.GetBlock(blocksFile.CheckName(maps.GetRmbBlockName(ref loc, x, y)));
                            if (block.RmbBlock.SubRecords == null) continue;
                            for (int i = 0; i < block.RmbBlock.SubRecords.Length; i++)
                            {
                                DFLocation.BuildingData bd = block.RmbBlock.FldHeader.BuildingDataList[i];
                                if (RMBLayout.IsNamedBuilding(bd.BuildingType))
                                {
                                    Pool item = pool.Find(p => !p.Used && p.Data.BuildingType == bd.BuildingType);
                                    if (item != null) { item.Used = true; bd.FactionId = item.Data.FactionId; bd.Quality = item.Data.Quality; }
                                    if (block.RmbBlock.FldHeader.OtherNames != null && block.RmbBlock.FldHeader.OtherNames[i] == "KRAVE01.HS2")
                                    { bd.BuildingType = DFLocation.BuildingTypes.GuildHall; bd.FactionId = 414; }
                                }
                                Add(data, r, loc, bd, block.RmbBlock.SubRecords[i], "");
                            }
                        }
                }
            }
            return locations;
        }

        static string Run(params string[] args)
        {
            var dfu = DaggerfallUnity.Instance;
            if (dfu == null || !dfu.IsReady) return "DFU is not ready.";
            var cr = dfu.ContentReader;
            int only = -1;
            if (args != null && args.Length > 0) int.TryParse(args[0], out only);
            var data = new Dictionary<Key, Val>();
            int locations = 0, failed = 0;
            provider.Clear();
            for (int r = 0; r < cr.MapFileReader.RegionCount; r++)
            {
                if (only >= 0 && r != only) continue;
                DFRegion region = cr.MapFileReader.GetRegion(r);
                for (int l = 0; l < region.LocationCount; l++)
                {
                    DFLocation loc;
                    if (!cr.GetLocation(r, l, out loc) || !loc.Loaded) continue;
                    locations++;
                    DFBlock[] blocks;
                    try { blocks = RMBLayout.GetLocationBuildingData(ref loc); }
                    catch (Exception) { failed++; continue; }
                    string locMod = Provider(WorldDataReplacement.GetDFLocationReplacementFilename(r, l));
                    foreach (DFBlock block in blocks)
                    {
                        if (block.RmbBlock.SubRecords == null) continue;
                        string blockMod = Provider(WorldDataReplacement.GetDFBlockReplacementFilename(block.Name));
                        for (int i = 0; i < block.RmbBlock.SubRecords.Length; i++)
                        {
                            string m = Provider(WorldDataReplacement.GetBuildingReplacementFilename(block.Name, block.Index, i)) ?? blockMod ?? locMod;
                            Add(data, r, loc, block.RmbBlock.FldHeader.BuildingDataList[i], block.RmbBlock.SubRecords[i], m);
                        }
                    }
                }
            }

            var vanilla = new Dictionary<Key, Val>();
            int vanillaLocations = 0; string vanillaError = null;
            bool injection = DaggerfallUnity.Settings.AssetInjection;
            try { DaggerfallUnity.Settings.AssetInjection = false; vanillaLocations = Vanilla(vanilla, dfu.Arena2Path, only); }
            catch (Exception e) { vanillaError = e.Message; }
            finally { DaggerfallUnity.Settings.AssetInjection = injection; }

            var sb = new StringBuilder();
            sb.Append("{\n\"tool\": \"WeeberfallReport 3\",\n\"date\": \"").Append(DateTime.Now.ToString("yyyy-MM-dd HH:mm")).Append("\",\n");
            sb.Append("\"dfu\": \"").Append(Esc(VersionInfo.DaggerfallUnityVersion)).Append("\",\n\"loadOrder\": [");
            bool first = true;
            if (ModManager.Instance != null)
                foreach (Mod m in ModManager.Instance.GetAllMods())
                {
                    if (!m.Enabled) continue;
                    sb.Append(first ? "" : ", ").Append('"').Append(Esc(m.Title)).Append('"'); first = false;
                }
            sb.Append("],\n\"locations\": ").Append(locations).Append(",\n\"failed\": ").Append(failed).Append(",\n");
            sb.Append("\"vanillaLocations\": ").Append(vanillaLocations).Append(",\n");
            if (vanillaError != null) sb.Append("\"vanillaError\": \"").Append(Esc(vanillaError)).Append("\",\n");
            sb.Append("\"fields\": [\"region\", \"locationType\", \"buildingType\", \"quality\", \"faction\", \"archive\", \"record\", \"count\", \"examples\", \"mod\", \"npcFaction\"],\n");
            Roles(sb, data, vanilla);
            sb.Append("\"rows\": ["); Rows(sb, data); sb.Append("],\n\"vanillaRows\": ["); Rows(sb, vanilla); sb.Append("]\n}\n");
            string path = Path.Combine(Application.persistentDataPath, "WeeberfallReport.json");
            File.WriteAllText(path, sb.ToString(), new UTF8Encoding(false));
            return string.Format("Wrote {0} rows from {1} locations ({2} failed), {3} vanilla rows{4} to {5}", data.Count, locations, failed,
                                 vanilla.Count, vanillaError != null ? " (vanilla pass failed: " + vanillaError + ")" : "", path);
        }

        // "roles": {npcFaction: "faction name: service"} for every NPC faction seen (the NPC's role: trainer, spellmaker, ...)
        static void Roles(StringBuilder sb, Dictionary<Key, Val> a, Dictionary<Key, Val> b)
        {
            var ids = new SortedDictionary<int, bool>();
            foreach (var k in a.Keys) ids[k.NpcFaction] = true;
            foreach (var k in b.Keys) ids[k.NpcFaction] = true;
            sb.Append("\"roles\": {");
            bool first = true;
            foreach (int id in ids.Keys)
            {
                if (id < 0) continue;
                string name = "";
                try
                {
                    FactionFile.FactionData fd;
                    if (GameManager.Instance.PlayerEntity.FactionData.GetFactionData(id, out fd)) name = fd.name;
                }
                catch (Exception) { }
                string svc = "";
                try
                {
                    if (Enum.IsDefined(typeof(DaggerfallWorkshop.Game.Guilds.GuildNpcServices), id))
                        svc = DaggerfallWorkshop.Game.Guilds.Services.GetServiceLabelText(
                            DaggerfallWorkshop.Game.Guilds.Services.GetService((DaggerfallWorkshop.Game.Guilds.GuildNpcServices)id));
                    else if (DaggerfallWorkshop.Game.Guilds.Services.HasCustomMerchantService(id))
                        svc = DaggerfallWorkshop.Game.Guilds.Services.GetCustomMerchantServiceLabel(id);
                }
                catch (Exception) { }
                string label = name + (svc != "" ? (name != "" ? ": " : "") + svc : "");
                sb.Append(first ? "\n" : ",\n").Append('"').Append(id).Append("\": \"").Append(Esc(label)).Append('"');
                first = false;
            }
            sb.Append("\n},\n");
        }

        static void Rows(StringBuilder sb, Dictionary<Key, Val> data)
        {
            bool first = true;
            foreach (var kv in data)
            {
                var k = kv.Key; var v = kv.Value;
                sb.Append(first ? "\n" : ",\n").Append('[').Append(k.Region).Append(',').Append(k.LocType).Append(',').Append(k.BldType).Append(',')
                  .Append(k.Quality).Append(',').Append(k.Faction).Append(',').Append(k.Archive).Append(',').Append(k.Record).Append(',').Append(v.Count).Append(",[");
                for (int e = 0; e < v.Examples.Count; e++) sb.Append(e > 0 ? "," : "").Append('"').Append(Esc(v.Examples[e])).Append('"');
                sb.Append("],\"").Append(Esc(k.Mod)).Append("\",").Append(k.NpcFaction).Append(']');
                first = false;
            }
            if (!first) sb.Append('\n');
        }
    }

    // Live hitch monitor (v1.4). Every frame slower than the threshold is logged as
    // "[WeebHitch] 312 ms | window ADTalkWindow | GC +1 | before: ..." with the last mod log lines of that frame,
    // so a spike can be matched to what ran. Also logs every top-window change ("[WeebHitch] window -> X").
    public class HitchMonitor : MonoBehaviour
    {
        public static float ThresholdMs = 60f;
        public static bool On = true;
        struct Entry { public int Frame; public string Msg; }
        static readonly Queue<Entry> recent = new Queue<Entry>();
        int gc0;
        string lastWindow;
        float startedAt;

        // v1.5: Unity profiler markers sampled every frame (Recorder works in release players for these). On a hitch
        // the ones over 3 ms are listed, so a spike shows whether it was rendering, shader compiles, asset loads,
        // scripts, GC or physics.
        static readonly string[] Markers = { "Camera.Render", "Shader.CreateGPUProgram", "Shader.Parse", "Loading.ReadObject",
            "Loading.AwakeFromLoad", "GC.Collect", "BehaviourUpdate", "LateBehaviourUpdate", "PreLateUpdate.ScriptRunBehaviourLateUpdate",
            "Update.ScriptRunBehaviourUpdate", "PostLateUpdate.UpdateAllRenderers", "Physics.Simulate", "GUI.Repaint", "GUIUtility.SetSkin",
            "UnloadUnusedAssets", "Texture.AwakeFromLoad", "AssetBundle.LoadAsset", "Canvas.SendWillRenderCanvases", "Gfx.WaitForPresentOnGfxThread",
            "Shadows.RenderShadowmap", "RenderForward.RenderLoopJob", "Render.OpaqueGeometry", "Coroutines" };
        static UnityEngine.Profiling.Recorder[] recorders;

        static string MarkerReport()
        {
            if (recorders == null) return "";
            var sb = new StringBuilder();
            for (int i = 0; i < recorders.Length; i++)
            {
                var r = recorders[i];
                if (r == null || !r.isValid) continue;
                double ms = r.elapsedNanoseconds / 1e6;
                if (ms >= 3.0) sb.Append(sb.Length > 0 ? ", " : "").Append(Markers[i]).Append(' ').Append(ms.ToString("0.0")).Append(" ms x").Append(r.sampleBlockCount);
            }
            return sb.Length > 0 ? " | markers: " + sb : " | markers: none over 3 ms";
        }

        void Awake() {
            try
            {
                recorders = new UnityEngine.Profiling.Recorder[Markers.Length];
                int valid = 0;
                for (int i = 0; i < Markers.Length; i++)
                {
                    recorders[i] = UnityEngine.Profiling.Recorder.Get(Markers[i]);
                    if (recorders[i] != null && recorders[i].isValid) { recorders[i].enabled = true; valid++; }
                }
                Debug.Log("[WeebHitch] profiler markers available: " + valid + " of " + Markers.Length);
            }
            catch (Exception ex) { Debug.Log("[WeebHitch] profiler markers unavailable: " + ex.Message); } DontDestroyOnLoad(gameObject); Application.logMessageReceived += OnLog; startedAt = Time.realtimeSinceStartup; gc0 = GC.CollectionCount(0); }
        void OnDestroy() { Application.logMessageReceived -= OnLog; }

        static void OnLog(string msg, string stack, LogType type)
        {
            if (msg == null || msg.StartsWith("[WeebHitch]") || msg.StartsWith("[WeebState]") || msg.Contains("[WeebHitch]")) return;
            if (msg.Length > 140) msg = msg.Substring(0, 140) + "...";
            if (msg.StartsWith("[ConversationMode]")) lastCm = msg;
            else if (msg.StartsWith("[DynamicPortraits]")) lastDp = msg;
            lock (recent)
            {
                recent.Enqueue(new Entry { Frame = Time.frameCount, Msg = msg });
                while (recent.Count > 40) recent.Dequeue();
            }
        }

        static string lastCm, lastDp;
        public static string LastLine(string prefix) { return prefix == "[ConversationMode]" ? lastCm : prefix == "[DynamicPortraits]" ? lastDp : null; }

        // v1.6: periodic one-line state summary (every StateEvery s) so a log slice around a mark explains the state.
        const float StateEvery = 15f;
        float stateAt, worst;
        int frames, hitches;
        double sumMs;

        static bool IsTalk(string w) { return w != null && w.IndexOf("Talk", StringComparison.Ordinal) >= 0; }

        static string OpinionState()
        {
            string t = OpinionDebug.StateText();
            return t != null ? " | " + t : "";
        }

        void PeriodicState(float ms, string win)
        {
            frames++; sumMs += ms; if (ms > worst) worst = ms; if (ms >= ThresholdMs) hitches++;
            if (Time.realtimeSinceStartup - stateAt < StateEvery) return;
            stateAt = Time.realtimeSinceStartup;
            string where = "";
            try
            {
                var gm = GameManager.Instance;
                if (gm != null && gm.PlayerGPS != null)
                    where = gm.PlayerGPS.CurrentRegionName + (gm.PlayerGPS.HasCurrentLocation ? " / " + gm.PlayerGPS.CurrentLocation.Name : "")
                        + (gm.PlayerEnterExit != null ? (gm.PlayerEnterExit.IsPlayerInsideBuilding ? " (inside)" : gm.PlayerEnterExit.IsPlayerInsideDungeon ? " (dungeon)" : " (outside)") : "");
            }
            catch { }
            Debug.Log(string.Format("[WeebState] [{0}] {1:0} fps avg, worst frame {2:0} ms, {3} hitch(es) in {4:0} s | window {5} | timeScale {6} | {7} | mem {8} MB, GC gen0 {9}",
                MarkRecorder.Now(), frames / Math.Max(0.001, sumMs / 1000.0), worst, hitches, sumMs / 1000.0, win, Time.timeScale, where,
                GC.GetTotalMemory(false) / (1024 * 1024), GC.CollectionCount(0)) + OpinionState());
            frames = 0; sumMs = 0; worst = 0; hitches = 0;
        }

        void Update()
        {
            string win = null;
            try { var top = DaggerfallWorkshop.Game.DaggerfallUI.UIManager.TopWindow; win = top != null ? top.GetType().Name : "none"; } catch { }
            if (On && win != lastWindow)
            {
                Debug.Log("[WeebHitch] [" + MarkRecorder.Now() + "] window -> " + win);
                // v1.6: mark every conversation open / close (the sheet then shows the transition frames)
                if (IsTalk(win) && !IsTalk(lastWindow)) MarkRecorder.Auto("talk open", "talk window opened (" + win + ")", 24);
                else if (IsTalk(lastWindow) && !IsTalk(win)) MarkRecorder.Auto("talk close", "talk window closed (" + lastWindow + " -> " + win + ")", 24);
                lastWindow = win;
            }
            if (!On || Time.realtimeSinceStartup - startedAt < 20f || ScriptTimer.Patching) return;   // skip loading / timer setup
            float ms = Time.unscaledDeltaTime * 1000f;
            int gc = GC.CollectionCount(0);
            PeriodicState(ms, win);
            if (ms >= ThresholdMs && MarkRecorder.SelfFrame >= Time.frameCount - 1)
                Debug.Log(string.Format("[WeebHitch] [{0}] {1:0} ms | caused by the mark readback itself, ignored", MarkRecorder.Now(), ms));
            else if (ms >= ThresholdMs)
            {
                var lines = new List<string>();
                lock (recent)
                    foreach (Entry e in recent)
                        if (e.Frame >= Time.frameCount - 1) lines.Add(e.Msg);
                if (lines.Count > 8) lines.RemoveRange(0, lines.Count - 8);
                string before = lines.Count > 0 ? string.Join(" || ", lines.ToArray()) : "-";
                MarkRecorder.Auto("hitch", string.Format("hitch {0:0} ms", ms), 8);
                Debug.Log(string.Format("[WeebHitch] [" + MarkRecorder.Now() + "] {0:0} ms | window {1} | GC +{2}{4} | logged around it: {3}", ms, win, gc - gc0, before, ScriptTimer.Report(ms) + EngineTimer.Report()));
            }
            gc0 = gc;
        }

        public static string Command(string[] args)
        {
            if (args.Length > 0 && args[0].Equals("off", StringComparison.OrdinalIgnoreCase)) { On = false; return "Hitch monitor off."; }
            float v;
            if (args.Length > 0 && float.TryParse(args[0], out v)) ThresholdMs = v;
            On = true;
            return "Hitch monitor on, threshold " + ThresholdMs + " ms (Player.log, lines start with [WeebHitch]).";
        }
    }
}
