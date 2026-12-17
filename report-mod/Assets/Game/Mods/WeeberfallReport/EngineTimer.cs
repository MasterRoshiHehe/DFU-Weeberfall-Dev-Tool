// Weeberfall Report 1.7: engine step timer. The script timer showed the 0.5 s exit stall is NOT scripts, so this
// times every step of Unity's player loop (EarlyUpdate.UpdatePreloading, PostLateUpdate.FinishFrameRendering, ...)
// by inserting a timestamp before each step. Hitch lines then name the engine step that took the time.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Text;
using UnityEngine;
using UnityEngine.LowLevel;
using Debug = UnityEngine.Debug;

namespace WeeberfallReport
{
    public static class EngineTimer
    {
        public static bool Ready;
        static long[] stamp = new long[0];
        static double[] lastMs = new double[0];
        static string[] names = new string[0];
        static int count;
        static long frameStart, prevEnd;
        static double lastBetween;
        static readonly double TickMs = 1000.0 / Stopwatch.Frequency;

        public static void Install()
        {
            if (Ready) return;
            try
            {
                PlayerLoopSystem root = PlayerLoop.GetCurrentPlayerLoop();
                var nameList = new List<string>();
                PlayerLoopSystem[] phases = root.subSystemList;
                if (phases == null) return;
                for (int p = 0; p < phases.Length; p++)
                {
                    PlayerLoopSystem[] subs = phases[p].subSystemList;
                    if (subs == null || subs.Length == 0) continue;
                    string phase = phases[p].type != null ? phases[p].type.Name : "phase" + p;
                    var list = new List<PlayerLoopSystem>();
                    foreach (PlayerLoopSystem sub in subs)
                    {
                        list.Add(MarkerAt(nameList.Count));
                        nameList.Add(phase + "." + (sub.type != null ? sub.type.Name : "?"));
                        list.Add(sub);
                    }
                    list.Add(MarkerAt(nameList.Count));
                    nameList.Add(phase + " (end)");
                    phases[p].subSystemList = list.ToArray();
                }
                root.subSystemList = phases;
                count = nameList.Count;
                names = nameList.ToArray();
                stamp = new long[count];
                lastMs = new double[count];
                PlayerLoop.SetPlayerLoop(root);
                Ready = true;
                Debug.Log("[WeebHitch] engine step timer ready: " + count + " player loop steps timed.");
            }
            catch (Exception ex) { Debug.Log("[WeebHitch] engine step timer unavailable: " + ex.Message); }
        }

        static PlayerLoopSystem MarkerAt(int i)
        {
            return new PlayerLoopSystem { type = typeof(EngineTimer), updateDelegate = () => Hit(i) };
        }

        static void Hit(int i)
        {
            long now = Stopwatch.GetTimestamp();
            if (i == 0)
            {
                // a new frame starts: close the previous one
                if (frameStart != 0)
                {
                    for (int k = 0; k < count; k++)
                    {
                        long a = stamp[k];
                        long b = k + 1 < count ? stamp[k + 1] : prevEnd;
                        lastMs[k] = a != 0 && b >= a ? (b - a) * TickMs : 0;
                    }
                    lastBetween = prevEnd != 0 ? (now - prevEnd) * TickMs : 0;
                }
                frameStart = now;
                Array.Clear(stamp, 0, count);
            }
            stamp[i] = now;
            if (i == count - 1) prevEnd = now;
        }

        // The slowest engine steps of the frame that just ended. "(end)" entries = whatever ran after the phase's
        // last step; "between frames" = from the end of the loop to the next frame (vsync wait, OS).
        public static string Report()
        {
            if (!Ready) return "";
            var top = Enumerable.Range(0, count).Where(i => lastMs[i] >= 2.0).OrderByDescending(i => lastMs[i]).Take(6).ToList();
            var sb = new StringBuilder(" | engine steps: ");
            if (top.Count == 0) sb.Append("none over 2 ms");
            for (int k = 0; k < top.Count; k++)
            {
                if (k > 0) sb.Append(", ");
                sb.Append(names[top[k]]).Append(' ').Append(lastMs[top[k]].ToString("0.0")).Append(" ms");
            }
            if (lastBetween >= 2.0) sb.Append(", between frames ").Append(lastBetween.ToString("0.0")).Append(" ms");
            return sb.ToString();
        }
    }
}
