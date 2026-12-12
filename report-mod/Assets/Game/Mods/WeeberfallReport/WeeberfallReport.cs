// Weeberfall Report: a tiny DFU mod for the Weeberfall Dev Tool.
// Console command "weeb_report" walks every region/location through the game's own loaders (so interior/location mods
// in the current load order are applied: RMB block overrides, building replacements) and writes
// <persistent data>/WeeberfallReport.json: the load order plus, aggregated, which interior NPC flats (archive/record)
// appear in which region / location type / building type / quality / building faction, and how often.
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
            mod.IsReady = true;
        }

        struct Key
        {
            public int Region, LocType, BldType, Quality, Faction, Archive, Record;
            public override int GetHashCode() { return ((((Region * 31 + LocType) * 31 + BldType) * 31 + Quality) * 131 + Faction) * 1031 + Archive * 257 + Record; }
            public override bool Equals(object o)
            {
                if (!(o is Key)) return false; var k = (Key)o;
                return k.Region == Region && k.LocType == LocType && k.BldType == BldType && k.Quality == Quality && k.Faction == Faction && k.Archive == Archive && k.Record == Record;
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

        static string Run(params string[] args)
        {
            var dfu = DaggerfallUnity.Instance;
            if (dfu == null || !dfu.IsReady) return "DFU is not ready.";
            var cr = dfu.ContentReader;
            int only = -1;
            if (args != null && args.Length > 0) int.TryParse(args[0], out only);
            var data = new Dictionary<Key, Val>();
            int locations = 0, failed = 0;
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
                    try { blocks = RMBLayout.GetLocationBuildingData(loc); }
                    catch (Exception) { failed++; continue; }
                    foreach (DFBlock block in blocks)
                    {
                        if (block.RmbBlock.SubRecords == null) continue;
                        for (int i = 0; i < block.RmbBlock.SubRecords.Length; i++)
                        {
                            var bd = block.RmbBlock.FldHeader.BuildingDataList[i];
                            var flats = block.RmbBlock.SubRecords[i].Interior.BlockFlatObjectRecords;
                            if (flats == null) continue;
                            foreach (var fl in flats)
                            {
                                if (!RDBLayout.IsNPCFlat(fl.TextureArchive)) continue;
                                var k = new Key { Region = r, LocType = (int)loc.MapTableData.LocationType, BldType = (int)bd.BuildingType,
                                                  Quality = bd.Quality, Faction = bd.FactionId, Archive = fl.TextureArchive, Record = fl.TextureRecord };
                                Val v;
                                if (!data.TryGetValue(k, out v)) data[k] = v = new Val();
                                v.Count++;
                                if (v.Examples.Count < 3 && !v.Examples.Contains(loc.Name)) v.Examples.Add(loc.Name);
                            }
                        }
                    }
                }
            }

            var sb = new StringBuilder();
            sb.Append("{\n\"tool\": \"WeeberfallReport 1\",\n\"date\": \"").Append(DateTime.Now.ToString("yyyy-MM-dd HH:mm")).Append("\",\n");
            sb.Append("\"dfu\": \"").Append(Esc(VersionInfo.DaggerfallUnityVersion)).Append("\",\n\"loadOrder\": [");
            bool first = true;
            if (ModManager.Instance != null)
                foreach (Mod m in ModManager.Instance.GetAllMods(true))
                {
                    if (!m.Enabled) continue;
                    sb.Append(first ? "" : ", ").Append('"').Append(Esc(m.Title)).Append('"'); first = false;
                }
            sb.Append("],\n\"locations\": ").Append(locations).Append(",\n\"failed\": ").Append(failed).Append(",\n");
            sb.Append("\"fields\": [\"region\", \"locationType\", \"buildingType\", \"quality\", \"faction\", \"archive\", \"record\", \"count\", \"examples\"],\n\"rows\": [\n");
            first = true;
            foreach (var kv in data)
            {
                var k = kv.Key; var v = kv.Value;
                sb.Append(first ? "" : ",\n").Append('[').Append(k.Region).Append(',').Append(k.LocType).Append(',').Append(k.BldType).Append(',')
                  .Append(k.Quality).Append(',').Append(k.Faction).Append(',').Append(k.Archive).Append(',').Append(k.Record).Append(',').Append(v.Count).Append(",[");
                for (int e = 0; e < v.Examples.Count; e++) sb.Append(e > 0 ? "," : "").Append('"').Append(Esc(v.Examples[e])).Append('"');
                sb.Append("]]");
                first = false;
            }
            sb.Append("\n]\n}\n");
            string path = Path.Combine(Application.persistentDataPath, "WeeberfallReport.json");
            File.WriteAllText(path, sb.ToString(), new UTF8Encoding(false));
            return string.Format("Wrote {0} rows from {1} locations ({2} failed) to {3}", data.Count, locations, failed, path);
        }
    }
}
