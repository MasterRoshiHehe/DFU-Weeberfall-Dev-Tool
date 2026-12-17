// Weeberfall Report 1.6: "Mark" = one key press (F7, or console weeb_mark) saves what the player saw plus a log marker,
// so a debugging session can work from the log + pictures instead of a written bug report.
// Problems often last a frame or two, too fast to press anything, so the mod also keeps a rolling buffer of the last
// RingSize frames (small tiles, GPU only) and marks AUTOMATICALLY on hitches, on talk-window open/close and on any
// log line containing "[mark]". Each mark writes:
//   weeb_<date>_<time>.jpg         the screen (half resolution)
//   weeb_<date>_<time>_frames.jpg  contact sheet: the frames before and just after the mark, oldest top-left, row by row
// and logs  "Screenshot: saved <file> (WxH ...) | local <time> | <state>"  (fixed prefix: the collector greps it).
// Folder: <persistent data>/WeeberfallMarks/. At game start, files listed in WeeberfallMarks/resolved.txt are deleted.
// Encoding runs on a worker thread (own JPEG writer); the GPU work is a copy per frame plus async readbacks.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading;
using UnityEngine;
using UnityEngine.Rendering;
using DaggerfallWorkshop.Game;

namespace WeeberfallReport
{
    public class MarkRecorder : MonoBehaviour
    {
        public static bool On = true;
        public static bool AutoOn = true;
        public static KeyCode HotKey = KeyCode.F7;
        const string Prefix = "weeb_";
        const int RingSize = 36, Cols = 6, TileW = 320, TileH = 180;
        const int MaxAutoMarks = 60;
        const float AutoCooldown = 4f;
        const int MaxInFlight = 2;

        public static string Dir;
        static MarkRecorder inst;
        static int inFlight;
        static int autoCount;
        static readonly Dictionary<string, float> lastAuto = new Dictionary<string, float>();
        static readonly List<Pending> pending = new List<Pending>();
        static readonly object logLock = new object();
        static readonly Queue<string> logTriggers = new Queue<string>();
        // log text -> frames to wait before writing (the sheet then shows the event and what follows)
        static readonly KeyValuePair<string, int>[] Watch = {
            new KeyValuePair<string, int>("Eyes up here: view pans", 30),       // CM busted: Lower -> Upper pan
            new KeyValuePair<string, int>("Portrait switched to", 20),           // DP Upper/Lower switch
            new KeyValuePair<string, int>("Escape on the quest offer", 20),
            new KeyValuePair<string, int>("Consequences: Hit", 20),
        };
        static readonly Queue<KeyValuePair<string, int>> watchTriggers = new Queue<KeyValuePair<string, int>>();
        public static int SelfFrame = -10;
        static readonly HashSet<string> reserved = new HashSet<string>();

        RenderTexture full;
        readonly RenderTexture[] ring = new RenderTexture[RingSize];
        readonly int[] ringFrame = new int[RingSize];
        readonly float[] ringMs = new float[RingSize];
        int head, filled;

        class Pending
        {
            public string reason; public bool auto; public int framesLeft; public DateTime when; public string state;
            public int markFrame;
        }

        public static string Now() { return DateTime.Now.ToString("HH:mm:ss.fff"); }

        void Start()
        {
            inst = this;
            DontDestroyOnLoad(gameObject);
            Dir = Path.Combine(Application.persistentDataPath, "WeeberfallMarks");
            Cleanup();
            Application.logMessageReceivedThreaded += OnLog;
            StartCoroutine(EndOfFrame());
            Debug.Log("[" + Now() + "] [WeebMark] ready: " + HotKey + " = mark, automatic marks " + (AutoOn ? "on" : "off") + ", folder " + Dir);
        }

        void OnDestroy() { Application.logMessageReceivedThreaded -= OnLog; }

        static void OnLog(string msg, string stack, LogType type)
        {
            if (msg == null || msg.StartsWith("Screenshot:") || msg.Contains("[WeebMark]")) return;
            if (msg.IndexOf("[mark]", StringComparison.OrdinalIgnoreCase) >= 0)
                lock (logLock) logTriggers.Enqueue(msg.Length > 100 ? msg.Substring(0, 100) : msg);
            // v1.7.1: known glitch-prone moments of the user's mods, marked with frames AFTER the event
            foreach (var w in Watch)
                if (msg.IndexOf(w.Key, StringComparison.Ordinal) >= 0)
                    lock (logLock) watchTriggers.Enqueue(new KeyValuePair<string, int>(w.Key, w.Value));
        }

        static void Cleanup()
        {
            try
            {
                string list = Path.Combine(Dir, "resolved.txt");
                if (!File.Exists(list)) return;
                int deleted = 0, refused = 0, missing = 0;
                foreach (string raw in File.ReadAllLines(list))
                {
                    string n = raw.Trim();
                    if (n.Length == 0) continue;
                    if (!n.StartsWith(Prefix) || !n.EndsWith(".jpg", StringComparison.OrdinalIgnoreCase) || n.Contains("/") || n.Contains("\\") || n.Contains("..")) { refused++; continue; }
                    string p = Path.Combine(Dir, n);
                    if (File.Exists(p)) { File.Delete(p); deleted++; } else missing++;
                }
                File.Delete(list);
                Debug.Log(string.Format("[{0}] [WeebMark] resolved.txt: {1} picture(s) deleted, {2} already gone, {3} refused (bad name).", Now(), deleted, missing, refused));
            }
            catch (Exception ex) { Debug.Log("[" + Now() + "] [WeebMark] resolved.txt cleanup failed: " + ex.Message); }
        }

        // Manual mark (hotkey / console). Takes a few frames after the press so the sheet also shows what followed.
        public static string Mark(string reason) { return Request(reason, false, 3); }

        // Automatic mark: cooldown per reason kind, capped per session.
        public static void Auto(string kind, string reason, int framesAfter)
        {
            if (!On || !AutoOn || inst == null) return;
            float now = Time.realtimeSinceStartup, last;
            if (lastAuto.TryGetValue(kind, out last) && now - last < AutoCooldown) return;
            if (autoCount >= MaxAutoMarks)
            {
                if (autoCount == MaxAutoMarks) { autoCount++; Debug.Log("Screenshot: automatic marks stopped, " + MaxAutoMarks + " this session (F7 still works) | local " + Now()); }
                return;
            }
            lastAuto[kind] = now;
            autoCount++;
            Request(reason, true, framesAfter);
        }

        static string Request(string reason, bool auto, int framesAfter)
        {
            if (inst == null) return "Mark recorder not running.";
            if (inFlight + pending.Count >= MaxInFlight)
            {
                Debug.Log("Screenshot: still writing the last ones; skipped (" + reason + ") | local " + Now());
                return "Skipped: still writing.";
            }
            pending.Add(new Pending { reason = reason, auto = auto, framesLeft = framesAfter, when = DateTime.Now, state = State(), markFrame = Time.frameCount });
            return "Mark requested.";
        }

        static string State()
        {
            var sb = new StringBuilder();
            try
            {
                var top = DaggerfallUI.UIManager.TopWindow;
                sb.Append("window ").Append(top != null ? top.GetType().Name : "none");
                sb.AppendFormat(", frame {0:0} ms, timeScale {1}", Time.unscaledDeltaTime * 1000f, Time.timeScale);
                var gm = GameManager.Instance;
                if (gm != null && gm.PlayerGPS != null)
                {
                    sb.Append(", ").Append(gm.PlayerGPS.CurrentRegionName);
                    if (gm.PlayerGPS.HasCurrentLocation) sb.Append(" / ").Append(gm.PlayerGPS.CurrentLocation.Name);
                    if (gm.PlayerEnterExit != null) sb.Append(gm.PlayerEnterExit.IsPlayerInsideBuilding ? " (inside building)" : gm.PlayerEnterExit.IsPlayerInsideDungeon ? " (dungeon)" : " (outside)");
                }
                if (DaggerfallWorkshop.DaggerfallUnity.Instance != null)
                    sb.Append(", game time ").Append(DaggerfallWorkshop.DaggerfallUnity.Instance.WorldTime.Now.MinTimeString());
                string cm = HitchMonitor.LastLine("[ConversationMode]"), dp = HitchMonitor.LastLine("[DynamicPortraits]");
                if (cm != null) sb.Append(" | last CM: ").Append(cm);
                if (dp != null) sb.Append(" | last DP: ").Append(dp);
            }
            catch (Exception ex) { sb.Append(" (state error ").Append(ex.Message).Append(')'); }
            return sb.ToString();
        }

        void Update()
        {
            if (!On) return;
            if (Input.GetKeyDown(HotKey))
            {
                DaggerfallUI.Instance.PlayOneShot(DaggerfallWorkshop.SoundClips.ButtonClick);
                Mark("hotkey");
            }
            string trig = null;
            lock (logLock) if (logTriggers.Count > 0) { trig = logTriggers.Dequeue(); logTriggers.Clear(); }
            if (trig != null) Auto("log", "log: " + trig, 8);
            KeyValuePair<string, int> wt = default(KeyValuePair<string, int>);
            bool haveWt = false;
            lock (logLock) if (watchTriggers.Count > 0) { wt = watchTriggers.Dequeue(); haveWt = true; }
            if (haveWt) Auto(wt.Key, "event: " + wt.Key, wt.Value);
        }

        IEnumerator EndOfFrame()
        {
            var wait = new WaitForEndOfFrame();
            while (true)
            {
                yield return wait;
                if (!On) continue;
                try { Capture(); } catch (Exception ex) { Debug.Log("[" + Now() + "] [WeebMark] capture error: " + ex.Message); On = false; }
                for (int i = pending.Count - 1; i >= 0; i--)
                {
                    if (--pending[i].framesLeft > 0) continue;
                    Pending p = pending[i];
                    pending.RemoveAt(i);
                    try { Write(p); } catch (Exception ex) { Debug.Log("Screenshot: couldn't write (" + ex.Message + ") | local " + Now()); }
                }
            }
        }

        static void Flip(RenderTexture src, RenderTexture dst)
        {
            if (SystemInfo.graphicsUVStartsAtTop) Graphics.Blit(src, dst, new Vector2(1, -1), new Vector2(0, 1));
            else Graphics.Blit(src, dst);
        }

        void Capture()
        {
            if (full == null || full.width != Screen.width || full.height != Screen.height)
            {
                if (full != null) full.Release();
                full = new RenderTexture(Screen.width, Screen.height, 0, RenderTextureFormat.ARGB32);
                full.Create();
            }
            ScreenCapture.CaptureScreenshotIntoRenderTexture(full);
            RenderTexture t = ring[head];
            if (t == null) { t = ring[head] = new RenderTexture(TileW, TileH, 0, RenderTextureFormat.ARGB32); t.Create(); }
            Flip(full, t);
            ringFrame[head] = Time.frameCount;
            ringMs[head] = Time.unscaledDeltaTime * 1000f;
            head = (head + 1) % RingSize;
            if (filled < RingSize) filled++;
        }

        void Write(Pending p)
        {
            if (full == null || filled == 0) { Debug.Log("Screenshot: no picture to take (" + p.reason + ") | local " + Now()); return; }
            string stamp = p.when.ToString("yyyy-MM-dd_HH-mm-ss");
            string name = Prefix + stamp;
            Directory.CreateDirectory(Dir);
            // v1.7: names are reserved at once (two marks in one second both found the file missing before)
            for (int n = 2; n <= 9 && (reserved.Contains(name) || File.Exists(Path.Combine(Dir, name + ".jpg"))); n++)
                name = Prefix + stamp + "_" + n;
            reserved.Add(name);

            // screen, half size
            int sw = Mathf.Max(8, full.width / 2), sh = Mathf.Max(8, full.height / 2);
            var shot = RenderTexture.GetTemporary(sw, sh, 0, RenderTextureFormat.ARGB32);
            Flip(full, shot);

            // contact sheet, oldest first
            int rows = (filled + Cols - 1) / Cols;
            var sheet = RenderTexture.GetTemporary(Cols * TileW, rows * TileH, 0, RenderTextureFormat.ARGB32);
            var prev = RenderTexture.active;
            RenderTexture.active = sheet; GL.Clear(false, true, Color.black); RenderTexture.active = prev;
            var info = new StringBuilder();
            int start = (head - filled + RingSize) % RingSize, markTile = -1;
            for (int k = 0; k < filled; k++)
            {
                int i = (start + k) % RingSize;
                int col = k % Cols, row = k / Cols;
                // sheet row 0 must end up at the top of the JPEG; texture y runs bottom-up
                Graphics.CopyTexture(ring[i], 0, 0, 0, 0, TileW, TileH, sheet, 0, 0, col * TileW, (rows - 1 - row) * TileH);
                if (markTile < 0 && ringFrame[i] >= p.markFrame) markTile = k + 1;
                info.Append(k > 0 ? "," : "").Append(ringMs[i].ToString("0"));
            }
            string tiles = string.Format("{0} frames in {1}x{2} tiles, frame ms oldest first: {3}; mark at tile {4}", filled, Cols, rows, info, markTile);

            inFlight++;
            int left = 2;
            string shotFile = Path.Combine(Dir, name + ".jpg"), sheetFile = Path.Combine(Dir, name + "_frames.jpg");
            string marker = string.Format("Screenshot: saved {0} ({1}x{2}) + {3}_frames.jpg ({4}) | {5}{6} | local {7} | {8}",
                shotFile, sw, sh, name, tiles, p.auto ? "auto: " : "", p.reason, p.when.ToString("yyyy-MM-dd HH:mm:ss.fff"), p.state);
            Action done = () => { if (Interlocked.Decrement(ref left) == 0) { Debug.Log(marker); Interlocked.Decrement(ref inFlight); } };
            Readback(shot, shotFile, done);
            Readback(sheet, sheetFile, done);
        }

        static void Readback(RenderTexture rt, string file, Action done)
        {
            int w = rt.width, h = rt.height;
            float t0 = Time.realtimeSinceStartup;
            AsyncGPUReadback.Request(rt, 0, TextureFormat.RGBA32, req =>
            {
                RenderTexture.ReleaseTemporary(rt);
                if (req.hasError) { Debug.Log("Screenshot: couldn't read the picture back for " + Path.GetFileName(file) + " | local " + Now()); done(); return; }
                byte[] data = req.GetData<byte>().ToArray();
                SelfFrame = Time.frameCount;
                ThreadPool.QueueUserWorkItem(_ =>
                {
                    try { File.WriteAllBytes(file, JpegWriter.Encode(data, w, h, 85, true)); }
                    catch (Exception ex) { Debug.Log("Screenshot: couldn't write " + file + " (" + ex.Message + ") | local " + Now()); }
                    done();
                });
            });
        }

        public static string Command(string[] args)
        {
            if (args.Length > 0)
            {
                string a = args[0].ToLowerInvariant();
                if (a == "off") { On = false; return "Marks off."; }
                if (a == "on") { On = true; return "Marks on."; }
                if (a == "auto") { AutoOn = args.Length < 2 || args[1].ToLowerInvariant() != "off"; return "Automatic marks " + (AutoOn ? "on" : "off") + "."; }
            }
            return Mark(args.Length > 0 ? string.Join(" ", args) : "console");
        }
    }
}
