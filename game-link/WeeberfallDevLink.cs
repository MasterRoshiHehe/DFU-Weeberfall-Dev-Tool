// Weeberfall Dev Tool Link: companion mod for the DFU Weeberfall Dev Tool (DfmodPacker.exe).
// Opens a localhost-only connection the tool's Weeberfall Editor connects to:
//   1. pick: press the pick key (default Keypad0, settable from the tool) while looking at / talking to an NPC -> the tool jumps to its NPCFR record.
//   2. records: the tool sends NPC Flat Replacer JSON files -> NPCFR's record list is rebuilt and the NPCs in the
//      current building / dungeon are replaced again, without restarting.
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
using DaggerfallWorkshop.Game.Questing;
using DaggerfallWorkshop.Game.UserInterfaceWindows;
using DaggerfallWorkshop.Game.UserInterface;
using DaggerfallWorkshop.Game.Utility.ModSupport;
using DaggerfallWorkshop.Utility;
using DaggerfallWorkshop.Utility.AssetInjection;
using DaggerfallConnect.Arena2;
using FullSerializer;

namespace WeeberfallDevLink
{
    public class DevLink : MonoBehaviour
    {
        public const string Version = "1.2.0";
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
                        .B("npcfr", Npcfr.Find()).S("npcfrWhy", Npcfr.Why ?? "").B("harmony", HarmonyHook.Available()).End());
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
                case "forget":
                    Npcfr.Overlay.Clear(); TexOverride.Clear();
                    if (Npcfr.Find())
                    {
                        string rep = Npcfr.Rebuild();
                        if (rep != null) StartCoroutine(Refresh("Forgot the live changes. " + rep));
                    }
                    else SendLog("Forgot the live changes.");
                    break;
            }
        }

        static string Str(Dictionary<string, fsData> d, string k)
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

        void SendLog(string msg) { Send(new J().S("t", "log").S("msg", msg).End()); }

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

        GameObject FindTarget(out string how)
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
            j.S("loc", loc);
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
            report += DpBridge.FeedRecords(Npcfr.Overlay.Values);
            if (!Npcfr.LastChangedNpcfr)
            {
                Send(new J().S("t", "applied").S("msg", report + " Only portrait data changed, so the NPCs were not replaced again "
                    + "(reopen the conversation to see it).").I("npcs", -1).End());
                return;
            }
            StartCoroutine(Refresh(report));
        }

        IEnumerator Refresh(string what)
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
        public static string Rebuild()
        {
            var dir = Path.Combine(Application.streamingAssetsPath, "FlatReplacements");
            var names = new List<string>();
            var texts = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            if (Directory.Exists(dir))
                foreach (var f in Directory.GetFiles(dir))
                {
                    var n = Path.GetFileName(f);
                    try { texts[n] = File.ReadAllText(f); names.Add(n); } catch { }
                }
            int replaced = 0, added = 0;
            foreach (var kv in Overlay)
            {
                if (texts.ContainsKey(kv.Key)) replaced++; else { added++; names.Add(kv.Key); }
                texts[kv.Key] = kv.Value;
            }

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
            {
                var go = sn.gameObject;
                var old = go.GetComponent<Billboard>();
                if (!old || old.GetType().Name != "ReplacementBillboard") continue;
                var d = sn.Data;
                if (d.billboardArchiveIndex <= 0) continue;
                UnityEngine.Object.DestroyImmediate(old);
                go.transform.localScale = Vector3.one;
                var db = go.AddComponent<DaggerfallBillboard>();
                db.SetMaterial(d.billboardArchiveIndex, d.billboardRecordIndex);
                db.SetRMBPeopleData(d.factionID, d.flags);
                var col = go.GetComponent<BoxCollider>();
                if (col) col.size = new Vector3(db.Summary.Size.x, db.Summary.Size.y, col.size.z);
                GameObjectHelper.AlignBillboardToGround(go, db.Summary.Size, 8f);
                n++;
            }
            return n;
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
                var c = fc.GetValue(null) as IList; var p = fp.GetValue(null) as IList;
                if (baseClick == null || c == null || p == null || c != lastC || p != lastP)
                {
                    // the files' squares, read once (DP's own load parses every NPCFR JSON: slow)
                    load.Invoke(null, null);
                    c = fc.GetValue(null) as IList; p = fp.GetValue(null) as IList;
                    baseClick = new List<object>(); foreach (var o in c) baseClick.Add(o);
                    basePortrait = new List<object>(); foreach (var o in p) basePortrait.Add(o);
                }
                c.Clear(); foreach (var o in baseClick) c.Add(o);
                p.Clear(); foreach (var o in basePortrait) p.Add(o);
                lastC = c; lastP = p;
                int c0 = c.Count, p0 = p.Count;
                foreach (var text in texts) parse.Invoke(null, new object[] { text });
                MoveToFront(c, c0); MoveToFront(p, p0);   // the tool's versions win over the files on disk
                return " Dynamic Portraits' Lower click squares updated.";
            }
            catch (Exception e) { Debug.LogWarning("[DevLink] Dynamic Portraits click squares: " + e.Message); return ""; }
        }

        static List<object> baseClick, basePortrait;
        static IList lastC, lastP;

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

    // ==================================================================== tiny JSON writer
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
}
