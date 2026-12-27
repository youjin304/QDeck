using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;

namespace QDeck.Sampling
{
    // A bounded, F8-only experiment. Never use a prediction to suppress input.
    internal sealed class F8Stats
    {
        private sealed class Pair
        {
            public int raw, hook, actual, guess;
        }
        private readonly Dictionary<uint,Pair> pairs=new Dictionary<uint,Pair>();
        private int last, inside, outside;
        private long lastAt;
        internal const int Internal=1, External=2;
        private Pair Sample(uint timestamp)
        {
            Pair value;
            if (!pairs.TryGetValue(timestamp,out value)) {
                value=new Pair();
                pairs.Add(timestamp,value);
            }
            return value;
        }
        internal void Hook(uint timestamp,long now)
        {
            var value=Sample(timestamp);
            value.hook++;
            value.guess=now>=lastAt && now-lastAt<=100 ? last : 0;
        }
        internal void Raw(uint timestamp,long now,int source,bool down)
        {
            last=source;
            lastAt=now;
            if (!down) return;
            if (source==Internal) inside++;
            if (source==External) outside++;
            var value=Sample(timestamp);
            value.raw++;
            value.actual=source;
        }
        internal string Summary()
        {
            int correct=0,wrong=0,undecided=0;
            foreach (var p in pairs.Values) {
                if (p.raw!=1 || p.hook!=1 || p.actual==0 || p.guess==0)
                    undecided+=Math.Max(p.raw,p.hook);
                else if (p.actual==p.guess) correct++;
                else wrong++;
            }
            return String.Join(":",inside,outside,correct,wrong,undecided);
        }
    }

    internal sealed class F8Probe : IDisposable
    {
        private delegate IntPtr LowLevel(int code,IntPtr message,IntPtr data);
        [DllImport("user32.dll")] private static extern IntPtr SetWindowsHookExW(int type,LowLevel callback,IntPtr module,uint thread);
        [DllImport("kernel32.dll")] private static extern IntPtr GetModuleHandleW(string module);
        [DllImport("user32.dll")] private static extern IntPtr CallNextHookEx(IntPtr hook,int code,IntPtr message,IntPtr data);
        [DllImport("user32.dll")] private static extern bool UnhookWindowsHookEx(IntPtr hook);
        [DllImport("user32.dll")] private static extern uint GetMessageTime();
        private readonly LowLevel callback;
        private readonly Func<bool> foreground;
        private readonly Func<long> milliseconds;
        private readonly Dictionary<string,int> sources=new Dictionary<string,int>();
        private IntPtr handle;
        internal readonly F8Stats Stats=new F8Stats();

        internal F8Probe(List<KeyboardNode> nodes,string selected,Func<bool> focused,Func<long> clock)
        {
            foreach (var n in nodes.Where(n=>n.Enabled)) {
                if (n.Internal) sources[n.Id]=F8Stats.Internal;
                else if (Keyboards.Accepts(nodes,n.Id,selected)) sources[n.Id]=F8Stats.External;
            }
            foreground=focused;
            milliseconds=clock;
            callback=Observe;
        }
        internal bool Start()
        {
            if (!sources.ContainsValue(F8Stats.Internal) || !sources.ContainsValue(F8Stats.External)) return false;
            handle=SetWindowsHookExW(13,callback,GetModuleHandleW(null),0);
            return handle!=IntPtr.Zero;
        }
        private IntPtr Observe(int code,IntPtr message,IntPtr data)
        {
            try {
                // WM_KEYDOWN, F8 only, ignore injected events. No I/O in the hook.
                if (code==0 && message==(IntPtr)0x100 && foreground() &&
                    Marshal.ReadInt32(data)==0x77 && (Marshal.ReadInt32(data,8)&0x10)==0)
                    Stats.Hook(unchecked((uint)Marshal.ReadInt32(data,12)),milliseconds());
            } catch (Exception) { /* Never interfere with input delivery. */ }
            return CallNextHookEx(IntPtr.Zero,code,message,data);
        }
        internal void Raw(string id,bool down)
        {
            int source;
            sources.TryGetValue(id,out source);
            Stats.Raw(GetMessageTime(),milliseconds(),source,down);
        }
        public void Dispose()
        {
            if (handle!=IntPtr.Zero) UnhookWindowsHookEx(handle);
            handle=IntPtr.Zero;
            GC.KeepAlive(callback);
        }
    }
}
