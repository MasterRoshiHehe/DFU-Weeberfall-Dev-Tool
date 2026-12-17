// Weeberfall Report 1.8 - debug tools for Conversation Mode's NPC disposition framework (CM 0.25.0+).
// Everything goes through reflection, so the Report mod still loads without Conversation Mode.
//   weeb_opinion            show the current (or last talked to) NPC's record: opinion, memory, today's counters
//   weeb_opinion log [n]    the last n opinion changes with their reasons (default 20)
//   weeb_opinion set <n>    set that NPC's opinion to n (through CM's Adjust, so the shared disposition follows)
//   weeb_opinion reset      opinion back to 0
//   weeb_opinion forget     opinion 0 and memory wiped (met, times met, days, facts, flags)
// The periodic [WeebState] line carries a short opinion summary of that NPC.

using System;
using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using System.Text;
using UnityEngine;

namespace WeeberfallReport
{
    public static class OpinionDebug
    {
        static readonly Queue<string> changes = new Queue<string>();
        const int Keep = 60;

        public static void Install()
        {
            Application.logMessageReceived += OnLog;
        }

        static void OnLog(string msg, string stack, LogType type)
        {
            if (msg == null || !msg.StartsWith("[ConversationMode] Opinion")) return;
            lock (changes)
            {
                changes.Enqueue("[" + MarkRecorder.Now() + "] " + msg.Substring("[ConversationMode] ".Length));
                while (changes.Count > Keep) changes.Dequeue();
            }
        }

        static Type social, disposition;
        static bool searched;

        static bool Find()
        {
            if (!searched)
            {
                searched = true;
                foreach (Assembly a in AppDomain.CurrentDomain.GetAssemblies())
                {
                    try
                    {
                        Type s = a.GetType("ConversationMode.Social", false);
                        if (s == null) continue;
                        social = s;
                        disposition = a.GetType("ConversationMode.NpcDisposition", false);
                        break;
                    }
                    catch { }
                }
            }
            return social != null;
        }

        static object Current()
        {
            FieldInfo f = social.GetField("Current", BindingFlags.Static | BindingFlags.Public);
            return f != null ? f.GetValue(null) : null;
        }

        // The record: the open conversation's, else the last NPC talked to.
        static object Record(out object ctx)
        {
            ctx = Current();
            if (ctx != null)
            {
                FieldInfo npc = ctx.GetType().GetField("Npc");
                object r = npc != null ? npc.GetValue(ctx) : null;
                if (r != null) return r;
            }
            FieldInfo last = social.GetField("Last", BindingFlags.Static | BindingFlags.Public);
            return last != null ? last.GetValue(null) : null;
        }

        static object Get(object o, string name)
        {
            FieldInfo f = o.GetType().GetField(name);
            return f != null ? f.GetValue(o) : null;
        }

        static void Set(object o, string name, object v)
        {
            FieldInfo f = o.GetType().GetField(name);
            if (f != null) f.SetValue(o, v);
        }

        static string Describe(object r)
        {
            var sb = new StringBuilder();
            foreach (FieldInfo f in r.GetType().GetFields(BindingFlags.Instance | BindingFlags.Public))
            {
                object v = f.GetValue(r);
                if (v is IList)
                {
                    var parts = new List<string>();
                    foreach (object x in (IList)v) parts.Add(x != null ? x.ToString() : "null");
                    v = "[" + string.Join(", ", parts.ToArray()) + "]";
                }
                sb.Append(f.Name).Append('=').Append(v).Append("  ");
            }
            return sb.ToString().TrimEnd();
        }

        public static string StateText()
        {
            try
            {
                if (!Find()) return null;
                object ctx;
                object r = Record(out ctx);
                if (r == null) return null;
                return string.Format("opinion {0} {1} (met {2}x{3})", Get(r, "Key"), Get(r, "Opinion"), Get(r, "TimesMet"), ctx != null ? ", talking" : "");
            }
            catch { return null; }
        }

        // Change the opinion through CM's Adjust when a conversation with this NPC is open (keeps the shared
        // disposition and the panel in step); otherwise write the field.
        static void SetOpinion(object r, object ctx, int value, string why)
        {
            int now = Convert.ToInt32(Get(r, "Opinion"));
            if (now == value) return;
            MethodInfo adjust = disposition != null ? disposition.GetMethod("Adjust", BindingFlags.Static | BindingFlags.Public) : null;
            if (ctx != null && adjust != null)
            {
                adjust.Invoke(null, new object[] { ctx, value - now, 0, why });
                if (Convert.ToInt32(Get(r, "Opinion")) == value) return;   // Adjust skips when Immersive mode is off
            }
            Set(r, "Opinion", value);
            Debug.Log("[ConversationMode] Opinion " + Get(r, "Key") + ": " + now + " -> " + value + " (" + why + ", written directly).");
        }

        public static string Command(string[] args)
        {
            try
            {
                if (!Find()) return "Conversation Mode (0.25.0+) is not loaded.";
                string sub = args != null && args.Length > 0 ? args[0].ToLowerInvariant() : "show";
                if (sub == "log")
                {
                    int n = 20;
                    if (args.Length > 1) int.TryParse(args[1], out n);
                    string[] all;
                    lock (changes) all = changes.ToArray();
                    if (all.Length == 0) return "No opinion changes logged this session.";
                    int from = Math.Max(0, all.Length - n);
                    return string.Join("\n", all, from, all.Length - from);
                }
                object ctx;
                object r = Record(out ctx);
                if (r == null) return "No NPC talked to yet this session.";
                string who = (ctx != null ? "Talking to " : "Last NPC ") + Get(r, "Key");
                switch (sub)
                {
                    case "show":
                        return who + "\n" + Describe(r);
                    case "set":
                        int v;
                        if (args.Length < 2 || !int.TryParse(args[1], out v)) return "Usage: weeb_opinion set <-40..40>";
                        SetOpinion(r, ctx, Mathf.Clamp(v, -40, 40), "debug set");
                        return who + ": opinion now " + Get(r, "Opinion");
                    case "reset":
                        SetOpinion(r, ctx, 0, "debug reset");
                        return who + ": opinion reset to 0.";
                    case "forget":
                        SetOpinion(r, ctx, 0, "debug forget");
                        Set(r, "Met", false);
                        Set(r, "TimesMet", 0);
                        Set(r, "LastDay", 0);
                        Set(r, "PrevDay", 0);
                        Set(r, "FriendlyDay", -1);
                        IList facts = Get(r, "Facts") as IList; if (facts != null) facts.Clear();
                        IList flags = Get(r, "Flags") as IList; if (flags != null) flags.Clear();
                        Debug.Log("[ConversationMode] Opinion " + Get(r, "Key") + ": memory wiped (debug forget).");
                        return who + ": opinion and memory wiped.";
                }
                return "Usage: weeb_opinion [show | log [n] | set <n> | reset | forget]";
            }
            catch (Exception e)
            {
                return "weeb_opinion failed: " + (e.InnerException != null ? e.InnerException.Message : e.Message);
            }
        }
    }
}
