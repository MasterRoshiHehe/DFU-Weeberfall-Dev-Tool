// Weeberfall Report 1.6: script timer. Unity's profiler markers read 0 in a release player, so hitch lines could not
// say WHO stalled. This times every Update / LateUpdate / FixedUpdate / OnGUI, every coroutine step (MoveNext) and
// every window OnPush / OnPop / OnReturn of all game and mod scripts through Harmony (already loaded by another mod),
// per frame, with self time (children subtracted). On a hitch the HitchMonitor prints the top entries, plus how much
// of the frame was scripts at all: the rest is engine work (rendering, shader compiles, texture uploads, loading).
// Dev/debug only: costs well under 1 ms a frame in a town.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace WeeberfallReport
{
    public class ScriptTimer : MonoBehaviour
    {
        public static bool Ready;
        public static bool Patching;
        static int mainThread;
        static readonly Dictionary<MethodBase, int> index = new Dictionary<MethodBase, int>();
        static readonly List<string> names = new List<string>();
        static double[] selfCur = new double[0], selfLast = new double[0];
        static int[] callsCur = new int[0], callsLast = new int[0];
        static readonly List<int> touchedCur = new List<int>(), touchedLast = new List<int>();
        static double topCur, topLast;
        static readonly long[] startStack = new long[256];
        static readonly long[] childStack = new long[256];
        static int depth;
        static readonly double TickMs = 1000.0 / Stopwatch.Frequency;

        static readonly string[] UpdateNames = { "Update", "LateUpdate", "FixedUpdate", "OnGUI" };
        static readonly string[] WindowNames = { "OnPush", "OnPop", "OnReturn" };

        void Start()
        {
            mainThread = Thread.CurrentThread.ManagedThreadId;
            DontDestroyOnLoad(gameObject);
            StartCoroutine(PatchAll());
            StartCoroutine(EndOfFrame());
        }

        IEnumerator EndOfFrame()
        {
            var wait = new WaitForEndOfFrame();
            while (true)
            {
                yield return wait;
                // swap: the frame that just ended becomes "last"; a hitch on it is reported next frame
                var s = selfLast; selfLast = selfCur; selfCur = s;
                var c = callsLast; callsLast = callsCur; callsCur = c;
                foreach (int i in touchedLast) { selfCur[i] = 0; callsCur[i] = 0; }
                touchedLast.Clear(); touchedLast.AddRange(touchedCur); touchedCur.Clear();
                topLast = topCur; topCur = 0;
                depth = 0;
            }
        }

        static bool Skip(Assembly a)
        {
            string n = a.GetName().Name;
            return n == "mscorlib" || n == "System" || n.StartsWith("System.") || n.StartsWith("Unity") || n.StartsWith("Mono.")
                || n.StartsWith("0Harmony") || n.StartsWith("Harmony") || n.StartsWith("MonoMod") || n.StartsWith("nunit") || n.StartsWith("Microsoft")
                || n.StartsWith("netstandard") || n.StartsWith("Newtonsoft") || n.StartsWith("ICSharpCode") || n.StartsWith("Boo.") || n.StartsWith("Mono")
                || n.StartsWith("DOTween") || n.StartsWith("FullSerializer") || n.StartsWith("Ionic") || n == typeof(ScriptTimer).Assembly.GetName().Name;
        }

        static void Collect(List<MethodBase> list)
        {
            const BindingFlags F = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly;
            Type mb = typeof(MonoBehaviour);
            Type win = typeof(DaggerfallWorkshop.Game.UserInterface.IUserInterfaceWindow);
            foreach (Assembly a in AppDomain.CurrentDomain.GetAssemblies())
            {
                if (Skip(a)) continue;
                Type[] types;
                try { types = a.GetTypes(); } catch (ReflectionTypeLoadException e) { types = e.Types.Where(t => t != null).ToArray(); } catch { continue; }
                foreach (Type t in types)
                {
                    try
                    {
                        if (t.IsGenericTypeDefinition || t.ContainsGenericParameters || t.IsInterface) continue;
                        string[] wanted = null;
                        if (mb.IsAssignableFrom(t)) wanted = UpdateNames;
                        else if (win.IsAssignableFrom(t)) wanted = WindowNames;
                        else if (t.Name.StartsWith("<") && typeof(IEnumerator).IsAssignableFrom(t)) wanted = new[] { "MoveNext" };
                        if (wanted == null) continue;
                        foreach (MethodInfo m in t.GetMethods(F))
                        {
                            if (m.IsAbstract || m.IsGenericMethod || m.GetParameters().Length != 0 || Array.IndexOf(wanted, m.Name) < 0) continue;
                            if (m.GetMethodBody() == null) continue;
                            list.Add(m);
                        }
                        if (win.IsAssignableFrom(t) && mb.IsAssignableFrom(t) == false)
                            foreach (MethodInfo m in t.GetMethods(F))
                                if (!m.IsAbstract && m.Name == "Update" && m.GetParameters().Length == 0 && m.GetMethodBody() != null) list.Add(m);
                    }
                    catch { }
                }
            }
        }

        IEnumerator PatchAll()
        {
            // wait until the game is running (and Harmony has been loaded by its provider mod)
            yield return new WaitForSecondsRealtime(15f);
            Assembly h = null;
            while (h == null)
            {
                foreach (Assembly a in AppDomain.CurrentDomain.GetAssemblies())
                    try { if (a.GetType("HarmonyLib.Harmony", false) != null) { h = a; break; } } catch { }
                if (h == null) yield return new WaitForSecondsRealtime(5f);
            }
            Type ht = h.GetType("HarmonyLib.Harmony"), hm = h.GetType("HarmonyLib.HarmonyMethod");
            object harmony = ht.GetConstructor(new[] { typeof(string) }).Invoke(new object[] { "com.masterroshihehe.weeberfallreport.timer" });
            MethodInfo patch = null;
            int pc = 0;
            foreach (var m in ht.GetMethods(BindingFlags.Instance | BindingFlags.Public))
            {
                if (m.Name != "Patch") continue;
                var p = m.GetParameters();
                if (p.Length >= 4 && p[0].ParameterType == typeof(MethodBase) && p.Length > pc) { patch = m; pc = p.Length; }
            }
            if (patch == null) { Debug.Log("[WeebHitch] script timer: Harmony.Patch not found."); yield break; }
            ConstructorInfo ctor = hm.GetConstructor(new[] { typeof(MethodInfo) });
            object pre = ctor.Invoke(new object[] { typeof(ScriptTimer).GetMethod("Pre", BindingFlags.Static | BindingFlags.Public) });
            bool fin = pc >= 5;
            object post = ctor.Invoke(new object[] { typeof(ScriptTimer).GetMethod(fin ? "Fin" : "Post", BindingFlags.Static | BindingFlags.Public) });

            var list = new List<MethodBase>();
            Collect(list);
            // arrays sized up front; Pre ignores methods not yet in the index
            selfCur = new double[list.Count]; selfLast = new double[list.Count];
            callsCur = new int[list.Count]; callsLast = new int[list.Count];
            Patching = true;
            var sw = Stopwatch.StartNew();
            int ok = 0, failed = 0;
            float started = Time.realtimeSinceStartup;
            foreach (MethodBase m in list)
            {
                var frame = Stopwatch.StartNew();
                try
                {
                    object[] args = new object[pc];
                    args[0] = m;
                    args[1] = pre;
                    if (fin) args[4] = post; else args[2] = post;
                    patch.Invoke(harmony, args);
                    index[m] = names.Count;
                    names.Add(m.DeclaringType.FullName + "." + m.Name);
                    ok++;
                }
                catch { failed++; }
                if (sw.ElapsedMilliseconds > 6) { sw.Reset(); sw.Start(); yield return null; }
            }
            Patching = false;
            Ready = true;
            Debug.Log(string.Format("[WeebHitch] script timer ready: {0} methods timed ({1} failed) in {2:0.0} s; hitch lines now list the slowest scripts.",
                ok, failed, Time.realtimeSinceStartup - started));
        }

        public static void Pre(MethodBase __originalMethod, out long __state)
        {
            __state = Stopwatch.GetTimestamp();
            if (Thread.CurrentThread.ManagedThreadId != mainThread || depth >= 255) return;
            startStack[depth] = __state;
            childStack[depth] = 0;
            depth++;
        }

        public static void Post(MethodBase __originalMethod, long __state) { Done(__originalMethod, __state); }

        public static Exception Fin(Exception __exception, MethodBase __originalMethod, long __state)
        {
            Done(__originalMethod, __state);
            return __exception;
        }

        static void Done(MethodBase m, long start)
        {
            if (Thread.CurrentThread.ManagedThreadId != mainThread) return;
            long now = Stopwatch.GetTimestamp();
            // unwind to this call's frame (an exception may have skipped inner ends)
            while (depth > 0 && startStack[depth - 1] != start) depth--;
            if (depth == 0) return;
            depth--;
            long total = now - start;
            long self = total - childStack[depth];
            if (depth > 0) childStack[depth - 1] += total; else topCur += total * TickMs;
            int i;
            if (!index.TryGetValue(m, out i) || i >= selfCur.Length) return;
            if (callsCur[i] == 0) touchedCur.Add(i);
            selfCur[i] += self * TickMs;
            callsCur[i]++;
        }

        // Top scripts of the frame that just ended (self time).
        public static string Report(float frameMs)
        {
            if (!Ready) return Patching ? " | scripts: timer still patching" : "";
            var top = touchedLast.OrderByDescending(i => selfLast[i]).Take(8).Where(i => selfLast[i] >= 0.5).ToList();
            var sb = new StringBuilder();
            sb.AppendFormat(" | scripts {0:0.0} ms of {1:0} ms (rest = engine: render, loading, GPU)", topLast, frameMs);
            if (top.Count > 0)
            {
                sb.Append(": ");
                for (int k = 0; k < top.Count; k++)
                {
                    int i = top[k];
                    if (k > 0) sb.Append(", ");
                    sb.AppendFormat("{0} {1:0.0} ms", names[i], selfLast[i]);
                    if (callsLast[i] > 1) sb.Append(" x").Append(callsLast[i]);
                }
            }
            return sb.ToString();
        }
    }
}
