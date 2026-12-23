// Weeberfall Dev Tool Link: companion mod for the DFU Weeberfall Dev Tool (DfmodPacker.exe).
// Opens a localhost-only connection the tool's Weeberfall Editor connects to:
//   1. pick: press the pick key (default Keypad0, settable from the tool) while looking at / talking to an NPC -> the tool jumps to its NPCFR record.
//   2. records: the tool sends NPC Flat Replacer JSON files -> NPCFR's record list is rebuilt and the NPCs in the
//      current building / dungeon are replaced again, without restarting.
//   4. test room: fake the place's region / building faction / type / quality, spawn and despawn any NPC, teleport
//      into a building of a chosen type. Never saved: undone on leaving, reloading or switching test mode off.
//   3. tex: the tool sends changed PNGs -> loaded textures with that name are updated in place, and (with Harmony)
//      later texture loads get the new image too, also for images that are not in any .dfmod yet.
// Nothing is written to disk. Everything is undone by restarting the game.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using UnityEngine;
using DaggerfallWorkshop;
using DaggerfallWorkshop.Game;
using DaggerfallWorkshop.Game.Entity;
using DaggerfallWorkshop.Game.Guilds;
using DaggerfallWorkshop.Game.Questing;
using DaggerfallWorkshop.Game.UserInterfaceWindows;
using DaggerfallWorkshop.Game.UserInterface;
using DaggerfallWorkshop.Game.Utility.ModSupport;
using DaggerfallWorkshop.Utility;
using DaggerfallWorkshop.Utility.AssetInjection;
using DaggerfallConnect;
using DaggerfallConnect.Arena2;
using DaggerfallConnect.Utility;
using FullSerializer;

namespace WeeberfallDevLink
{
    public class DevLink : MonoBehaviour
    {
        public const string Version = "1.8.9";
        static Mod mod;
        public static DevLink Instance;

        int port = 47630;
        KeyCode pickKey = KeyCode.Keypad0;
        bool binding;
        bool sendAim = true;

        TcpListener listener;
        Thread thread;
        volatile bool running;
        TcpClient client;
        NetworkStream stream;
        readonly object sendLock = new object();
        readonly Queue<string> inbox = new Queue<string>();
        bool connected;

        float nextAim;
        int lastAimId = int.MinValue;

        [Invoke(StateManager.StateTypes.Start, 0)]
        public static void Init(InitParams initParams)
        {
            mod = initParams.Mod;
            var go = new GameObject("WeeberfallDevLink");
            DontDestroyOnLoad(go);
            Instance = go.AddComponent<DevLink>();
            try
            {
                var s = mod.GetSettings();
                string k = s.GetValue<string>("Link", "PickKey");
                if (!string.IsNullOrEmpty(k))
                {
                    try { Instance.pickKey = (KeyCode)Enum.Parse(typeof(KeyCode), k.Trim(), true); }
                    catch { Debug.LogWarning("[DevLink] Unknown PickKey '" + k + "', using Keypad0."); }
                }
                int p;
                if (int.TryParse(s.GetValue<string>("Link", "Port"), out p) && p > 1024 && p < 65536) Instance.port = p;
                Instance.sendAim = s.GetValue<bool>("Link", "SendAim");
            }
            catch (Exception e) { Debug.LogWarning("[DevLink] Settings not read, using defaults: " + e.Message); }
            mod.IsReady = true;
        }

        void Start()
        {
            try
            {
                listener = new TcpListener(IPAddress.Loopback, port);
                listener.Start();
                running = true;
                thread = new Thread(Serve) { IsBackground = true, Name = "WeeberfallDevLink" };
                thread.Start();
                Debug.Log("[DevLink] " + Version + " listening on 127.0.0.1:" + port + ", pick key " + pickKey + ".");
            }
            catch (Exception e) { Debug.LogWarning("[DevLink] Could not listen on port " + port + ": " + e.Message); }
        }

        void OnDestroy() { Shutdown(); }
        void OnApplicationQuit() { Shutdown(); }

        void Shutdown()
        {
            running = false;
            try { if (listener != null) listener.Stop(); } catch { }
            lock (sendLock) CloseClient();
        }

        // ---------------------------------------------------------------- connection (background thread)
        void Serve()
        {
            while (running)
            {
                TcpClient c;
                try { c = listener.AcceptTcpClient(); }
                catch { if (!running) return; Thread.Sleep(500); continue; }
                lock (sendLock) { CloseClient(); client = c; stream = c.GetStream(); }
                lock (inbox) inbox.Enqueue("{\"t\":\"_connected\"}");
                try
                {
                    var reader = new StreamReader(c.GetStream(), new UTF8Encoding(false));
                    string line;
                    while (running && (line = reader.ReadLine()) != null)
                        if (line.Length > 0) lock (inbox) inbox.Enqueue(line);
                }
                catch { }
                lock (sendLock) { if (client == c) CloseClient(); }
                lock (inbox) inbox.Enqueue("{\"t\":\"_disconnected\"}");
            }
        }

        void CloseClient()
        {
            try { if (stream != null) stream.Close(); } catch { }
            try { if (client != null) client.Close(); } catch { }
            stream = null; client = null;
        }

        public void Send(string json)
        {
            lock (sendLock)
            {
                if (stream == null) return;
                try { var b = Encoding.UTF8.GetBytes(json + "\n"); stream.Write(b, 0, b.Length); }
                catch { CloseClient(); }
            }
        }

        // ---------------------------------------------------------------- main thread
        void Update()
        {
            if (!HarmonyHook.Patched && HarmonyHook.Wanted && Time.realtimeSinceStartup >= HarmonyHook.NextTry)
                HarmonyHook.Apply();

            for (int n = 0; n < 20; n++)
            {
                string line;
                lock (inbox) { if (inbox.Count == 0) break; line = inbox.Dequeue(); }
                try { Handle(line); }
                catch (Exception e) { Debug.LogError("[DevLink] " + e); SendLog("Error: " + e.Message); }
            }

            if (binding) { CatchKey(); return; }
            if (Input.GetKeyDown(pickKey) && GameManager.Instance != null
                && (GameManager.Instance.IsPlayingGame() || DaggerfallUI.UIManager.TopWindow is DaggerfallTalkWindow))
                Pick(true);

            if (connected && sendAim && Time.realtimeSinceStartup >= nextAim)
            {
                nextAim = Time.realtimeSinceStartup + 0.3f;
                string how;
                var go = FindTarget(out how);
                int id = go ? go.GetInstanceID() : 0;
                if (id != lastAimId)
                {
                    lastAimId = id;
                    Send(go ? Describe(go, "look", how) : new J().S("t", "look").B("none", true).End());
                }
            }
        }

        void Handle(string line)
        {
            fsData data;
            if (fsJsonParser.Parse(line, out data).Failed || !data.IsDictionary) return;
            var d = data.AsDictionary;
            string t = Str(d, "t");
            switch (t)
            {
                case "_connected":
                    connected = true; lastAimId = int.MinValue;
                    DaggerfallUI.AddHUDText("Weeberfall Dev Tool connected");
                    break;
                case "_disconnected":
                    connected = false;
                    DaggerfallUI.AddHUDText("Weeberfall Dev Tool disconnected");
                    break;
                case "hello":
                    Send(new J().S("t", "hello").S("version", Version).S("key", pickKey.ToString())
                        .B("npcfr", Npcfr.Find()).S("npcfrWhy", Npcfr.Why ?? "").B("harmony", HarmonyHook.Available())
                        .B("shuffle", ShuffleBridge.Found()).S("shuffleVersion", ShuffleBridge.ModVersion())
                        .S("sa", Application.streamingAssetsPath ?? "").End());
                    break;
                case "ping": Send("{\"t\":\"pong\"}"); break;
                case "key":
                    {
                        string k = Str(d, "key");
                        try { pickKey = (KeyCode)Enum.Parse(typeof(KeyCode), k, true); }
                        catch { SendLog("Unknown key name: " + k); }
                        Send(new J().S("t", "key").S("key", pickKey.ToString()).End());
                        break;
                    }
                case "bindkey":
                    binding = true;
                    DaggerfallUI.AddHUDText("Dev Tool: press the key you want for picking NPCs (Escape cancels)", 4f);
                    break;
                case "pick": Pick(false); break;
                case "aim": if (d.ContainsKey("on") && d["on"].IsBool) { sendAim = d["on"].AsBool; lastAimId = int.MinValue; } break;
                case "records": ApplyRecords(d); break;
                case "refresh": StartCoroutine(Refresh("Refreshed")); break;
                case "tex": ApplyTextures(d); break;
                case "ctx": TestRoom.SetContext(d); break;
                case "spawn": TestRoom.Spawn(d); break;
                case "despawn": TestRoom.Despawn(Str(d, "what") ?? "aim"); break;
                case "svcboost": if (d.ContainsKey("on") && d["on"].IsBool && !d["on"].AsBool) SendLog(ServiceBoost.Undo()); break;
                case "goto": StartCoroutine(TestRoom.Goto(d)); break;
                case "reroll": DoReroll(Str(d, "what") ?? "room", Str(d, "mode") ?? "game"); break;
                case "back": StartCoroutine(TestRoom.Back()); break;
                case "services": ServiceNpcs.Send(); break;
                case "shuffle": ShuffleBridge.Handle(this, d); break;
                case "forget":
                    Npcfr.Overlay.Clear(); TexOverride.Clear();
                    if (Npcfr.Find())
                    {
                        string rep = Npcfr.Rebuild();
                        if (rep != null) rep += CensorBridge.ReapplyHidden();
                        if (rep != null) StartCoroutine(Refresh("Forgot the live changes. " + rep));
                    }
                    else SendLog("Forgot the live changes.");
                    break;
            }
        }

        public static string Str(Dictionary<string, fsData> d, string k)
        {
            fsData v;
            return d.TryGetValue(k, out v) && v.IsString ? v.AsString : null;
        }

        void CatchKey()
        {
            if (!Input.anyKeyDown) return;
            foreach (KeyCode k in Enum.GetValues(typeof(KeyCode)))
            {
                if (k == KeyCode.None || k == KeyCode.Mouse0 || k == KeyCode.Mouse1 || !Input.GetKeyDown(k)) continue;
                binding = false;
                if (k != KeyCode.Escape) pickKey = k;
                DaggerfallUI.AddHUDText(k == KeyCode.Escape ? "Dev Tool: pick key unchanged (" + pickKey + ")" : "Dev Tool pick key: " + pickKey);
                Send(new J().S("t", "key").S("key", pickKey.ToString()).B("bound", k != KeyCode.Escape).End());
                return;
            }
        }

        public void SendLog(string msg) { Send(new J().S("t", "log").S("msg", msg).End()); }

        // ---------------------------------------------------------------- 1. pick
        void Pick(bool fromKey)
        {
            string how;
            var go = FindTarget(out how);
            if (!go)
            {
                if (fromKey) DaggerfallUI.AddHUDText("Dev Tool: no NPC in sight");
                Send(new J().S("t", "pick").B("none", true).End());
                return;
            }
            if (fromKey && !connected) { DaggerfallUI.AddHUDText("Dev Tool is not connected (open its Game link panel)"); return; }
            Send(Describe(go, "pick", how));
            if (fromKey) DaggerfallUI.AddHUDText("Sent to the Dev Tool: " + NameOf(go));
        }

        static string NameOf(GameObject go)
        {
            var sn = go.GetComponent<StaticNPC>();
            if (sn) return sn.DisplayName;
            var m = go.GetComponent<MobilePersonNPC>();
            return m ? m.NameNPC : go.name;
        }

        public GameObject FindTarget(out string how)
        {
            how = "";
            if (GameManager.Instance == null) return null;
            if (DaggerfallUI.UIManager.TopWindow is DaggerfallTalkWindow && TalkManager.Instance && TalkManager.Instance.StaticNPC)
            {
                how = "talk";
                return TalkManager.Instance.StaticNPC.gameObject;
            }
            var cam = GameManager.Instance.MainCamera;
            if (!cam) return null;
            var hits = Physics.RaycastAll(new Ray(cam.transform.position, cam.transform.forward), 60f, ~0, QueryTriggerInteraction.Collide);
            Array.Sort(hits, (a, b) => a.distance.CompareTo(b.distance));
            foreach (var h in hits)
            {
                var tr = h.transform;
                if (tr.GetComponent<StaticNPC>() || tr.GetComponent<MobilePersonNPC>()) { how = "aim"; return tr.gameObject; }
                if (!h.collider.isTrigger && !tr.GetComponentInParent<PlayerMotor>()) break;   // a wall
            }
            return null;
        }

        string Describe(GameObject go, string kind, string how)
        {
            var j = new J().S("t", kind).S("how", how).S("name", NameOf(go)).S("object", go.name);
            var gm = GameManager.Instance;
            var gps = gm.PlayerGPS;
            var pe = gm.PlayerEnterExit;
            j.I("region", gps.CurrentRegionIndex).S("regionName", gps.CurrentRegionName ?? "");
            string loc = pe.IsPlayerInsideDungeon || pe.IsPlayerInsideDungeonCastle ? "Dungeon" : pe.IsPlayerInsideBuilding ? "Building" : "Exterior";
            j.S("loc", loc).B("test", TestRoom.On).B("spawned", TestRoom.IsSpawned(go));
            if (loc == "Building")
            {
                var b = pe.BuildingDiscoveryData;
                j.I("btype", (int)b.buildingType).S("btypeName", b.buildingType.ToString()).I("bfaction", b.factionID).I("quality", b.quality);
            }

            var sn = go.GetComponent<StaticNPC>();
            if (!sn) return j.B("static", false).End();
            var d = sn.Data;
            j.B("static", true).I("faction", d.factionID).I("seed", d.nameSeed).I("gender", (int)d.gender).I("race", (int)d.race)
             .B("quest", go.GetComponent<QuestResourceBehaviour>() != null);
            FactionFile.FactionData fd;
            if (gm.PlayerEntity.FactionData.GetFactionData(d.factionID, out fd))
                j.I("sgroup", fd.sgroup).S("factionName", fd.name ?? "");

            int ta = d.billboardArchiveIndex, tr = d.billboardRecordIndex, ra = -1, rr = -1, portrait = -1;
            var bb = go.GetComponent<Billboard>();
            bool npcfr = bb && bb.GetType().Name == "ReplacementBillboard";
            if (bb)
            {
                if (npcfr) { ra = bb.Summary.Archive; rr = bb.Summary.Record; }
                else if (ta == 0 && tr == 0) { ta = bb.Summary.Archive; tr = bb.Summary.Record; }
                if (npcfr)
                {
                    try
                    {
                        var hp = bb.GetType().GetProperty("HasCustomPortrait");
                        var cp = bb.GetType().GetProperty("CustomPortraitRecord");
                        if (hp != null && cp != null && (bool)hp.GetValue(bb, null)) portrait = (int)cp.GetValue(bb, null);
                    }
                    catch { }
                }
            }
            j.I("ta", ta).I("tr", tr).B("npcfr", npcfr).I("ra", ra).I("rr", rr).I("portrait", portrait);
            var mr = go.GetComponent<MeshRenderer>();
            if (mr && mr.sharedMaterial && mr.sharedMaterial.mainTexture) j.S("texture", mr.sharedMaterial.mainTexture.name ?? "");
            return j.End();
        }

        void DoReroll(string what, string mode)
        {
            if (!Npcfr.Find()) { SendLog("NPC Flat Replacer not found: " + Npcfr.Why); return; }
            var gm = GameManager.Instance;
            if (gm == null || !(gm.IsPlayerInsideBuilding || gm.IsPlayerInsideDungeon || gm.IsPlayerInsideCastle))
            { SendLog("Reroll: go inside a building or dungeon first."); return; }
            string modeName = mode == "all" ? "any record for the sprite" : mode == "fits" ? "every record that fits here" : "what the game can pick here";
            if (what == "aim")
            {
                string how;
                var go = FindTarget(out how);
                if (!go || !go.GetComponent<StaticNPC>()) { SendLog("Reroll: look at an NPC first."); return; }
                SendLog("Reroll " + NameOf(go) + " (" + modeName + "): " + Npcfr.Reroll(go, mode) + ".");
                lastAimId = int.MinValue;
                return;
            }
            int done = 0, skipped = 0;
            foreach (var sn in FindObjectsOfType<StaticNPC>())
            {
                if (!sn.gameObject.activeInHierarchy) continue;
                string r = Npcfr.Reroll(sn.gameObject, mode);
                if (r != null && r.StartsWith("now ")) done++; else skipped++;
            }
            SendLog("Rerolled " + done + " NPC(s) in the room (" + modeName + ")" + (skipped > 0 ? ", " + skipped + " had nothing to pick" : "") + ".");
            lastAimId = int.MinValue;
        }

        // ---------------------------------------------------------------- 2. records
        void ApplyRecords(Dictionary<string, fsData> d)
        {
            if (!Npcfr.Find()) { SendLog("NPC Flat Replacer not found: " + Npcfr.Why); return; }
            fsData files;
            if (d.TryGetValue("files", out files) && files.IsDictionary)
                foreach (var kv in files.AsDictionary)
                    if (kv.Value.IsString) Npcfr.Overlay[kv.Key] = kv.Value.AsString;
            string report = Npcfr.Rebuild();
            if (report == null) { SendLog("Could not rebuild NPC Flat Replacer's records: " + Npcfr.Why); return; }
            report += CensorBridge.ReapplyHidden();
            report += DpBridge.FeedRecords(Npcfr.Overlay.Values);
            report += CmBridge.Reload();
            if (!Npcfr.LastChangedNpcfr)
            {
                Send(new J().S("t", "applied").S("msg", report + " Only portrait data changed, so the NPCs were not replaced again "
                    + "(reopen the conversation to see it).").I("npcs", -1).End());
                return;
            }
            StartCoroutine(Refresh(report));
        }

        public IEnumerator Refresh(string what)
        {
            var gm = GameManager.Instance;
            if (gm == null || !(gm.IsPlayerInsideBuilding || gm.IsPlayerInsideDungeon || gm.IsPlayerInsideCastle))
            {
                Send(new J().S("t", "applied").S("msg", what + " NPC Flat Replacer only replaces NPCs inside buildings and dungeons; "
                    + "go inside to see it.").I("npcs", 0).End());
                yield break;
            }
            if (!Npcfr.Find()) { SendLog("NPC Flat Replacer not found: " + Npcfr.Why); yield break; }
            int reset = Npcfr.ResetNpcs();
            Npcfr.RequestPass();
            for (int i = 0; i < 12; i++) yield return null;   // NPCFR waits 5 frames before its pass
            Npcfr.ReapplyForced();
            int now = 0;
            foreach (var sn in FindObjectsOfType<StaticNPC>())
            {
                var b = sn.GetComponent<Billboard>();
                if (b && b.GetType().Name == "ReplacementBillboard") now++;
            }
            string msg = what + " " + now + " NPC(s) here use a replacement now (" + reset + " reset).";
            Send(new J().S("t", "applied").S("msg", msg).I("npcs", now).End());
            DaggerfallUI.AddHUDText("Dev Tool: NPCs updated");
            lastAimId = int.MinValue;
        }

        // ---------------------------------------------------------------- 3. textures
        static readonly Regex SpriteName = new Regex(@"^(\d+)_(\d+)-(\d+)$");

        void ApplyTextures(Dictionary<string, fsData> d)
        {
            fsData items;
            if (!d.TryGetValue("items", out items) || !items.IsList) return;
            int files = 0, live = 0, dp = 0; bool sprites = false;
            var bad = new List<string>();
            foreach (var it in items.AsList)
            {
                if (!it.IsDictionary) continue;
                string name = Str(it.AsDictionary, "name"), path = Str(it.AsDictionary, "path");
                if (string.IsNullOrEmpty(name) || string.IsNullOrEmpty(path)) continue;
                byte[] bytes;
                try { bytes = File.ReadAllBytes(path); }
                catch (Exception e) { bad.Add(name + " (" + e.Message + ")"); continue; }
                files++;
                live += TexOverride.Set(name, bytes);
                if (DpBridge.Inject(name, TexOverride.Get(name))) dp++;
                DpBridge.MarkLowArt(name);
                if (SpriteName.IsMatch(name)) sprites = true;
            }
            HarmonyHook.Wanted = true;
            string msg = "Images: " + files + " sent, " + live + " loaded texture(s) updated in place."
 + (dp > 0 ? " Dynamic Portraits: " + dp + " portrait frame(s) ready (reopen the conversation to see new ones)." : "")
                + (bad.Count > 0 ? " Could not read: " + string.Join(", ", bad.ToArray()) + "." : "")
                + (HarmonyHook.Patched ? "" : HarmonyHook.Available() ? "" : " Harmony is not installed, so images that are not loaded yet show after Save & build.");
            Send(new J().S("t", "texdone").S("msg", msg).I("files", files).I("live", live).End());
            bool refresh = !d.ContainsKey("refresh") || !d["refresh"].IsBool || d["refresh"].AsBool;
            if (sprites && refresh && Npcfr.Find()) StartCoroutine(Refresh("Images sent."));
        }
    }

    // ==================================================================== NPC Flat Replacer access (reflection)
    static class Npcfr
    {
        public static string Why;
        public static readonly Dictionary<string, string> Overlay = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        static Type frType, recType, entryType;
        static FieldInfo dictField, reqField, timeField, entryRecord, entryFrames, specField;
        static bool searched, ok;

        public static bool Find()
        {
            if (searched) return ok && Instance() != null;
            searched = true;
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                try { frType = asm.GetType("FlatReplacer.FlatReplacer", false); } catch { }
                if (frType != null) { recType = asm.GetType("FlatReplacer.FlatReplacementRecord", false); break; }
            }
            if (frType == null) { Why = "the NPC Flat Replacer mod is not loaded."; return false; }
            const BindingFlags F = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public;
            dictField = frType.GetField("flatReplacements", F);
            reqField = frType.GetField("replacementsRequested", F);
            timeField = frType.GetField("replacementTime", F);
            entryType = frType.GetNestedType("FlatReplacement", BindingFlags.NonPublic | BindingFlags.Public);
            if (entryType != null)
            {
                entryRecord = entryType.GetField("Record", F);
                entryFrames = entryType.GetField("AnimationFrames", F);
                specField = entryType.GetField("Specificity", F);
                if (specField != null && specField.FieldType != typeof(byte)) specField = null;
            }
            ok = recType != null && dictField != null && reqField != null && entryType != null && entryRecord != null;
            if (!ok) Why = "this NPC Flat Replacer version is different from the one the link was written for (missing "
                + (recType == null ? "record type " : "") + (dictField == null ? "flatReplacements " : "") + (reqField == null ? "replacementsRequested " : "")
                + (entryType == null || entryRecord == null ? "FlatReplacement " : "") + ").";
            else if (Instance() == null) Why = "NPC Flat Replacer has not started yet.";
            return ok && Instance() != null;
        }

        static object Instance()
        {
            var p = frType.GetProperty("Instance", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic);
            return p != null ? p.GetValue(null, null) : UnityEngine.Object.FindObjectOfType(frType);
        }

        static object Get(object o, string f)
        {
            var fi = recType.GetField(f);
            return fi != null ? fi.GetValue(o) : null;
        }

        static int GetInt(object o, string f, int def)
        {
            var v = Get(o, f);
            return v is int ? (int)v : def;
        }

        // Re-reads every NPCFR file the game sees, with the tool's versions laid over them by file name,
        // and replaces NPCFR's record table. -> report text, null on failure.
        public static List<string> LastNames = new List<string>();
        public static Dictionary<string, string> LastTexts = new Dictionary<string, string>();

        public static string Rebuild()
        {
            var dir = Path.Combine(Application.streamingAssetsPath, "FlatReplacements");
            var names = new List<string>();
            var texts = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            if (Directory.Exists(dir))
                foreach (var f in Directory.GetFiles(dir))
                {
                    var n = Path.GetFileName(f);
                    // 1.8.8 (folder renamed 1.8.9): CM / DP / censor keys may live in ConversationMode/<same name> (sidecar files); merge them
                    // in like CM and DP do, so a live reload keeps them. The tool's own texts (Overlay) already have them.
                    try { texts[n] = NpcSidecar.Merge(n, File.ReadAllText(f)); names.Add(n); } catch { }
                }
            int replaced = 0, added = 0;
            foreach (var kv in Overlay)
            {
                if (texts.ContainsKey(kv.Key)) replaced++; else { added++; names.Add(kv.Key); }
                texts[kv.Key] = kv.Value;
            }
            LastNames = names; LastTexts = texts;

            var listType = typeof(List<>).MakeGenericType(recType);
            var byKey = new Dictionary<uint, List<object>>();
            var order = new List<uint>();
            int records = 0, parsed = 0; var badFiles = new List<string>();
            bool npcfrChanged = !everBuilt; everBuilt = true;
            var sw = System.Diagnostics.Stopwatch.StartNew();
            foreach (var n in names)
            {
                // v1.2: a file whose text did not change since the last rebuild keeps its parsed records (parsing all
                // ~70 files took ~130 ms per edit).
                Parsed pf;
                if (!parsedFiles.TryGetValue(n, out pf) || pf.Text != texts[n])
                {
                    var old = pf;
                    pf = Parse(n, texts[n], listType);
                    parsedFiles[n] = pf; parsed++;
                    if (old == null || old.Sig != pf.Sig) npcfrChanged = true;
                }
                if (pf.Bad) { badFiles.Add(n); continue; }
                foreach (var kv in pf.Entries)
                {
                    if (specField != null) specField.SetValue(kv.Value, (byte)0);
                    List<object> bucket;
                    if (!byKey.TryGetValue(kv.Key, out bucket)) { byKey[kv.Key] = bucket = new List<object>(); order.Add(kv.Key); }
                    bucket.Add(kv.Value);
                    records++;
                }
            }
 LastChangedNpcfr = npcfrChanged;
            Debug.Log("[DevLink] NPCFR rebuild: " + (npcfrChanged ? "" : "no NPC Flat Replacer field changed, ") + + records + " records, " + parsed + " file(s) parsed, " + sw.ElapsedMilliseconds + " ms.");

            var dict = (IDictionary)Activator.CreateInstance(typeof(Dictionary<,>).MakeGenericType(typeof(uint), entryType.MakeArrayType()));
            foreach (var key in order)
            {
                var src = byKey[key];
                var arr = Array.CreateInstance(entryType, src.Count);
                for (int i = 0; i < src.Count; i++) arr.SetValue(src[i], i);
                dict.Add(key, arr);
            }
            try { dictField.SetValue(Instance(), dict); }
            catch (Exception ex) { Why = ex.Message; return null; }
            return "Records: " + records + " from " + names.Count + " file(s); the tool's version of " + replaced + " file(s) used"
                + (added > 0 ? ", " + added + " file(s) the game does not have added" : "")
                + (badFiles.Count > 0 ? "; NOT read (bad JSON): " + string.Join(", ", badFiles.ToArray()) : "") + ".";
        }

        public static bool LastChangedNpcfr;
        class Parsed { public string Text, Sig; public bool Bad; public List<KeyValuePair<uint, object>> Entries = new List<KeyValuePair<uint, object>>(); }
        static readonly Dictionary<string, Parsed> parsedFiles = new Dictionary<string, Parsed>(StringComparer.OrdinalIgnoreCase);
        static readonly Dictionary<string, Texture2D> texCache = new Dictionary<string, Texture2D>();
        static readonly fsSerializer serializer = new fsSerializer();
        static bool everBuilt;

        static Parsed Parse(string n, string text, Type listType)
        {
            var pf = new Parsed { Text = text };
            var cache = texCache;
            fsData data;
            object list = null;
            if (fsJsonParser.Parse(text, out data).Failed || serializer.TryDeserialize(data, listType, ref list).Failed || list == null)
            {
                pf.Bad = true; return pf;
            }
            foreach (var rec in (IList)list)
            {
                    int ta = GetInt(rec, "TextureArchive", -1), tr = GetInt(rec, "TextureRecord", -1);
                if (ta == -1 || tr == -1) continue;
                int ra = GetInt(rec, "ReplaceTextureArchive", -1), rr = GetInt(rec, "ReplaceTextureRecord", -1);
                string ftn = Get(rec, "FlatTextureName") as string;
                bool vanilla = ra > 0 && rr > -1, named = !string.IsNullOrEmpty(ftn), custom = true;
                Texture2D[] frames = null;
                if (!vanilla && named)
                {
                    var l = new List<Texture2D>();
                    Texture2D t;
                    while (TryTex(ftn + l.Count, cache, out t)) { t.filterMode = DaggerfallUI.Instance.GlobalFilterMode; l.Add(t); }
                    if (l.Count < 1) custom = false; else frames = l.ToArray();
                }
                if (!(custom || vanilla)) continue;
                var e = Activator.CreateInstance(entryType, true);
                entryRecord.SetValue(e, rec);
                if (entryFrames != null) entryFrames.SetValue(e, (!vanilla && named) ? frames : null);
                pf.Entries.Add(new KeyValuePair<uint, object>(((uint)ta << 16) + (uint)tr, e));
            }
            // What NPC Flat Replacer itself reads (its record fields), so edits of other keys (PortraitFocus, tags,
            // mouth...) don't make the NPCs around the player get replaced again.
            var sb = new StringBuilder();
            foreach (var rec in (IList)list)
                foreach (var f in recType.GetFields())
                {
                    var v = f.GetValue(rec);
                    var arr = v as Array;
                    if (arr != null) foreach (var x in arr) sb.Append(x).Append(',');
                    else sb.Append(v);
                    sb.Append('|');
                }
            pf.Sig = sb.ToString();
            return pf;
        }

        static bool TryTex(string name, Dictionary<string, Texture2D> cache, out Texture2D t)
        {
            if (cache.TryGetValue(name, out t)) return true;
            if (!TextureReplacement.TryImportTexture(name, true, out t)) return false;
            cache[name] = t;
            return true;
        }

        // Puts a vanilla billboard back on every NPC NPCFR replaced, so its next pass can choose again.
        public static int ResetNpcs()
        {
            int n = 0;
            foreach (var sn in UnityEngine.Object.FindObjectsOfType<StaticNPC>())
                if (ResetOne(sn.gameObject)) n++;
            return n;
        }

        // Puts a replaced NPC back on its original sprite. false when it was not replaced.
        public static bool ResetOne(GameObject go)
        {
            var sn = go.GetComponent<StaticNPC>();
            var old = go.GetComponent<Billboard>();
            if (!sn || !old || old.GetType().Name != "ReplacementBillboard") return false;
            var d = sn.Data;
            if (d.billboardArchiveIndex <= 0) return false;
            UnityEngine.Object.DestroyImmediate(old);
            go.transform.localScale = Vector3.one;
            var db = go.AddComponent<DaggerfallBillboard>();
            db.SetMaterial(d.billboardArchiveIndex, d.billboardRecordIndex);
            db.SetRMBPeopleData(d.factionID, d.flags);
            var col = go.GetComponent<BoxCollider>();
            if (col) col.size = new Vector3(db.Summary.Size.x, db.Summary.Size.y, col.size.z);
            GameObjectHelper.AlignBillboardToGround(go, db.Summary.Size, 8f);
            return true;
        }

        // ---- reroll: pick another record for an NPC. mode "game" = what NPC Flat Replacer itself can pick here
        // (top Priority, then Specificity), "fits" = every record whose conditions fit here, "all" = every record for
        // this sprite, conditions ignored. The pick holds until NPC Flat Replacer replaces the room again.
        static readonly System.Random rr = new System.Random();
        static MethodInfo replaceMethod;

        static bool Fits(object rec, int sgroup, bool building, bool dungeon, out int spec)
        {
            spec = 0;
            var gm = GameManager.Instance;
            int lt = GetInt(rec, "LocationTypes", 0);
            if (lt != 0) { if ((lt & (building ? 1 : dungeon ? 2 : 0)) == 0) return false; spec++; }
            var regs = Get(rec, "Regions") as int[];
            if (regs != null && regs.Length > 0 && regs[0] != -1)
            {
                int cur = gm.PlayerGPS.CurrentRegionIndex;
                if (Array.IndexOf(regs, cur) < 0) return false;
                spec += regs.Length == 1 ? 2 : 1;
            }
            int fac = GetInt(rec, "FactionId", -1), bt = GetInt(rec, "BuildingType", -1), sg = GetInt(rec, "SocialGroup", -1);
            int qmin = GetInt(rec, "QualityMin", 1), qmax = GetInt(rec, "QualityMax", 20);
            if (building)
            {
                var b = gm.PlayerEnterExit.BuildingDiscoveryData;
                if ((fac != -1 && fac != b.factionID) || (bt != -1 && bt != (int)b.buildingType) || b.quality < qmin || b.quality > qmax) return false;
            }
            else if (fac != -1) return false;
            if (sg != -1 && sg != sgroup) return false;
            if (qmin != 1) spec++;
            if (qmax != 20) spec++;
            if (sg == sgroup) spec++;
            if (fac != -1) spec++;
            if (bt != -1) spec++;
            return true;
        }

        public static string Reroll(GameObject go, string mode)
        {
            var sn = go.GetComponent<StaticNPC>();
            if (!sn) return null;
            if (go.GetComponent<QuestResourceBehaviour>()) return "quest NPC (NPC Flat Replacer never replaces those)";
            var gm = GameManager.Instance;
            var d = sn.Data;
            int ta = d.billboardArchiveIndex, tr = d.billboardRecordIndex;
            var bb = go.GetComponent<Billboard>();
            if (ta <= 0 && bb) { ta = bb.Summary.Archive; tr = bb.Summary.Record; }
            uint key = ((uint)ta << 16) + (uint)tr;
            var dict = dictField.GetValue(Instance()) as IDictionary;
            if (dict == null || !dict.Contains(key)) return "no record for " + ta + "_" + tr;
            var arr = (Array)dict[key];
            bool building = gm.IsPlayerInsideBuilding, dungeon = gm.IsPlayerInsideDungeon || gm.IsPlayerInsideCastle;
            FactionFile.FactionData fd; gm.PlayerEntity.FactionData.GetFactionData(d.factionID, out fd);
            var pool = new List<object>();
            int bestP = int.MinValue, bestS = -1;
            var specs = new List<int>();
            foreach (var e in arr)
            {
                var rec = entryRecord.GetValue(e);
                int spec = 0;
                if (mode != "all" && !Fits(rec, fd.sgroup, building, dungeon, out spec)) continue;
                pool.Add(e); specs.Add(spec);
                bestP = Math.Max(bestP, GetInt(rec, "Priority", 0));
            }
            if (mode == "game" && pool.Count > 0)
            {
                var p2 = new List<object>(); var s2 = new List<int>();
                for (int i = 0; i < pool.Count; i++)
                    if (GetInt(entryRecord.GetValue(pool[i]), "Priority", 0) == bestP) { p2.Add(pool[i]); s2.Add(specs[i]); bestS = Math.Max(bestS, specs[i]); }
                pool.Clear();
                for (int i = 0; i < p2.Count; i++) if (s2[i] == bestS) pool.Add(p2[i]);
            }
            if (pool.Count == 0) return "no record fits here";
            // don't pick the one it shows now, if there is another
            int curA = -1, curR = -1;
            if (bb && bb.GetType().Name == "ReplacementBillboard") { curA = bb.Summary.Archive; curR = bb.Summary.Record; }
            var others = pool.FindAll(e => { var r = entryRecord.GetValue(e); return GetInt(r, "ReplaceTextureArchive", -2) != curA || GetInt(r, "ReplaceTextureRecord", -2) != curR; });
            if (others.Count > 0) pool = others;
            var chosen = pool[rr.Next(pool.Count)];
            var crec = entryRecord.GetValue(chosen);
            object useEntry = chosen;
            if (mode == "all")
            {
                var clone = typeof(object).GetMethod("MemberwiseClone", BindingFlags.Instance | BindingFlags.NonPublic).Invoke(crec, null);
                recType.GetField("Regions").SetValue(clone, new int[] { -1 });
                foreach (var f in new[] { "FactionId", "BuildingType", "SocialGroup" }) recType.GetField(f).SetValue(clone, -1);
                recType.GetField("QualityMin").SetValue(clone, 1); recType.GetField("QualityMax").SetValue(clone, 20);
                recType.GetField("LocationTypes").SetValue(clone, 0);
                useEntry = Activator.CreateInstance(entryType, true);
                entryRecord.SetValue(useEntry, clone);
                if (entryFrames != null) entryFrames.SetValue(useEntry, entryFrames.GetValue(chosen));
            }
            if (replaceMethod == null) replaceMethod = frType.GetMethod("ReplaceBillboard", BindingFlags.Instance | BindingFlags.NonPublic);
            if (replaceMethod == null) return "NPC Flat Replacer's ReplaceBillboard not found";
            var ps = replaceMethod.GetParameters();
            var one = Array.CreateInstance(entryType, 1); one.SetValue(useEntry, 0);
            ResetOne(go);
            dict[key] = one;
            try
            {
                var lt = Enum.ToObject(ps[4].ParameterType.IsByRef ? ps[4].ParameterType.GetElementType() : ps[4].ParameterType, dungeon ? 2 : 1);
                replaceMethod.Invoke(Instance(), new object[] { go.transform, gm.PlayerGPS, gm, gm.PlayerEnterExit.BuildingDiscoveryData, lt });
            }
            finally { dict[key] = arr; }
            string label = recType.GetField("FlatTextureName") != null ? (Get(crec, "FlatTextureName") as string) : null;
            return "now " + GetInt(crec, "ReplaceTextureArchive", 0) + "_" + GetInt(crec, "ReplaceTextureRecord", 0)
                + (string.IsNullOrEmpty(label) ? "" : " (" + label + ")") + " (" + pool.Count + " choice(s))";
        }

        // "Spawn this record": put exactly this record on the NPC, whatever region / building / faction / priority say.
        public static readonly Dictionary<GameObject, string> Forced = new Dictionary<GameObject, string>();

        public static string Force(GameObject go, string recordJson)
        {
            if (!go || string.IsNullOrEmpty(recordJson)) return "nothing to force";
            if (replaceMethod == null) replaceMethod = frType.GetMethod("ReplaceBillboard", BindingFlags.Instance | BindingFlags.NonPublic);
            if (replaceMethod == null) return "NPC Flat Replacer's ReplaceBillboard not found";
            var listType = typeof(List<>).MakeGenericType(recType);
            var pf = Parse("__devlink_force", "[" + recordJson + "]", listType);
            if (pf.Bad || pf.Entries.Count == 0) return "the record could not be read (bad JSON, or its replacement graphics are missing)";
            var kv = pf.Entries[0];
            var rec = entryRecord.GetValue(kv.Value);
            recType.GetField("Regions").SetValue(rec, new int[] { -1 });
            foreach (var f in new[] { "FactionId", "BuildingType", "SocialGroup" }) recType.GetField(f).SetValue(rec, -1);
            recType.GetField("QualityMin").SetValue(rec, 1); recType.GetField("QualityMax").SetValue(rec, 20);
            recType.GetField("LocationTypes").SetValue(rec, 0);
            var pr = recType.GetField("Priority");
            if (pr != null && Convert.ToInt32(pr.GetValue(rec)) < 0) pr.SetValue(rec, Convert.ChangeType(0, pr.FieldType));
            var gm = GameManager.Instance;
            bool dungeon = gm.IsPlayerInsideDungeon || gm.IsPlayerInsideCastle;
            var dict = dictField.GetValue(Instance()) as IDictionary;
            if (dict == null) return "NPC Flat Replacer has no record table";
            uint key = kv.Key;
            object old = dict.Contains(key) ? dict[key] : null;
            var one = Array.CreateInstance(entryType, 1); one.SetValue(kv.Value, 0);
            ResetOne(go);
            dict[key] = one;
            try
            {
                var ps = replaceMethod.GetParameters();
                var lt = Enum.ToObject(ps[4].ParameterType.IsByRef ? ps[4].ParameterType.GetElementType() : ps[4].ParameterType, dungeon ? 2 : 1);
                replaceMethod.Invoke(Instance(), new object[] { go.transform, gm.PlayerGPS, gm, gm.PlayerEnterExit.BuildingDiscoveryData, lt });
            }
            catch (Exception e) { return "NPC Flat Replacer refused it: " + (e.InnerException ?? e).Message; }
            finally { if (old != null) dict[key] = old; else dict.Remove(key); }
            Forced[go] = recordJson;
            return "shows " + GetInt(rec, "ReplaceTextureArchive", 0) + "_" + GetInt(rec, "ReplaceTextureRecord", 0);
        }

        // after NPC Flat Replacer replaced the room again, the tested NPCs get their record back
        public static void ReapplyForced()
        {
            foreach (var kv in new List<KeyValuePair<GameObject, string>>(Forced))
            {
                if (!kv.Key) { Forced.Remove(kv.Key); continue; }
                Force(kv.Key, kv.Value);
            }
        }

        public static void RequestPass()
        {
            var inst = Instance();
            reqField.SetValue(inst, true);
            if (timeField != null) timeField.SetValue(inst, Convert.ChangeType(0, timeField.FieldType));
        }
    }

    // ==================================================================== live textures
    public static class TexOverride
    {
        static readonly Dictionary<string, byte[]> bytesByName = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
        static readonly Dictionary<string, Texture2D> texByName = new Dictionary<string, Texture2D>(StringComparer.OrdinalIgnoreCase);
        static readonly Regex SpriteName = new Regex(@"^(\d+)_(\d+)-(\d+)$");

        public static bool Any { get { return bytesByName.Count > 0; } }

        public static void Clear() { bytesByName.Clear(); texByName.Clear(); }

        // Stores the image and updates every loaded texture with this name. -> number of textures updated.
        public static int Set(string name, byte[] bytes)
        {
            bytesByName[name] = bytes;
            int n = 0;
            var done = new HashSet<Texture2D>();
            Texture2D ours;
            if (texByName.TryGetValue(name, out ours) && ours) { if (Load(ours, bytes)) n++; done.Add(ours); }
            foreach (var t in Resources.FindObjectsOfTypeAll<Texture2D>())
            {
                if (!t || done.Contains(t) || !string.Equals(t.name, name, StringComparison.OrdinalIgnoreCase)) continue;
                done.Add(t);
                if (Load(t, bytes)) n++;
                else n += Swap(name, t, Get(name));
            }
            // Loose-file sprites have no texture name: find them in DFU's billboard texture cache.
            var m = SpriteName.Match(name);
            if (m.Success)
            {
                CachedMaterial cm;
                var mr = DaggerfallUnity.Instance.MaterialReader;
                if (mr.GetCachedMaterialCustomBillboard(int.Parse(m.Groups[1].Value), int.Parse(m.Groups[2].Value), int.Parse(m.Groups[3].Value), out cm)
                    && cm.albedoMap && !done.Contains(cm.albedoMap) && Load(cm.albedoMap, bytes)) n++;
            }
            return n;
        }

        static bool Load(Texture2D t, byte[] bytes)
        {
            try
            {
                var fm = t.filterMode; var wm = t.wrapMode;
                if (!t.LoadImage(bytes)) return false;
                t.filterMode = fm; t.wrapMode = wm;
                return true;
            }
            catch (Exception e) { Debug.LogWarning("[DevLink] In-place update of " + t.name + " failed: " + e.Message); return false; }
        }

        // Fallback: point materials that show the old texture at our copy.
        static int Swap(string name, Texture2D old, Texture2D now)
        {
            if (!now) return 0;
            int n = 0;
            foreach (var r in UnityEngine.Object.FindObjectsOfType<Renderer>())
            {
                var mat = r.sharedMaterial;
                if (mat && mat.mainTexture == old) { mat.mainTexture = now; n++; }
            }
            return n > 0 ? 1 : 0;
        }

        // The texture the game should use for this name, or null.
        public static Texture2D Get(string name)
        {
            if (name == null || bytesByName.Count == 0) return null;
            byte[] b;
            if (!bytesByName.TryGetValue(name, out b)) return null;
            Texture2D t;
            if (texByName.TryGetValue(name, out t) && t) return t;
            t = new Texture2D(4, 4, TextureFormat.ARGB32, false);
            if (!t.LoadImage(b)) return null;
            t.name = name;
            t.filterMode = (FilterMode)DaggerfallUnity.Settings.MainFilterMode;
            t.wrapMode = TextureWrapMode.Clamp;
            texByName[name] = t;
            return t;
        }
    }

    // ==================================================================== Harmony (optional): later texture loads
    public static class HarmonyHook
    {
        public static bool Wanted, Patched;
        public static float NextTry;
        static bool waitLogged;

        public static bool Available()
        {
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
                try { if (asm.GetType("HarmonyLib.Harmony", false) != null) return true; } catch { }
            return false;
        }

        public static void Apply()
        {
            NextTry = Time.realtimeSinceStartup + 3f;
            try
            {
                Assembly h = null;
                foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
                    try { if (asm.GetType("HarmonyLib.Harmony", false) != null) { h = asm; break; } } catch { }
                if (h == null)
                {
                    if (!waitLogged) { waitLogged = true; Debug.Log("[DevLink] Harmony not loaded: images not loaded yet update after Save & build only."); }
                    return;
                }
                MethodInfo target = null;
                foreach (var mi in typeof(TextureReplacement).GetMethods(BindingFlags.Static | BindingFlags.NonPublic))
                {
                    if (mi.Name != "TryImportTexture") continue;
                    var ps = mi.GetParameters();
                    if (ps.Length == 5 && ps[0].ParameterType == typeof(string) && ps[1].ParameterType == typeof(string) && ps[4].IsOut) { target = mi; break; }
                }
                Patched = true;
                if (target == null) { Debug.LogWarning("[DevLink] TextureReplacement.TryImportTexture(path, name, ...) not found."); return; }
                var harmony = Activator.CreateInstance(h.GetType("HarmonyLib.Harmony"), "com.weeberfall.devlink");
                var hmType = h.GetType("HarmonyLib.HarmonyMethod");
                var prefix = Activator.CreateInstance(hmType, typeof(HarmonyHook).GetMethod("Prefix", BindingFlags.Static | BindingFlags.Public));
                MethodInfo patch = null;
                foreach (var m in harmony.GetType().GetMethods())
                {
                    if (m.Name != "Patch") continue;
                    var ps = m.GetParameters();
                    if (ps.Length >= 2 && ps[0].ParameterType == typeof(MethodBase) && ps[1].ParameterType == hmType) { patch = m; break; }
                }
                if (patch == null) { Debug.LogWarning("[DevLink] Harmony.Patch not found."); return; }
                var args = new object[patch.GetParameters().Length];
                args[0] = target; args[1] = prefix;
                patch.Invoke(harmony, args);
                var dpRaw = DpBridge.LoadFrameRawMethod();
                if (dpRaw != null)
                {
                    var args2 = new object[patch.GetParameters().Length];
                    args2[0] = dpRaw; args2[1] = Activator.CreateInstance(hmType, typeof(HarmonyHook).GetMethod("DpPrefix", BindingFlags.Static | BindingFlags.Public));
                    patch.Invoke(harmony, args2);
                }
                Debug.Log("[DevLink] Texture override hook applied (Harmony " + h.GetName().Version + ").");
            }
            catch (Exception e) { Patched = true; Debug.LogError("[DevLink] Harmony patch failed: " + e); }
        }

        // Generic patch helper for the test room (region override, save guard). Returns false without Harmony.
        public static bool PatchWith(MethodBase target, MethodInfo prefix, MethodInfo postfix)
        {
            try
            {
                Assembly h = null;
                foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
                    try { if (asm.GetType("HarmonyLib.Harmony", false) != null) { h = asm; break; } } catch { }
                if (h == null || target == null) return false;
                var harmony = Activator.CreateInstance(h.GetType("HarmonyLib.Harmony"), "com.weeberfall.devlink.test");
                var hmType = h.GetType("HarmonyLib.HarmonyMethod");
                MethodInfo patch = null;
                foreach (var m in harmony.GetType().GetMethods())
                {
                    if (m.Name != "Patch") continue;
                    var ps = m.GetParameters();
                    if (ps.Length >= 3 && ps[0].ParameterType == typeof(MethodBase) && ps[1].ParameterType == hmType && ps[2].ParameterType == hmType) { patch = m; break; }
                }
                if (patch == null) return false;
                var args = new object[patch.GetParameters().Length];
                args[0] = target;
                if (prefix != null) args[1] = Activator.CreateInstance(hmType, prefix);
                if (postfix != null) args[2] = Activator.CreateInstance(hmType, postfix);
                patch.Invoke(harmony, args);
                return true;
            }
            catch (Exception e) { Debug.LogError("[DevLink] Test room patch failed on " + target + ": " + e); return false; }
        }

        public static bool DpPrefix(string texName, ref Texture2D __result)
        {
            if (!TexOverride.Any) return true;
            var t = TexOverride.Get(texName);
            if (!t) return true;
            __result = t;
            return false;
        }

        public static bool Prefix(string name, ref Texture2D tex, ref bool __result)
        {
            if (!TexOverride.Any) return true;
            var t = TexOverride.Get(name);
            if (!t) return true;
            tex = t; __result = true;
            return false;
        }
    }

    // ==================================================================== Dynamic Portraits (optional, reflection)
    // DP keeps every portrait frame it looked for in a cache, misses included, so a new file (e.g. a first _Low portrait)
    // stays "missing" for the session. We put the sent frames into that cache, and feed sent NPCFR files to its
    // Lower click squares (PortraitFocus).
    static class DpBridge
    {
        static Type dp; static bool searched;
        const BindingFlags S = BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public;

        static Type Find()
        {
            if (searched) return dp;
            searched = true;
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                try { dp = asm.GetType("DynamicPortraits.DynamicPortraitsMain", false); } catch { }
                if (dp != null) break;
            }
            return dp;
        }

        public static MethodInfo LoadFrameRawMethod()
        {
            var t = Find();
            return t == null ? null : t.GetMethod("LoadFrameRaw", BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public, null, new[] { typeof(string) }, null);
        }

        public static bool Inject(string name, Texture2D tex)
        {
            if (tex == null || name.IndexOf(".RCI_", StringComparison.OrdinalIgnoreCase) < 0 && name.IndexOf(".CIF_", StringComparison.OrdinalIgnoreCase) < 0) return false;
            var t = Find();
            if (t == null) return false;
            try
            {
                var miss = t.GetField("frameMiss", S)?.GetValue(null) as HashSet<string>;
                var cache = t.GetField("frameCache", S)?.GetValue(null) as Dictionary<string, Texture2D>;
                var names = t.GetField("frameNames", S)?.GetValue(null) as Dictionary<Texture, string>;
                if (miss != null) miss.Remove(name);
                if (cache == null) return false;
                Texture2D old;
                if (cache.TryGetValue(name, out old) && old != null && old != tex) return true;   // DP's own copy was updated in place
                cache[name] = tex;
                if (names != null) names[tex] = name;
                return true;
            }
            catch (Exception e) { Debug.LogWarning("[DevLink] Dynamic Portraits cache: " + e.Message); return false; }
        }

        public static string FeedRecords(IEnumerable<string> texts)
        {
            var t = Find();
            if (t == null) return "";
            try
            {
                var load = t.GetMethod("LoadClickRecords", S);
                var parse = t.GetMethod("ParseClickJson", S);
                var fc = t.GetField("clickRecords", S); var fp = t.GetField("portraitRecords", S);
                if (load == null || parse == null || fc == null || fp == null) return "";
                // DP 1.9.0+: censored squares (ClickRegionsCen) sit in their own list; older DP has none
                var fcc = t.GetField("clickRecordsCen", S);
                var c = fc.GetValue(null) as IList; var p = fp.GetValue(null) as IList;
                var cc = fcc == null ? null : fcc.GetValue(null) as IList;
                if (baseClick == null || c == null || p == null || c != lastC || p != lastP || cc != lastCC)
                {
                    // the files' squares, read once (DP's own load parses every NPCFR JSON: slow)
                    load.Invoke(null, null);
                    c = fc.GetValue(null) as IList; p = fp.GetValue(null) as IList;
                    cc = fcc == null ? null : fcc.GetValue(null) as IList;
                    baseClick = new List<object>(); foreach (var o in c) baseClick.Add(o);
                    basePortrait = new List<object>(); foreach (var o in p) basePortrait.Add(o);
                    baseClickCen = new List<object>(); if (cc != null) foreach (var o in cc) baseClickCen.Add(o);
                }
                c.Clear(); foreach (var o in baseClick) c.Add(o);
                p.Clear(); foreach (var o in basePortrait) p.Add(o);
                if (cc != null) { cc.Clear(); foreach (var o in baseClickCen) cc.Add(o); }
                lastC = c; lastP = p; lastCC = cc;
                int c0 = c.Count, p0 = p.Count, cc0 = cc == null ? 0 : cc.Count;
                foreach (var text in texts) parse.Invoke(null, new object[] { text });
                MoveToFront(c, c0); MoveToFront(p, p0);   // the tool's versions win over the files on disk
                if (cc != null) MoveToFront(cc, cc0);
                return " Dynamic Portraits' Lower click squares updated.";
            }
            catch (Exception e) { Debug.LogWarning("[DevLink] Dynamic Portraits click squares: " + e.Message); return ""; }
        }

        static List<object> baseClick, basePortrait, baseClickCen;
        static IList lastC, lastP, lastCC;

        // Conversation Mode remembers per portrait whether it has any _Low art (files / .dfmod only) and frames the
        // Upper spot when not. A _Low frame sent from the tool counts as art.
        public static void MarkLowArt(string name)
        {
            int us = name.IndexOf(".RCI_", StringComparison.OrdinalIgnoreCase);
            if (us < 0 || name.IndexOf("_Low", StringComparison.OrdinalIgnoreCase) < 0) return;
            int end = us + 5;
            while (end < name.Length && char.IsDigit(name[end])) end++;
            try
            {
                Type cm = null;
                foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
                {
                    try { cm = asm.GetType("ConversationMode.ConversationModeMain", false); } catch { }
                    if (cm != null) break;
                }
                var f = cm == null ? null : cm.GetField("lowArt", S);
                var d = f == null ? null : f.GetValue(null) as Dictionary<string, bool>;
                if (d != null) d[name.Substring(0, end)] = true;
            }
            catch { }
        }

        static void MoveToFront(IList l, int from)
        {
            var added = new List<object>();
            for (int i = from; i < l.Count; i++) added.Add(l[i]);
            for (int i = l.Count - 1; i >= from; i--) l.RemoveAt(i);
            for (int i = 0; i < added.Count; i++) l.Insert(i, added[i]);
        }
    }


    // ==================================================================== 4. test room
    // Context override: NPC Flat Replacer reads the region (PlayerGPS.CurrentRegionIndex), the building
    // (PlayerEnterExit.BuildingDiscoveryData: factionID, buildingType, quality) and the NPC's own faction (social group).
    // Region needs Harmony (postfix on the getter); the building data has a public setter. The real building data is
    // put back around every save (Harmony on SerializablePlayer.GetSaveData), when test mode goes off, and on leaving.
    public static class TestRoom
    {
        public static bool On;
        public static int Region = -1, BType = -1, BFaction = -1, Quality = -1;
        static bool patched, havePatch, haveReal;
        static PlayerGPS.DiscoveredBuilding real;
        static readonly List<GameObject> spawned = new List<GameObject>();
        static readonly List<GameObject> hidden = new List<GameObject>();
        static DFPosition backPixel; static bool haveBack;
        static int spawnCount;
        static readonly System.Random rng = new System.Random();

        static DevLink L { get { return DevLink.Instance; } }

        static int Int(Dictionary<string, fsData> d, string k, int def)
        {
            fsData v;
            if (!d.TryGetValue(k, out v)) return def;
            if (v.IsInt64) return (int)v.AsInt64;
            if (v.IsDouble) return (int)v.AsDouble;
            return def;
        }

        public static bool IsSpawned(GameObject go) { return go && spawned.Contains(go); }

        static void EnsurePatches()
        {
            if (patched) return;
            patched = true;
            var getter = typeof(PlayerGPS).GetProperty("CurrentRegionIndex").GetGetMethod();
            havePatch = HarmonyHook.PatchWith(getter, null, typeof(TestRoom).GetMethod("RegionPostfix"));
            if (havePatch)
            {
                var gsd = typeof(DaggerfallWorkshop.Game.Serialization.SerializablePlayer).GetMethod("GetSaveData");
                HarmonyHook.PatchWith(gsd, typeof(TestRoom).GetMethod("SavePrefix"), typeof(TestRoom).GetMethod("SavePostfix"));
            }
            PlayerEnterExit.OnTransitionInterior += OnInterior;
            PlayerEnterExit.OnTransitionExterior += OnLeave;
            PlayerEnterExit.OnTransitionDungeonInterior += OnInterior;
            PlayerEnterExit.OnTransitionDungeonExterior += OnLeave;
            DaggerfallWorkshop.Game.Serialization.SaveLoadManager.OnStartLoad += OnLoadStart;
        }

        public static void RegionPostfix(ref int __result) { if (On && Region >= 0) __result = Region; }
        public static void SavePrefix() { if (On) PutRealBack(); }
        public static void SavePostfix() { if (On) ApplyBuilding(); }

        static void OnInterior(PlayerEnterExit.TransitionEventArgs args)
        {
            spawned.Clear(); hidden.Clear(); haveReal = false;
            if (On) ApplyBuilding();
        }
        static void OnLeave(PlayerEnterExit.TransitionEventArgs args) { spawned.Clear(); hidden.Clear(); haveReal = false; }
        static void OnLoadStart(DaggerfallWorkshop.Game.Serialization.SaveData_v1 data)
        {
            spawned.Clear(); hidden.Clear(); haveReal = false;
            if (On) { On = false; L.Send(new J().S("t", "ctx").B("on", false).S("msg", "Fake place switched off: a save was loaded.").End()); }
        }

        static bool InBuilding { get { var gm = GameManager.Instance; return gm != null && gm.IsPlayerInsideBuilding; } }

        static void ApplyBuilding()
        {
            if (!InBuilding) return;
            var pe = GameManager.Instance.PlayerEnterExit;
            if (!haveReal) { real = pe.BuildingDiscoveryData; haveReal = true; }
            var b = real;
            if (BFaction >= 0) b.factionID = BFaction;
            if (BType >= 0) b.buildingType = (DFLocation.BuildingTypes)BType;
            if (Quality >= 0) b.quality = Quality;
            pe.BuildingDiscoveryData = b;
        }

        static void PutRealBack()
        {
            if (!haveReal || !InBuilding) return;
            var pe = GameManager.Instance.PlayerEnterExit;
            if (pe.BuildingDiscoveryData.buildingKey == real.buildingKey) pe.BuildingDiscoveryData = real;
        }

        // the faked building type decides shop / tavern behaviour too (test room: shops always open)
        static void ShopFlags()
        {
            if (!InBuilding) return;
            var pe = GameManager.Instance.PlayerEnterExit;
            var t = pe.BuildingDiscoveryData.buildingType;
            pe.IsPlayerInsideOpenShop = RMBLayout.IsShop(t);
            pe.IsPlayerInsideTavern = RMBLayout.IsTavern(t);
        }

        static void SendCtx(string msg, bool set)
        {
            var gm = GameManager.Instance;
            var j = new J().S("t", "ctx").B("on", On).S("msg", msg).B("regionOk", havePatch).B("set", set);
            if (gm != null)
            {
                var pe0 = gm.PlayerEnterExit;
                j.S("loc", pe0.IsPlayerInsideDungeon || pe0.IsPlayerInsideDungeonCastle ? "Dungeon" : pe0.IsPlayerInsideBuilding ? "Building" : "Exterior");
                j.I("region", gm.PlayerGPS.CurrentRegionIndex);
                if (InBuilding)
                {
                    var b = gm.PlayerEnterExit.BuildingDiscoveryData;
                    j.I("btype", (int)b.buildingType).I("bfaction", b.factionID).I("quality", b.quality);
                    FactionFile.FactionData f;
                    if (b.factionID > 0 && gm.PlayerEntity.FactionData.GetFactionData(b.factionID, out f)) j.S("bfname", f.name);
                }
            }
            L.Send(j.End());
        }

        public static void SetContext(Dictionary<string, fsData> d)
        {
            EnsurePatches();
            fsData on;
            bool want = d.TryGetValue("on", out on) && on.IsBool ? on.AsBool : true;
            Region = Int(d, "region", -1); BType = Int(d, "btype", -1); BFaction = Int(d, "bfaction", -1); Quality = Int(d, "quality", -1);
            if (!want)
            {
                PutRealBack(); haveReal = false; On = false;
                foreach (var g in hidden) if (g) g.SetActive(true);
                hidden.Clear();
            }
            else { On = true; ApplyBuilding(); }
            string msg = !On ? "Fake place off: the real region and building are back."
                : "Fake place on." + (Region >= 0 && !havePatch ? " Harmony is not loaded, so the region can't be faked (the rest works)." : "")
                  + (InBuilding ? "" : " Building values apply once you are inside a building.");
            ShopFlags();
            SendCtx(msg, false);
            var gm = GameManager.Instance;
            if (gm != null && (gm.IsPlayerInsideBuilding || gm.IsPlayerInsideDungeon || gm.IsPlayerInsideCastle) && Npcfr.Find())
                L.StartCoroutine(L.Refresh(On ? "Test context set." : "Test context cleared."));
        }

        // ---- spawn / despawn
        static Transform PeopleNode(out bool dungeon)
        {
            dungeon = false;
            var gm = GameManager.Instance;
            if (gm.IsPlayerInsideBuilding)
            {
                foreach (Transform t in gm.InteriorParent.transform)
                    if (t.name.StartsWith("DaggerfallInterior"))
                    {
                        var n = t.Find("People Flats");
                        if (!n) { n = new GameObject("People Flats").transform; n.parent = t; }
                        return n;
                    }
                return null;
            }
            if (!gm.IsPlayerInside)
            {   // outside: a holder under the town (or the world), for "Spawn this record" anywhere
                var parent = gm.StreamingWorld && gm.StreamingWorld.CurrentPlayerLocationObject ? gm.StreamingWorld.CurrentPlayerLocationObject.transform : null;
                var holder = parent ? parent.Find("DevLink Test People") : GameObject.Find("DevLink Test People") ? GameObject.Find("DevLink Test People").transform : null;
                if (!holder) { holder = new GameObject("DevLink Test People").transform; holder.parent = parent; }
                return holder;
            }
            if (gm.IsPlayerInsideDungeon || gm.IsPlayerInsideCastle)
            {
                dungeon = true;
                Transform best = null; float bd = float.MaxValue;
                var p = gm.PlayerObject.transform.position;
                foreach (Transform t in gm.DungeonParent.transform)
                {
                    if (!t.name.StartsWith("DaggerfallDungeon")) continue;
                    foreach (Transform block in t)
                    {
                        var f = block.Find("Flats");
                        if (!f) continue;
                        float dist = (block.position - p).sqrMagnitude;
                        if (dist < bd) { bd = dist; best = f; }
                    }
                }
                return best;
            }
            return null;
        }

        static int FactionFor(int sgroup, int npcFaction)
        {
            if (npcFaction >= 0) return npcFaction;
            var fd = GameManager.Instance.PlayerEntity.FactionData;
            FactionFile.FactionData f;
            var bdata = GameManager.Instance.PlayerEnterExit.BuildingDiscoveryData;
            if (sgroup < 0) return InBuilding && bdata.factionID > 0 ? bdata.factionID : 0;   // like the room's own NPCs
            if (InBuilding && bdata.factionID > 0 && fd.GetFactionData(bdata.factionID, out f) && f.sgroup == sgroup) return bdata.factionID;
            foreach (var kv in fd.FactionDict)
                if (kv.Value.sgroup == sgroup && kv.Value.type == (int)FactionFile.FactionTypes.Group) return kv.Key;
            foreach (var kv in fd.FactionDict)
                if (kv.Value.sgroup == sgroup) return kv.Key;
            return 0;
        }

        public static void Spawn(Dictionary<string, fsData> d)
        {
            var gm = GameManager.Instance;
            bool dungeon = false;
            ServiceNpcs.Svc svc = null;
            string svcKey = DevLink.Str(d, "svc");
            if (svcKey != null && gm != null)
            {
                svc = ServiceNpcs.Find(svcKey);
                if (svc == null) { L.SendLog("Spawn: unknown service NPC " + svcKey + "."); return; }
                if (!InBuilding && Int(d, "x", -1) >= 0)
                {   // outside (or in a dungeon): walk into a building of that type first, then spawn there
                    var g = new Dictionary<string, fsData>(d); g.Remove("x"); g.Remove("y");
                    var go2 = new Dictionary<string, fsData> { { "x", d["x"] }, { "y", d["y"] }, { "type", new fsData((long)svc.BType) }, { "spawn", new fsData(g) } };
                    L.StartCoroutine(Goto(go2));
                    return;
                }
                if (!InBuilding) { L.SendLog("Spawn service NPC: go inside a building first (services read the building)."); return; }
                EnsurePatches();
                On = true;
                if (svc.BType >= 0) BType = svc.BType;
                if (svc.BFaction >= 0) BFaction = svc.BFaction;
                ApplyBuilding();
                ShopFlags();
                var bt = gm.PlayerEnterExit.BuildingDiscoveryData.buildingType;
                d = new Dictionary<string, fsData>(d);
                d["faction"] = new fsData((long)svc.Faction);
                d.Remove("sgroup");
                SendCtx("Fake place on: " + svc.Group + ", " + svc.Label + " (building " + bt + ", faction " + gm.PlayerEnterExit.BuildingDiscoveryData.factionID + ").", true);
                fsData bv;
                if (d.TryGetValue("boost", out bv) && bv.IsBool && bv.AsBool) L.SendLog(ServiceBoost.Apply(svc));
            }
            var node = gm == null ? null : PeopleNode(out dungeon);
            string force = DevLink.Str(d, "force");
            if (!node) { L.SendLog("Spawn: could not find a place to put the NPC here."); return; }
            if (force == null && !gm.IsPlayerInside) { L.SendLog("Spawn: go inside a building or dungeon first (NPC Flat Replacer only replaces NPCs there; Spawn this record works anywhere)."); return; }
            int ta = Int(d, "ta", -1), tr = Int(d, "tr", 0), count = Math.Max(1, Math.Min(20, Int(d, "count", 1)));
            if (ta < 0) { L.SendLog("Spawn: no texture archive given."); return; }
            int faction = FactionFor(Int(d, "sgroup", -1), Int(d, "faction", -1));
            int gender = Int(d, "gender", -1);   // 0 male, 1 female, -1 from the sprite's FLATS.CFG
            if (gender < 0)
            {
                FlatsFile.FlatData cfg;
                gender = DaggerfallUnity.Instance.ContentReader.FlatsFileReader.GetFlatData(FlatsFile.GetFlatID(ta, tr), out cfg) && cfg.gender.Contains("2") ? 1 : 0;
            }
            int seed = Int(d, "seed", -1);
            var cam = gm.MainCamera.transform;
            var fwd = Vector3.ProjectOnPlane(cam.forward, Vector3.up).normalized;
            if (fwd.sqrMagnitude < 0.01f) fwd = gm.PlayerObject.transform.forward;
            var right = Vector3.Cross(Vector3.up, fwd);
            int made = 0;
            for (int i = 0; i < count; i++)
            {
                float side = (i - (count - 1) / 2f) * 1.1f;
                Vector3 at = gm.PlayerObject.transform.position + fwd * 2.2f + right * side;
                RaycastHit hit;
                if (Physics.Raycast(at + Vector3.up * 1.5f, Vector3.down, out hit, 6f, ~0, QueryTriggerInteraction.Ignore)) at = hit.point;

                var rec = new DaggerfallConnect.DFBlock.RmbBlockPeopleRecord();
                rec.TextureArchive = ta; rec.TextureRecord = tr; rec.FactionID = (short)faction;
                rec.Flags = (byte)(gender == 1 ? 32 : 0);
                rec.Position = seed >= 0 && count == 1 ? seed : rng.Next(1, int.MaxValue);
                Vector3 local = node.InverseTransformPoint(at);
                rec.XPos = (int)(local.x / MeshReader.GlobalScale); rec.YPos = (int)(-local.y / MeshReader.GlobalScale); rec.ZPos = (int)(local.z / MeshReader.GlobalScale);

                var go = GameObjectHelper.CreateDaggerfallBillboardGameObject(ta, tr, node);
                if (!go) continue;
                go.name = "DevLink test NPC " + (++spawnCount) + " [" + ta + "_" + tr + "]";
                if (!go.GetComponent<Collider>()) { var col = go.AddComponent<BoxCollider>(); col.isTrigger = true; }
                var bb = go.GetComponent<Billboard>();
                go.transform.position = at + new Vector3(0, bb.Summary.Size.y / 2, 0);
                bb.SetRMBPeopleData(rec);
                var npc = go.AddComponent<StaticNPC>();
                if (dungeon) npc.SetLayoutData(rec, 0); else npc.SetLayoutData(rec, gm.PlayerEnterExit.BuildingDiscoveryData.buildingKey);
                spawned.Add(go);
                if (force != null && Npcfr.Find()) forcedNow.Add(go);
                made++;
            }
            FactionFile.FactionData fdat; string fname = gm.PlayerEntity.FactionData.GetFactionData(faction, out fdat) ? fdat.name : "?";
            L.SendLog("Spawned " + made + " x " + ta + "_" + tr + " (faction " + faction + " " + fname + ", social group " + fdat.sgroup + ", "
                + (gender == 1 ? "female" : "male") + ").");
            if (force != null && Npcfr.Find())
            {
                string res = "";
                foreach (var g in forcedNow) res = Npcfr.Force(g, force);
                forcedNow.Clear();
                L.SendLog("Spawn this record: the spawned NPC " + res + ", ignoring region, building, faction, quality and Priority. "
                    + "It keeps this record until you remove it.");
                return;
            }
            if (Npcfr.Find()) L.StartCoroutine(L.Refresh("Spawned."));
        }
        static readonly List<GameObject> forcedNow = new List<GameObject>();

        public static void Despawn(string what)
        {
            int n = 0;
            if (what == "aim")
            {
                string how;
                var go = L.FindTarget(out how);
                if (!go || !go.GetComponent<StaticNPC>()) { L.SendLog("Despawn: look at an NPC first."); return; }
                if (spawned.Remove(go)) UnityEngine.Object.Destroy(go); else { go.SetActive(false); hidden.Add(go); }
                n = 1;
            }
            else if (what == "spawned")
            {
                foreach (var g in spawned) if (g) { UnityEngine.Object.Destroy(g); n++; }
                spawned.Clear(); Npcfr.Forced.Clear();
            }
            else if (what == "clear")   // hide the room's own NPCs
            {
                foreach (var sn in UnityEngine.Object.FindObjectsOfType<StaticNPC>())
                {
                    var g = sn.gameObject;
                    if (spawned.Contains(g) || !g.activeSelf) continue;
                    g.SetActive(false); hidden.Add(g); n++;
                }
            }
            else if (what == "restore")
            {
                foreach (var g in hidden) if (g) { g.SetActive(true); n++; }
                hidden.Clear();
            }
            L.SendLog(what == "restore" ? "Brought back " + n + " hidden NPC(s)." : what == "clear" ? "Hid " + n + " of the room's own NPC(s) (Restore brings them back)."
                : "Removed " + n + " NPC(s).");
        }

        // ---- teleport into a building of a chosen type
        public static IEnumerator Goto(Dictionary<string, fsData> d)
        {
            var gm = GameManager.Instance;
            int x = Int(d, "x", -1), y = Int(d, "y", -1), want = Int(d, "type", -1);
            if (gm == null || x < 0 || y < 0) { L.SendLog("Teleport: no place given."); yield break; }
            var pe = gm.PlayerEnterExit; var gps = gm.PlayerGPS; var world = gm.StreamingWorld;
            if (!haveBack) { backPixel = gps.CurrentMapPixel; haveBack = true; }   // Back = where you were before the first teleport
            if (pe.IsPlayerInsideDungeon || pe.IsPlayerInsideDungeonCastle) { pe.TransitionDungeonExteriorImmediate(); }
            else if (pe.IsPlayerInside) { pe.TransitionExterior(); }
            for (int i = 0; i < 10; i++) yield return null;
            L.SendLog("Teleporting...");
            world.TeleportToCoordinates(x, y, StreamingWorld.RepositionMethods.RandomStartMarker);
            float until = Time.realtimeSinceStartup + 40f;
            BuildingDirectory dir = null;
            while (Time.realtimeSinceStartup < until)
            {
                yield return null;
                if (world.IsInit || world.IsRepositioningPlayer || !world.IsReady) continue;
                if (!world.CurrentPlayerLocationObject) continue;
                dir = world.GetCurrentBuildingDirectory();
                if (dir) break;
            }
            if (!dir) { L.SendLog("Teleport: the town did not finish loading (or this map pixel has no town)."); yield break; }
            for (int i = 0; i < 10; i++) yield return null;

            var picks = new List<KeyValuePair<DaggerfallStaticDoors, StaticDoor>>();
            var fallback = new List<KeyValuePair<DaggerfallStaticDoors, StaticDoor>>();
            foreach (var sd in world.CurrentPlayerLocationObject.GetComponentsInChildren<DaggerfallStaticDoors>())
            {
                if (sd.Doors == null) continue;
                foreach (var door in sd.Doors)
                {
                    if (door.doorType != DoorTypes.Building) continue;
                    BuildingSummary bs;
                    if (!dir.GetBuildingSummary(door.buildingKey, out bs)) continue;
                    var kv = new KeyValuePair<DaggerfallStaticDoors, StaticDoor>(sd, door);
                    if (want < 0 || (int)bs.BuildingType == want) picks.Add(kv);
                    else if (RMBLayout.IsTavern(bs.BuildingType)) fallback.Add(kv);
                }
            }
            var list = picks.Count > 0 ? picks : fallback;
            if (list.Count == 0) { L.SendLog("Teleport: arrived, but found no building to enter here."); yield break; }
            var pick = list[rng.Next(list.Count)];
            gps.DiscoverBuilding(pick.Value.buildingKey);
            PlayerGPS.DiscoveredBuilding db;
            if (!gps.GetDiscoveredBuilding(pick.Value.buildingKey, out db)) { L.SendLog("Teleport: could not read the building."); yield break; }
            pe.BuildingDiscoveryData = db;
            pe.IsPlayerInsideOpenShop = RMBLayout.IsShop(db.buildingType);   // test room: shops always open
            pe.IsPlayerInsideTavern = RMBLayout.IsTavern(db.buildingType);
            pe.IsPlayerInsideResidence = RMBLayout.IsResidence(db.buildingType);
            pe.TransitionInterior(pick.Key.transform, pick.Value, true, false);
            fsData then;
            if (d.TryGetValue("spawn", out then) && then.IsDictionary)
            {
                float t0 = Time.realtimeSinceStartup + 15f;
                while (!GameManager.Instance.IsPlayerInsideBuilding && Time.realtimeSinceStartup < t0) yield return null;
                for (int i = 0; i < 30; i++) yield return null;
                Spawn(then.AsDictionary);
            }
            L.SendLog("Entered " + (string.IsNullOrEmpty(db.displayName) ? db.buildingType.ToString() : db.displayName) + " (" + db.buildingType + ")"
                + (picks.Count == 0 && want >= 0 ? ": no building of the wanted type in this town, took a tavern." : "."));
        }

        public static IEnumerator Back()
        {
            var gm = GameManager.Instance;
            if (!haveBack || gm == null) { L.SendLog("Back: nothing to go back to."); yield break; }
            var pe = gm.PlayerEnterExit;
            if (pe.IsPlayerInsideDungeon || pe.IsPlayerInsideDungeonCastle) pe.TransitionDungeonExteriorImmediate();
            else if (pe.IsPlayerInside) pe.TransitionExterior();
            for (int i = 0; i < 10; i++) yield return null;
            gm.StreamingWorld.TeleportToCoordinates(backPixel.X, backPixel.Y, StreamingWorld.RepositionMethods.RandomStartMarker);
            haveBack = false;
            L.SendLog("Back outside where you came from.");
        }
    }

    // ==================================================================== service NPCs (every kind the game's PlayerActivate.StaticNPCClick serves)
    // Source: DFU 1.1.1 PlayerActivate.StaticNPCClick + Guilds/Services.cs (GuildNpcServices) + RMBLayout.IsShop/IsRepairShop +
    // FactionFile (WitchesCoven) + services other mods registered at runtime (Services.Register*Service).
    public static class ServiceNpcs
    {
        public class Svc { public string Key, Group, Label; public int Faction, BType = -1, BFaction = -1; }
        static List<Svc> list;

        static readonly Dictionary<string, Temple.Divines> TemplePrefix = new Dictionary<string, Temple.Divines> {
            { "TAk", Temple.Divines.Akatosh }, { "TAr", Temple.Divines.Arkay }, { "TDi", Temple.Divines.Dibella }, { "TJu", Temple.Divines.Julianos },
            { "TKy", Temple.Divines.Kynareth }, { "TMa", Temple.Divines.Mara }, { "TSt", Temple.Divines.Stendarr }, { "TZe", Temple.Divines.Zenithar } };

        static string FName(int id)
        {
            FactionFile.FactionData f;
            return GameManager.Instance.PlayerEntity.FactionData.GetFactionData(id, out f) ? f.name : ("faction " + id);
        }

        static string Label(GuildNpcServices v)
        {
            try { return Services.GetServiceLabelText(Services.GetService(v)); } catch (Exception) { return v.ToString(); }
        }

        // temple building = the deity's temple order (first child, like GuildManager.GetGuildGroup), else the deity itself
        static int TempleFaction(Temple.Divines d)
        {
            FactionFile.FactionData f;
            if (GameManager.Instance.PlayerEntity.FactionData.GetFactionData((int)d, out f) && f.children != null && f.children.Count > 0) return f.children[0];
            return (int)d;
        }

        static object Field(string name)
        {
            var fi = typeof(Services).GetField(name, BindingFlags.NonPublic | BindingFlags.Static);
            return fi == null ? null : fi.GetValue(null);
        }

        static int bt(DFLocation.BuildingTypes t) { return (int)t; }

        public static List<Svc> All()
        {
            if (list != null) return list;
            var l = new List<Svc>();
            int hall = bt(DFLocation.BuildingTypes.GuildHall);
            var seen = new HashSet<int>();
            foreach (GuildNpcServices v in Enum.GetValues(typeof(GuildNpcServices)))
            {
                int id = (int)v; seen.Add(id);
                string n = v.ToString(), pre = n.Substring(0, n.IndexOf('_'));
                string label = Label(v);
                if (pre == "MG") l.Add(new Svc { Key = n, Group = "Mages Guild", Label = label, Faction = id, BType = hall, BFaction = 40 });
                else if (pre == "FG") l.Add(new Svc { Key = n, Group = "Fighters Guild", Label = label, Faction = id, BType = hall, BFaction = 41 });
                else if (pre == "TG") l.Add(new Svc { Key = n, Group = "Thieves Guild", Label = label, Faction = id, BType = hall, BFaction = 42 });
                else if (pre == "DB") l.Add(new Svc { Key = n, Group = "Dark Brotherhood", Label = label, Faction = id, BType = hall, BFaction = 108 });
                else if (pre == "KO")
                    foreach (KnightlyOrder.Orders o in Enum.GetValues(typeof(KnightlyOrder.Orders)))
                        l.Add(new Svc { Key = n + "@" + (int)o, Group = FName((int)o), Label = label + (v == GuildNpcServices.KO_Smith ? " (smith)" : v == GuildNpcServices.KO_Seneschal ? " (seneschal)" : ""),
                                        Faction = id, BType = hall, BFaction = (int)o });
                else if (pre == "T" || TemplePrefix.ContainsKey(pre))
                    foreach (Temple.Divines d in Enum.GetValues(typeof(Temple.Divines)))
                    {
                        if (pre != "T" && TemplePrefix[pre] != d) continue;
                        l.Add(new Svc { Key = n + "@" + (int)d, Group = "Temple of " + d, Label = label, Faction = id,
                                        BType = bt(DFLocation.BuildingTypes.Temple), BFaction = TempleFaction(d) });
                    }
            }
            // merchants: faction 510 "The Merchants" (social group Merchants); the building type decides the window
            foreach (DFLocation.BuildingTypes t in Enum.GetValues(typeof(DFLocation.BuildingTypes)))
                if (RMBLayout.IsShop(t))
                    l.Add(new Svc { Key = "shop@" + (int)t, Group = "Shops", Label = t + (RMBLayout.IsRepairShop(t) ? " (repair)" : " (sell)"),
                                    Faction = 510, BType = bt(t), BFaction = 510 });
            l.Add(new Svc { Key = "bank", Group = "Bank and tavern", Label = "Banker", Faction = 510, BType = bt(DFLocation.BuildingTypes.Bank), BFaction = 510 });
            l.Add(new Svc { Key = "tavern", Group = "Bank and tavern", Label = "Innkeeper (rooms, food, drink)", Faction = 510,
                            BType = bt(DFLocation.BuildingTypes.Tavern), BFaction = 510 });
            // witches covens
            foreach (var kv in GameManager.Instance.PlayerEntity.FactionData.FactionDict)
                if (kv.Value.type == (int)FactionFile.FactionTypes.WitchesCoven)
                    l.Add(new Svc { Key = "coven@" + kv.Key, Group = "Witches covens", Label = kv.Value.name, Faction = kv.Key });
            // services other mods registered (custom guild NPCs, custom merchants)
            var reg = new SortedDictionary<int, bool>();
            foreach (string f in new[] { "guildNpcServices", "customNpcServices" })
            {
                var dict = Field(f) as IDictionary;
                if (dict != null) foreach (var k in dict.Keys) reg[(int)k] = true;
            }
            foreach (int id in reg.Keys)
            {
                FactionFile.FactionData fd;
                if (seen.Contains(id) || !GameManager.Instance.PlayerEntity.FactionData.GetFactionData(id, out fd)) continue;
                string label;
                try { label = Services.GetServiceLabelText(Services.GetService((GuildNpcServices)id)); } catch (Exception) { label = fd.name; }
                if (string.IsNullOrEmpty(label) || label == id.ToString()) label = fd.name;
                int bf = fd.parent > 0 ? fd.parent : id;
                l.Add(new Svc { Key = "mod@" + id, Group = "Mods: " + FName(bf), Label = label + " (" + id + ")", Faction = id, BType = hall, BFaction = bf });
            }
            var merch = Field("customMerchantServices") as IDictionary;
            if (merch != null)
                foreach (var k in merch.Keys)
                {
                    int id = (int)k;
                    l.Add(new Svc { Key = "modshop@" + id, Group = "Mods: merchants", Label = Services.GetCustomMerchantServiceLabel(id) + " (" + FName(id) + ", " + id + ")", Faction = id });
                }
            list = l;
            return l;
        }

        public static Svc Find(string key) { foreach (var s in All()) if (s.Key == key) return s; return null; }

        public static void Send()
        {
            var sb = new StringBuilder("{\"t\":\"services\",\"list\":[");
            bool first = true;
            foreach (var s in All())
            {
                sb.Append(first ? "" : ",").Append('[').Append(Q(s.Key)).Append(',').Append(Q(s.Group)).Append(',').Append(Q(s.Label)).Append(',')
                  .Append(s.BType).Append(',').Append(s.BFaction).Append(',').Append(s.Faction).Append(']');
                first = false;
            }
            DevLink.Instance.Send(sb.Append("]}").ToString());
        }

        static string Q(string s)
        {
            var sb = new StringBuilder("\"");
            foreach (char c in s ?? "") { if (c == '"' || c == '\\') sb.Append('\\').Append(c); else if (c < 32) sb.Append(' '); else sb.Append(c); }
            return sb.Append('"').ToString();
        }
    }


    // ==================================================================== debug power-up: what a service NPC needs from the player
    // Mirrors DFU 1.1.1: PlayerActivate.StaticNPCClick picks the guild group (building faction's ggroup, else the NPC faction's),
    // DaggerfallGuildServicePopupWindow.DoGuildService asks guild.CanAccessService(service) (Guild/MagesGuild/FightersGuild/
    // ThievesGuild/DarkBrotherhood/Temple/KnightlyOrder/NonMemberGuild override it by rank), Guild.CalculateNewRank keeps a rank
    // only while rep >= Guild.rankReqReputation[rank], DaggerfallGuildServiceTraining needs 12 h since the last training and the
    // gold, TalkManager.GetNPCGreetingRecord lets an NPC refuse to talk unless faction rep (+ social group rep) >= a roll of -10..5.
    // Everything changed is remembered (first old value) and put back by Undo (editor: untick the box).
    public static class ServiceBoost
    {
        class Prev { public FactionFile.GuildGroups Group; public IGuild Guild; public int Rank, LastRankChange; }
        static readonly Dictionary<int, int> oldRep = new Dictionary<int, int>();
        static readonly List<KeyValuePair<FactionFile.GuildGroups, IGuild>> joined = new List<KeyValuePair<FactionFile.GuildGroups, IGuild>>();
        static readonly List<Prev> removed = new List<Prev>();
        static readonly Dictionary<IGuild, int> oldRank = new Dictionary<IGuild, int>(), oldRankDay = new Dictionary<IGuild, int>();
        static int goldAdded;
        static uint? oldTraining;
        public const int Gold = 100000;

        static readonly FieldInfo LastRankField = typeof(Guild).GetField("lastRankChange", BindingFlags.NonPublic | BindingFlags.Instance);
        static int LastRank(IGuild g) { return LastRankField != null && g is Guild ? (int)LastRankField.GetValue(g) : 0; }

        static string FName(int id)
        {
            FactionFile.FactionData f;
            return GameManager.Instance.PlayerEntity.FactionData.GetFactionData(id, out f) ? f.name : ("faction " + id);
        }

        static void RaiseRep(int id, int min, List<string> notes)
        {
            var fd = GameManager.Instance.PlayerEntity.FactionData;
            FactionFile.FactionData f;
            if (id <= 0 || !fd.GetFactionData(id, out f)) return;
            int now = fd.GetReputation(id);
            if (now >= min) return;
            if (!oldRep.ContainsKey(id)) oldRep[id] = now;
            fd.SetReputation(id, min);
            notes.Add(FName(id) + " rep " + now + " -> " + min);
        }

        public static string Apply(ServiceNpcs.Svc svc)
        {
            var gm = GameManager.Instance; var pe = gm.PlayerEntity; var notes = new List<string>();
            try
            {
                int npcFaction = svc.Faction;
                RaiseRep(npcFaction, 20, notes);   // never refuses to talk (greeting roll is -10..5)
                if (Services.HasGuildService(npcFaction))
                {
                    var gman = gm.GuildManager;
                    int bfac = gm.PlayerEnterExit.BuildingDiscoveryData.factionID;
                    FactionFile.FactionData bdat, ndat;
                    var group = pe.FactionData.GetFactionData(bfac, out bdat) ? (FactionFile.GuildGroups)bdat.ggroup : FactionFile.GuildGroups.None;
                    if (group == FactionFile.GuildGroups.None && pe.FactionData.GetFactionData(npcFaction, out ndat)) group = (FactionFile.GuildGroups)ndat.ggroup;
                    GuildServices service = Services.GetService((GuildNpcServices)npcFaction);
                    IGuild guild = gman.GetGuild(group, bfac);
                    if (!guild.CanAccessService(service))
                    {
                        if (!guild.IsMember())
                        {
                            IGuild other;
                            if (gman.GetJoinedGuildOfGuildGroup(group, out other))
                            {   // a member of another temple / knightly order: step out of it for now (Undo puts it back as it was)
                                removed.Add(new Prev { Group = group, Guild = other, Rank = other.Rank, LastRankChange = LastRank(other) });
                                gman.RemoveMembership(other);
                                notes.Add("left " + other.GetGuildName() + " for now");
                            }
                            guild = gman.JoinGuild(group, bfac);
                            if (guild == null) return "Boost: joining " + group + " is not possible in this game." + Tail(notes);
                            gman.AddMembership(group, guild);
                            joined.Add(new KeyValuePair<FactionFile.GuildGroups, IGuild>(group, guild));
                            notes.Add("joined " + guild.GetGuildName());
                        }
                        else if (!oldRank.ContainsKey(guild)) { oldRank[guild] = guild.Rank; oldRankDay[guild] = LastRank(guild); }
                        int was = guild.Rank, r = Math.Max(0, was);
                        while (r <= 9) { guild.Rank = r; if (guild.CanAccessService(service)) break; r++; }
                        if (r > 9) { guild.Rank = Math.Max(0, was); notes.Add(service + " is not open to any rank of " + guild.GetGuildName()); }
                        else if (r != was)
                        {   // restart the 28-day rank check, else Guild.UpdateRank recalculates from rep AND skills and demotes
                            if (guild is Guild) ((Guild)guild).ImportLastRankChange(DaggerfallUnity.Instance.WorldTime.Now.ToClassicDaggerfallTime());
                            notes.Add("rank " + r + " (" + guild.GetTitle() + ")");
                        }
                    }
                    if (guild.IsMember())
                        RaiseRep(guild.GetFactionId(), Guild.rankReqReputation[Math.Min(Math.Max(guild.Rank, 0), Guild.rankReqReputation.Length - 1)], notes);
                    if (service == GuildServices.Training && pe.TimeOfLastSkillTraining != 0)
                    {
                        if (!oldTraining.HasValue) oldTraining = pe.TimeOfLastSkillTraining;
                        pe.TimeOfLastSkillTraining = 0;
                        notes.Add("training wait cleared");
                    }
                    if (service == GuildServices.DaedraSummoning && svc.Group != "Witches covens")
                        notes.Add("daedra are only summoned on their own days (not changed)");
                }
                if (pe.GoldPieces < Gold) { goldAdded += Gold - pe.GoldPieces; notes.Add("gold " + pe.GoldPieces + " -> " + Gold); pe.GoldPieces = Gold; }
            }
            catch (Exception e) { return "Boost failed: " + e.Message + Tail(notes); }
            return notes.Count == 0 ? "Boost: nothing needed, you can already use this service." : "Boost: " + string.Join(", ", notes.ToArray()) + ". Untick the box to undo.";
        }

        static string Tail(List<string> n) { return n.Count == 0 ? "" : " (" + string.Join(", ", n.ToArray()) + ")"; }

        public static string Undo()
        {
            var gm = GameManager.Instance; if (gm == null) return "Boost: nothing to undo.";
            var pe = gm.PlayerEntity; var gman = gm.GuildManager; int n = 0;
            try
            {
                for (int i = joined.Count - 1; i >= 0; i--) { gman.RemoveMembership(joined[i].Value); n++; }
                foreach (var kv in oldRank)
                {
                    kv.Key.Rank = kv.Value; n++;
                    int day; if (LastRankField != null && kv.Key is Guild && oldRankDay.TryGetValue(kv.Key, out day)) LastRankField.SetValue(kv.Key, day);
                }
                foreach (var p in removed)
                {
                    gman.AddMembership(p.Group, p.Guild);     // Join() resets the rank: put the old one back
                    p.Guild.Rank = p.Rank;
                    if (LastRankField != null && p.Guild is Guild) LastRankField.SetValue(p.Guild, p.LastRankChange);
                    n++;
                }
                foreach (var kv in oldRep) { pe.FactionData.SetReputation(kv.Key, kv.Value); n++; }
                if (oldTraining.HasValue) { pe.TimeOfLastSkillTraining = oldTraining.Value; n++; }
                if (goldAdded > 0) { pe.GoldPieces = Math.Max(0, pe.GoldPieces - goldAdded); n++; }
            }
            catch (Exception e) { return "Boost undo failed: " + e.Message; }
            finally { joined.Clear(); oldRank.Clear(); oldRankDay.Clear(); removed.Clear(); oldRep.Clear(); oldTraining = null; goldAdded = 0; }
            return n == 0 ? "Boost: nothing to undo." : "Boost undone: memberships, ranks, reputations, training wait and the added gold are back as they were.";
        }
    }

    // ==================================================================== Conversation Mode's own NPCFR keys
    // Conversation Mode reads PortraitFocus, PortraitTags, NpcTags and MouthOverlay from the NPCFR JSONs once
    // (ConversationModeMain.LoadFocusRecords). This repeats that load with the tool's file versions laid over the loose
    // files (same order: loose files, then mod files), so those keys go live too. Reflection only; CM is not changed.
    // Weeberfall DE's WeeberfallCensor script hides CensoredHide / 69169 records while Censored is on; a rebuilt record list
    // would bring them back, so it is asked to hide them again (public static WeeberfallCensor.Censor.ReapplyHidden()).
    static class CensorBridge
    {
        public static string ReapplyHidden()
        {
            try
            {
                foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
                {
                    Type t = null;
                    try { t = asm.GetType("WeeberfallCensor.Censor", false); } catch { }
                    if (t == null) continue;
                    var on = t.GetProperty("On", BindingFlags.Static | BindingFlags.Public);
                    var onf = t.GetField("On", BindingFlags.Static | BindingFlags.Public);
                    object v = on != null ? on.GetValue(null, null) : onf != null ? onf.GetValue(null) : null;
                    var m = t.GetMethod("ReapplyHidden", BindingFlags.Static | BindingFlags.Public);
                    if (m == null) return "";
                    m.Invoke(null, null);
                    return (v is bool && (bool)v) ? " Censored is on: hidden records hidden again." : "";
                }
            }
            catch (Exception e) { return " (WeeberfallCensor.ReapplyHidden failed: " + e.Message + ")"; }
            return "";
        }
    }

    static class CmBridge
    {
        const BindingFlags I = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public;
        const BindingFlags S = BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public;

        static Type Find(string name)
        {
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type t = null;
                try { t = asm.GetType(name, false); } catch { }
                if (t != null) return t;
            }
            return null;
        }

        public static string Reload()
        {
            try
            {
                var cm = Find("ConversationMode.ConversationModeMain");
                var mo = Find("ConversationMode.MouthOverlay");
                if (cm == null) return "";
                var inst = UnityEngine.Object.FindObjectOfType(cm);
                var fFocus = cm.GetField("focusRecords", I); var fTagOnly = cm.GetField("tagOnlyRecords", I);
                var fNpcTags = cm.GetField("npcTagRecords", S | I); var parse = cm.GetMethod("ParseFocusJson", I);
                var moClear = mo == null ? null : mo.GetMethod("Clear", S); var moParse = mo == null ? null : mo.GetMethod("Parse", S);
                if (inst == null || fFocus == null || parse == null) return " Conversation Mode found, but not its portrait data (version changed?): not updated.";
                fFocus.SetValue(inst, Activator.CreateInstance(fFocus.FieldType));
                var l1 = fTagOnly == null ? null : fTagOnly.GetValue(inst) as IList; if (l1 != null) l1.Clear();
                // CM 0.78.0+: censored spots/tags (PortraitFocusCen / PortraitTagsCen) have their own lists; reset them too
                var fFocusCen = cm.GetField("focusRecordsCen", S | I);
                if (fFocusCen != null) fFocusCen.SetValue(fFocusCen.IsStatic ? null : inst, Activator.CreateInstance(fFocusCen.FieldType));
                var fTagCen = cm.GetField("tagOnlyRecordsCen", S | I);
                var l1c = fTagCen == null ? null : fTagCen.GetValue(fTagCen.IsStatic ? null : inst) as IList; if (l1c != null) l1c.Clear();
                var l2 = fNpcTags == null ? null : fNpcTags.GetValue(fNpcTags.IsStatic ? null : inst) as IList; if (l2 != null) l2.Clear();
                if (moClear != null) moClear.Invoke(null, null);
                int files = 0;
                foreach (var n in Npcfr.LastNames)
                {
                    if (!n.EndsWith(".json", StringComparison.OrdinalIgnoreCase)) continue;
                    string text; if (!Npcfr.LastTexts.TryGetValue(n, out text)) continue;
                    Feed(inst, parse, moParse, text); files++;
                }
                if (ModManager.Instance != null)
                    foreach (Mod m in ModManager.Instance.GetAllMods())
                    {
                        if (m == null || !m.Enabled || m.ModInfo == null || m.ModInfo.Files == null) continue;
                        foreach (string path in m.ModInfo.Files)
                        {
                            string p = path.Replace('\\', '/');
                            if (!p.EndsWith(".json", StringComparison.OrdinalIgnoreCase) || p.IndexOf("/FlatReplacements/", StringComparison.OrdinalIgnoreCase) < 0) continue;
                            TextAsset ta = m.GetAsset<TextAsset>(Path.GetFileName(p));
                            if (ta == null) continue;
                            Feed(inst, parse, moParse, NpcSidecar.Merge(Path.GetFileName(p), ta.text)); files++;
                        }
                    }
                // CM's lip sync remembers the last portrait texture it looked up (MouthOverlay.lastTex -> lastEntry), so a
                // portrait already shown before the edit kept its old answer ("no MouthOverlay"): forget it.
                if (mo != null)
                    foreach (var fname in new[] { "lastTex", "lastEntry", "lastWhy" })
                    {
                        var f = mo.GetField(fname, S);
                        if (f != null && !f.FieldType.IsValueType) f.SetValue(null, null);
                    }
                var fl = fFocus.GetValue(inst) as IList;
                var cnt = mo == null ? null : mo.GetProperty("Count", S);
                return " Conversation Mode: portrait spots, tags and lip-sync mouths re-read (" + (fl != null ? fl.Count : 0) + " spot record(s), "
                    + (cnt != null ? cnt.GetValue(null, null) : "?") + " mouth portrait(s)).";
            }
            catch (Exception e)
            {
                var ie = e is TargetInvocationException && e.InnerException != null ? e.InnerException : e;
                Debug.LogWarning("[DevLink] Conversation Mode reload: " + ie);
                return " Conversation Mode portrait data NOT updated: " + ie.Message;
            }
        }

        static void Feed(object inst, MethodInfo parse, MethodInfo moParse, string text)
        {
            try { parse.Invoke(inst, new object[] { text }); } catch (Exception e) { Debug.LogWarning("[DevLink] CM focus parse: " + e.Message); }
            if (moParse != null) try { moParse.Invoke(null, new object[] { text }); } catch (Exception e) { Debug.LogWarning("[DevLink] CM mouth parse: " + e.Message); }
        }
    }

    // ==================================================================== tiny JSON writer
    // Interior Shuffle 1.1.0+ (research/interior-shuffle-rules-contract.md): static API on InteriorShuffle.InteriorShuffle, by reflection
    static class ShuffleBridge
    {
        static Type type;

        static Type T()
        {
            if (type != null) return type;
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type t = null;
                try { t = asm.GetType("InteriorShuffle.InteriorShuffle", false); } catch { }
                if (t != null && t.GetMethod("Describe", BindingFlags.Static | BindingFlags.Public) != null) { type = t; break; }
            }
            return type;
        }

        public static bool Found() { return T() != null; }

        public static string ModVersion()
        {
            try
            {
                var m = ModManager.Instance != null ? ModManager.Instance.GetMod("Interior Shuffle") : null;
                return m != null ? m.ModInfo.ModVersion ?? "" : "";
            }
            catch { return ""; }
        }

        static object Call(string name, params object[] args)
        {
            var t = T();
            if (t == null) throw new Exception("Interior Shuffle 1.1.0 or newer is not running");
            var m = t.GetMethod(name, BindingFlags.Static | BindingFlags.Public);
            if (m == null) throw new Exception("Interior Shuffle has no " + name + "() (needs 1.1.0 or newer)");
            try { return m.Invoke(null, args); }
            catch (TargetInvocationException e) { throw e.InnerException ?? e; }
        }

        /// <summary>Put every NPC of this building back on its own (vanilla) spot: Interior Shuffle's HomeFoot.
        /// Returns how many moved back, -1 when Interior Shuffle hasn't run here. Nothing is saved; the next shuffle
        /// or entry rolls again.</summary>
        static int EveryoneHome(GameManager gm)
        {
            var t = T(); if (t == null) throw new Exception("Interior Shuffle is not running");
            var api = t.GetMethod("EveryoneHome", BindingFlags.Static | BindingFlags.Public);
            if (api != null) { object r = api.Invoke(null, null); return r is int ? (int)r : 0; }
            var st = t.Assembly.GetType("InteriorShuffle.InteriorShuffleSpot", false);
            var interior = gm.PlayerEnterExit.Interior;
            Transform people = interior != null ? interior.transform.Find(DaggerfallInterior.peopleFlats) : null;
            if (st == null || people == null) return -1;
            FieldInfo home = st.GetField("HomeFoot"), day = st.GetField("DayFoot"), moved = st.GetField("Moved"),
                      onQ = st.GetField("OnQuestSpot"), why = st.GetField("Why");
            int seen = 0, back = 0;
            foreach (Transform p in people)
            {
                var c = p.GetComponent(st);
                if (c == null) continue;
                seen++;
                Vector3 h = (Vector3)home.GetValue(c), dd = (Vector3)day.GetValue(c);
                if ((h - dd).sqrMagnitude > 0.0001f) { p.position += h - dd; back++; }   // same centre offset at both feet
                day.SetValue(c, h); moved.SetValue(c, false);
                if (onQ != null) onQ.SetValue(c, false);
                if (why != null) why.SetValue(c, "home (editor: Everyone home)");
            }
            return seen == 0 ? -1 : back;
        }

        public static void Handle(DevLink link, Dictionary<string, fsData> d)
        {
            string what = DevLink.Str(d, "do") ?? "";
            var j = new J().S("t", "shuffle").S("do", what);
            try
            {
                var gm = GameManager.Instance;
                bool inside = gm != null && gm.IsPlayerInsideBuilding;
                if (inside)
                {   // the building every reply is about: the editor names its rule file after it (1.8.6)
                    var pdb = gm.PlayerEnterExit.BuildingDiscoveryData;
                    string town = "";
                    try { town = gm.PlayerGPS.CurrentLocation.Name ?? ""; } catch { }
                    j.I("placeMap", gm.PlayerGPS.CurrentMapID).I("placeKey", pdb.buildingKey)
                     .S("placeName", string.IsNullOrEmpty(pdb.displayName) ? pdb.buildingType.ToString() : pdb.displayName).S("placeTown", town);
                    // the interior layout (RMB block + record): every building with it has the same rooms (1.8.7)
                    try
                    {
                        var inr = gm.PlayerEnterExit.Interior;
                        // Interior Shuffle 1.2.8+ owns the string (the same one its Layout rules match); older versions have no
                        // Layout rules, so nothing is sent and the editor keeps MapID + BuildingKey
                        var lk = T() != null ? T().GetMethod("LayoutKey", BindingFlags.Static | BindingFlags.Public) : null;
                        string lay = lk != null ? lk.Invoke(null, null) as string : null;
                        if (!string.IsNullOrEmpty(lay)) j.S("placeLayout", lay);
                        if (inr != null) j.I("placeFaction", inr.BuildingData.FactionId);
                    }
                    catch { }
                }
                switch (what)
                {
                    case "describe":
                        {
                            string how;
                            var go = link.FindTarget(out how);
                            if (!go || !go.GetComponent<StaticNPC>()) { link.Send(j.B("none", true).S("msg", "No NPC in sight.").End()); return; }
                            var sn = go.GetComponent<StaticNPC>();
                            link.Send(j.S("name", sn.DisplayName ?? "").S("how", how).S("info", (string)Call("Describe", go) ?? "{}").End());
                            return;
                        }
                    case "reload":
                        Call("ReloadRules");
                        link.Send(j.S("msg", "Interior Shuffle read its rule and pose files again"
                            + (inside ? " (nobody moved; press Shuffle again or Another day to see the change)." : " (go inside a building to see it).")).End());
                        return;
                    case "home":
                        {
                            if (!inside) { link.Send(j.S("msg", "Go inside a building first.").End()); return; }
                            int n = EveryoneHome(gm);
                            link.Send(j.S("msg", n < 0 ? "Interior Shuffle has not run in this building yet: everyone is on their own spot."
                                : "Everyone is back on their own (vanilla) spot" + (n > 0 ? " (" + n + " moved back)" : " (nobody had moved)")
                                + ". Until you press Shuffle again or Another day, or enter the building again.").End());
                            return;
                        }
                    case "reshuffle":
                        {
                            int salt = 0;
                            fsData v;
                            if (d.TryGetValue("salt", out v) && v.IsInt64) salt = (int)v.AsInt64;
                            if (!inside) { link.Send(j.S("msg", "Go inside a building first.").End()); return; }
                            Call("Reshuffle", salt);
                            link.Send(j.S("msg", salt == 0 ? "Shuffled this building again (today's roll)." : "Showing another day's roll (" + salt + ") until you leave.").End());
                            return;
                        }
                    case "quests":
                        {
                            if (!inside) { link.Send(j.S("info", "[]").S("msg", "Go inside a building first.").End()); return; }
                            string q = (string)Call("QuestSpots") ?? "[]";
                            if (markersOn) ShowMarkers(q, selected);
                            var qbd = gm.PlayerEnterExit.BuildingDiscoveryData;
                            link.Send(j.S("info", q).I("mapId", gm.PlayerGPS.CurrentMapID).I("buildingKey", qbd.buildingKey).End());
                            return;
                        }
                    case "aimpoint":
                        {
                            if (!inside) { link.Send(j.S("msg", "Go inside a building first.").End()); return; }
                            var interior = gm.PlayerEnterExit.Interior;
                            string npcName;
                            Vector3? p = FloorPoint(out npcName);
                            if (p == null || interior == null) { link.Send(j.S("msg", "No floor where you look.").End()); return; }
                            Vector3 l = interior.transform.InverseTransformPoint(p.Value);
                            var bd = gm.PlayerEnterExit.BuildingDiscoveryData;
                            link.Send(j.S("local", Vec(l)).I("mapId", gm.PlayerGPS.CurrentMapID).I("buildingKey", bd.buildingKey)
                                .S("name", npcName ?? "").End());
                            DaggerfallUI.AddHUDText("Dev Tool: spot " + Vec(l));
                            return;
                        }
                    case "qmarks":
                        {
                            fsData v;
                            markersOn = d.TryGetValue("on", out v) && v.IsBool && v.AsBool;
                            if (d.TryGetValue("sel", out v) && v.IsInt64) selected = (int)v.AsInt64;
                            if (markersOn && inside) ShowMarkers((string)Call("QuestSpots") ?? "[]", selected);
                            else ClearMarkers();
                            link.Send(j.B("on", markersOn).End());
                            return;
                        }
                    default:
                        link.Send(j.S("msg", "Unknown Interior Shuffle command: " + what).End());
                        return;
                }
            }
            catch (Exception e) { link.Send(j.B("none", true).S("msg", "Interior Shuffle: " + e.Message).End()); }
        }

        static string Vec(Vector3 v)
        {
            var c = System.Globalization.CultureInfo.InvariantCulture;
            return "[" + v.x.ToString("0.###", c) + "," + v.y.ToString("0.###", c) + "," + v.z.ToString("0.###", c) + "]";
        }

        // The floor point you look at: first solid hit (NPC billboards and triggers are looked through), then straight down.
        static Vector3? FloorPoint(out string npcName)
        {
            npcName = null;
            var cam = GameManager.Instance.MainCamera;
            if (!cam) return null;
            var ray = new Ray(cam.transform.position, cam.transform.forward);
            var hits = Physics.RaycastAll(ray, 60f, ~0, QueryTriggerInteraction.Ignore);
            Array.Sort(hits, (a, b) => a.distance.CompareTo(b.distance));
            foreach (var h in hits)
            {
                var tr = h.transform;
                if (tr.GetComponentInParent<PlayerMotor>()) continue;
                var sn = tr.GetComponent<StaticNPC>();
                if (sn || tr.GetComponent<MobilePersonNPC>()) { if (npcName == null) npcName = sn ? sn.DisplayName : tr.name; continue; }
                Vector3 p = h.point;
                if (Vector3.Dot(h.normal, Vector3.up) > 0.7f) return p;                       // floor (or a table top)
                Vector3 back = p - ray.direction * 0.4f + Vector3.up * 0.2f;                  // a wall: drop down in front of it
                RaycastHit down;
                if (Physics.Raycast(back, Vector3.down, out down, 20f, ~0, QueryTriggerInteraction.Ignore)) return down.point;
                return null;
            }
            return null;
        }

        // Quest spawn spots shown in the room: thin coloured posts (no collider), parented to the interior so they go with it.
        static bool markersOn;
        static int selected = -1;
        static readonly List<GameObject> markers = new List<GameObject>();

        static void ClearMarkers()
        {
            foreach (var m in markers) if (m) UnityEngine.Object.Destroy(m);
            markers.Clear();
        }

        static void ShowMarkers(string json, int sel)
        {
            ClearMarkers();
            var interior = GameManager.Instance.PlayerEnterExit.Interior;
            fsData data;
            if (interior == null || fsJsonParser.Parse(json, out data).Failed || !data.IsList) return;
            int i = 0;
            foreach (var item in data.AsList)
            {
                int index = i++;
                if (!item.IsDictionary || !item.AsDictionary.ContainsKey("local") || !item.AsDictionary["local"].IsList) continue;
                var l = item.AsDictionary["local"].AsList;
                if (l.Count != 3) continue;
                Func<fsData, float> num = x => x.IsDouble ? (float)x.AsDouble : x.IsInt64 ? x.AsInt64 : 0f;
                Vector3 foot = interior.transform.TransformPoint(new Vector3(num(l[0]), num(l[1]), num(l[2])));
                string state = item.AsDictionary.ContainsKey("state") && item.AsDictionary["state"].IsString ? item.AsDictionary["state"].AsString : "";
                Color c = state == "blocked" ? Color.red : state == "used" ? Color.yellow : state == "occupied" ? Color.cyan : Color.green;
                bool isSel = index == sel;
                float h = isSel ? 2.4f : 1.4f;
                var go = GameObject.CreatePrimitive(PrimitiveType.Cylinder);
                var col = go.GetComponent<Collider>();
                if (col) UnityEngine.Object.Destroy(col);
                go.name = "DevTool quest spot " + index;
                go.transform.SetParent(interior.transform, true);
                go.transform.position = foot + Vector3.up * (h / 2f);
                go.transform.localScale = new Vector3(isSel ? 0.25f : 0.15f, h / 2f, isSel ? 0.25f : 0.15f);
                var r = go.GetComponent<Renderer>();
                if (r)
                {
                    var sh = Shader.Find("Unlit/Color");
                    if (sh != null) r.material = new Material(sh);
                    r.material.color = isSel ? Color.white : c;
                }
                markers.Add(go);
            }
        }
    }

    class J
    {
        readonly StringBuilder sb = new StringBuilder("{");
        bool first = true;
        J Key(string k) { if (!first) sb.Append(','); first = false; Esc(k); sb.Append(':'); return this; }
        public J S(string k, string v) { Key(k); Esc(v ?? ""); return this; }
        public J I(string k, int v) { Key(k); sb.Append(v); return this; }
        public J B(string k, bool v) { Key(k); sb.Append(v ? "true" : "false"); return this; }
        public string End() { return sb.ToString() + "}"; }
        void Esc(string s)
        {
            sb.Append('"');
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 0x20) sb.Append("\\u").Append(((int)c).ToString("x4")); else sb.Append(c);
                        break;
                }
            }
            sb.Append('"');
        }
    }

    // NPC SIDECAR FILES (censor step 2, user go 2026-12-23 03:04; format doc research/npc-sidecar-format.md).
    // Everything that is not NPC Flat Replacer's own data (portrait spots, tags, mouth places, NPC tags, censor keys,
    // look, Lower borrow) lives in StreamingAssets/ConversationMode/<same file name as the NPCFR json>, so the NPCFR
    // JSONs stay plain NPCFR. A reader calls Merge(npcfrFileName, npcfrText) and parses the result as before: each
    // record gets the sidecar keys merged in. Order per key: the sidecar record (matched by replacer identity:
    // ReplaceTextureArchive + ReplaceTextureRecord + FlatPortrait, + FlatTextureName for custom-name records), then the
    // old key in the NPCFR record itself, then the sidecar's file "Default" block. A sidecar value of null removes the key.
    // No sidecar file = the text comes back unchanged (exactly today's behaviour).
    internal static class NpcSidecar
    {
        const string SidecarLogTag = "[DevLink] ";
        // Ported from Builder 2's NpcSidecar.template.cs (format doc research/npc-sidecar-format.md) for link 1.8.8, plus a
        // cache of the merged text (the tool rebuilds NPCFR's table on every edit).
        static readonly Dictionary<string, KeyValuePair<string, string>> mergedCache = new Dictionary<string, KeyValuePair<string, string>>(StringComparer.OrdinalIgnoreCase);
        public const string Folder = "ConversationMode";
        public static readonly string[] Keys = {
            "PortraitFocus", "PortraitFocusCen", "PortraitTags", "PortraitTagsCen", "MouthOverlay", "MouthOverlayCen",
            "NpcTags", "CensoredHide", "Look", "LookCen", "CenLowerFrom" };

        sealed class Side
        {
            public long Stamp;
            public Dictionary<string, fsData> Default;
            public readonly Dictionary<string, Dictionary<string, fsData>> ByIdentity = new Dictionary<string, Dictionary<string, fsData>>(StringComparer.Ordinal);
        }
        static readonly Dictionary<string, Side> sides = new Dictionary<string, Side>(StringComparer.OrdinalIgnoreCase);
        public static int Files, Records, Merged;

        public static string PathOf(string npcfrFileName)
        {
            return System.IO.Path.Combine(System.IO.Path.Combine(Application.streamingAssetsPath, Folder), System.IO.Path.GetFileName(npcfrFileName));
        }

        static int Int(Dictionary<string, fsData> d, string key, int fallback)
        {
            fsData v;
            if (d == null || !d.TryGetValue(key, out v) || v == null) return fallback;
            if (v.IsInt64) return (int)v.AsInt64;
            if (v.IsDouble) return (int)v.AsDouble;
            if (v.IsString) { int i; if (int.TryParse(v.AsString, out i)) return i; }
            return fallback;
        }

        /// <summary>Replacer identity of a record (NPCFR record or sidecar record).</summary>
        public static string Identity(Dictionary<string, fsData> d)
        {
            string id = Int(d, "ReplaceTextureArchive", -1) + "|" + Int(d, "ReplaceTextureRecord", -1) + "|" + Int(d, "FlatPortrait", -1);
            fsData n;
            if (d != null && d.TryGetValue("FlatTextureName", out n) && n != null && n.IsString)
            {
                string s = n.AsString.Trim();
                if (s.Length > 0 && s != "-1") id += "|" + s;
            }
            return id;
        }

        static Side Load(string npcfrFileName)
        {
            string path = PathOf(npcfrFileName);
            long stamp;
            try { if (!System.IO.File.Exists(path)) { sides.Remove(npcfrFileName); return null; } stamp = System.IO.File.GetLastWriteTimeUtc(path).Ticks; }
            catch { return null; }
            Side s;
            if (sides.TryGetValue(npcfrFileName, out s) && s.Stamp == stamp) return s;
            s = new Side { Stamp = stamp };
            try
            {
                string text = System.IO.File.ReadAllText(path);
                if (text.Length > 0 && text[0] == '\uFEFF') text = text.Substring(1);
                fsData data;
                if (fsJsonParser.Parse(text, out data).Failed || data == null || !data.IsDictionary)
                {
                    Debug.LogWarning(SidecarLogTag + "Sidecar " + System.IO.Path.GetFileName(path) + " is not a JSON object; ignored.");
                    s.Default = null;
                }
                else
                {
                    var root = data.AsDictionary;
                    fsData def, recs;
                    if (root.TryGetValue("Default", out def) && def != null && def.IsDictionary) s.Default = def.AsDictionary;
                    if (root.TryGetValue("Records", out recs) && recs != null && recs.IsList)
                        foreach (fsData r in recs.AsList)
                            if (r != null && r.IsDictionary) s.ByIdentity[Identity(r.AsDictionary)] = r.AsDictionary;
                    Files++;
                    Records += s.ByIdentity.Count;
                }
            }
            catch (Exception e) { Debug.LogWarning(SidecarLogTag + "Sidecar " + System.IO.Path.GetFileName(path) + " not read: " + e.Message); }
            sides[npcfrFileName] = s;
            return s;
        }

        /// <summary>The NPCFR JSON text with this file's sidecar merged into every record; the same text when there is
        /// no sidecar or the text is not an NPCFR list.</summary>
        static string MergeNow(string npcfrFileName, string text)
        {
            if (string.IsNullOrEmpty(text) || string.IsNullOrEmpty(npcfrFileName)) return text;
            Side s = Load(npcfrFileName);
            if (s == null || (s.Default == null && s.ByIdentity.Count == 0)) return text;
            try
            {
                string t = text[0] == '\uFEFF' ? text.Substring(1) : text;
                fsData data;
                if (fsJsonParser.Parse(t, out data).Failed || data == null || !data.IsList) return text;
                foreach (fsData item in data.AsList)
                {
                    if (item == null || !item.IsDictionary) continue;
                    var d = item.AsDictionary;
                    Dictionary<string, fsData> rec;
                    s.ByIdentity.TryGetValue(Identity(d), out rec);
                    foreach (string key in Keys)
                    {
                        fsData v;
                        if (rec != null && rec.TryGetValue(key, out v))
                        {
                            if (v == null || v.IsNull) d.Remove(key); else d[key] = v;
                            Merged++;
                        }
                        else if (d.ContainsKey(key)) { }   // the old key in the NPCFR record
                        else if (s.Default != null && s.Default.TryGetValue(key, out v) && v != null && !v.IsNull) d[key] = v;
                    }
                }
                return fsJsonPrinter.CompressedJson(data);
            }
            catch (Exception e) { Debug.LogWarning(SidecarLogTag + "Sidecar merge for " + npcfrFileName + " failed: " + e.Message); return text; }
        }

        public static string Merge(string npcfrFileName, string text)
        {
            if (string.IsNullOrEmpty(text) || string.IsNullOrEmpty(npcfrFileName)) return text;
            Side s = Load(npcfrFileName);
            if (s == null) { mergedCache.Remove(npcfrFileName); return text; }
            string key = s.Stamp + "\n" + text;
            KeyValuePair<string, string> hit;
            if (mergedCache.TryGetValue(npcfrFileName, out hit) && hit.Key == key) return hit.Value;
            string merged = MergeNow(npcfrFileName, text);
            mergedCache[npcfrFileName] = new KeyValuePair<string, string>(key, merged);
            return merged;
        }

        /// <summary>Self-test on made-up text (no files needed).</summary>
        public static string TestRun()
        {
            var fails = new List<string>();
            fsData a, b;
            fsJsonParser.Parse("{\"ReplaceTextureArchive\":182,\"ReplaceTextureRecord\":3,\"FlatPortrait\":6918203,\"FlatTextureName\":\"-1\"}", out a);
            fsJsonParser.Parse("{\"ReplaceTextureArchive\":182,\"ReplaceTextureRecord\":3,\"FlatPortrait\":6918203}", out b);
            if (Identity(a.AsDictionary) != Identity(b.AsDictionary)) fails.Add("identity: FlatTextureName -1 must not count");
            if (Identity(a.AsDictionary) != "182|3|6918203") fails.Add("identity " + Identity(a.AsDictionary));
            if (Merge("no-such-file-" + Guid.NewGuid().ToString("N") + ".json", "[{\"FlatPortrait\":1}]") != "[{\"FlatPortrait\":1}]") fails.Add("no sidecar must keep the text");
            return fails.Count == 0 ? "ok" : "FAIL " + string.Join("; ", fails.ToArray());
        }
    }
}
