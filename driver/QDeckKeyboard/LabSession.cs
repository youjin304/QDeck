using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace QDeck.Sampling
{
    // Used by QDeck and the standalone test harness. The GUI sends GetTickCount64() on its
    // own event loop every 250 ms. Stale or buffered messages cannot renew.
    internal sealed class LabSession : IDisposable
    {
        private static Guid iface = new Guid("a41db62e-b26f-4bf4-8971-b20979858863");
        [StructLayout(LayoutKind.Sequential)]
        private struct Key { public Guid guid; public uint pid; }
        [DllImport("cfgmgr32.dll",CharSet=CharSet.Unicode)]
        private static extern int CM_Get_Device_Interface_ListW(ref Guid id,string device,[Out] char[] data,uint chars,uint flags);
        [DllImport("cfgmgr32.dll",CharSet=CharSet.Unicode)]
        private static extern int CM_Get_Device_Interface_PropertyW(string path,ref Key key,out uint type,
            [Out] byte[] data,ref uint bytes,uint flags);
        [DllImport("cfgmgr32.dll")] private static extern int CM_Get_Parent(out uint parent,uint node,uint flags);
        [DllImport("cfgmgr32.dll",CharSet=CharSet.Unicode)]
        private static extern int CM_Get_Device_IDW(uint node,StringBuilder id,uint size,uint flags);
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]
        private static extern SafeFileHandle CreateFileW(string path,uint access,uint share,IntPtr security,
            uint disposition,uint flags,IntPtr template);
        [DllImport("kernel32.dll")]
        private static extern bool DeviceIoControl(SafeFileHandle file,uint code,IntPtr input,uint inputBytes,
            IntPtr output,uint outputBytes,out uint written,IntPtr overlapped);
        [DllImport("kernel32.dll")] private static extern long GetTickCount64();

        private const uint Arm=0x22a004, Renew=0x22a008, Release=0x22a00c;
        private readonly List<SafeFileHandle> files=new List<SafeFileHandle>();
        private long pulse=-1;
        private long maxGap;
        internal string PulseFailure { get; private set; }
        internal long PulseAge {
            get {
                long last=System.Threading.Interlocked.Read(ref pulse);
                return last<0 ? -1 : GetTickCount64()-last;
            }
        }
        internal long MaxGap { get {return System.Threading.Interlocked.Read(ref maxGap);} }
        private string[] targets;
        private string external;
        private readonly Dictionary<string,ExternalWatch> watches=new Dictionary<string,ExternalWatch>();
        private ExternalWatch verified;
        internal bool ConnectionLost { get { return external!=null && (verified==null || verified.Changed); } }

        internal void Unbind()
        {
            external=null;
            verified=null;
            foreach (var watch in watches.Values) watch.Dispose();
            watches.Clear();
        }

        internal void WatchExternal(List<KeyboardNode> nodes)
        {
            foreach (var node in nodes.Where(n=>!n.Internal && n.Enabled)) {
                var watch=new ExternalWatch(node);
                if (!watches.ContainsKey(node.Id) && watch.Register()) watches.Add(node.Id,watch);
                else watch.Dispose();
            }
        }

        internal bool SameConnection(List<KeyboardNode> nodes)
        {
            if (verified==null) return false;
            if (!nodes.Any(verified.Matches)) verified.Invalidate();
            return !verified.Changed;
        }

        internal static bool Fresh(long now,long stamp) { return KeyboardTiming.Fresh(now,stamp); }
        internal static bool NextPulse(long now,long previous,long stamp)
        {
            return KeyboardTiming.NextPulse(now,previous,stamp);
        }

        internal bool Beat(string line)
        {
            long stamp;
            if (!Int64.TryParse(line,out stamp)) { PulseFailure="invalid_pulse";return false; }
            long previous=System.Threading.Interlocked.Read(ref pulse), now=GetTickCount64();
            if (!NextPulse(now,previous,stamp)) {
                PulseFailure=stamp<=previous ? "ui_pulse_order" : stamp>now ? "ui_pulse_future" :
                    !Fresh(now,stamp) ? "ui_pulse_delayed" : "ui_heartbeat_timeout";
                return false;
            }
            System.Threading.Interlocked.Exchange(ref pulse,stamp);
            if(previous>=0 && stamp-previous>maxGap)
                System.Threading.Interlocked.Exchange(ref maxGap,stamp-previous);
            return true;
        }

        internal bool Alive()
        {
            long stamp=System.Threading.Interlocked.Read(ref pulse);
            return Fresh(GetTickCount64(),stamp);
        }

        private static string Parent(string path)
        {
            var key=new Key { guid=new Guid("78c34fc8-104a-4aca-9ea4-d52d996e57"),pid=256 };
            var data=new byte[1024];
            uint size=(uint)data.Length,type,node,parent;
            if (CM_Get_Device_Interface_PropertyW(path,ref key,out type,data,ref size,0)!=0 ||
                type!=18 || size<4 || size>data.Length || size%2!=0) return null;
            string id=Encoding.Unicode.GetString(data,0,(int)size).TrimEnd('\0');
            if (!id.StartsWith(@"QDECK\KEYBOARDLEASE\",StringComparison.OrdinalIgnoreCase) ||
                Keyboards.CM_Locate_DevNodeW(out node,id,0)!=0 || CM_Get_Parent(out parent,node,0)!=0) return null;
            var name=new StringBuilder(256);
            return CM_Get_Device_IDW(parent,name,256,0)==0 ? name.ToString().ToUpperInvariant() : null;
        }

        internal static string[] Targets(List<KeyboardNode> nodes,string id,Func<string,string> inspect)
        {
            var inside=nodes.Where(n=>n.Internal).ToArray();
            if (!nodes.Any(n=>!n.Internal && n.Enabled && n.Id==id) ||
                inside.Select(n=>n.Group).Distinct().Count()!=1 ||
                inside.Any(n=>!n.Enabled || !n.Id.StartsWith(@"HID\") || !n.Group.StartsWith(@"ACPI\")) ||
                inside.Select(n=>n.Id).Distinct().Count()!=inside.Length) return null;
            var typing=new List<string>();
            foreach (var node in inside) {
                string role=inspect(node.Id);
                if (role=="typing") typing.Add(node.Id);
                else if (role!="special") return null;
            }
            return typing.Count==0 ? null : typing.OrderBy(s=>s,StringComparer.Ordinal).ToArray();
        }

        private static bool Send(SafeFileHandle file,uint code)
        {
            uint bytes;
            return DeviceIoControl(file,code,IntPtr.Zero,0,IntPtr.Zero,0,out bytes,IntPtr.Zero);
        }

        // Discovery never opens a control handle. Repeat the entire match after F8.
        private static string[] Interfaces(string[] expected)
        {
            if (expected==null) return null;
            var paths=new char[32768];
            if (CM_Get_Device_Interface_ListW(ref iface,null,paths,(uint)paths.Length,0)!=0) return null;
            var list=new string(paths).Split(new[]{'\0'},StringSplitOptions.RemoveEmptyEntries);
            if (list.Length!=expected.Length) return null;
            var remaining=new HashSet<string>(expected);
            foreach (var path in list)
                if (!remaining.Remove(Parent(path))) return null;
            return remaining.Count==0 ? list : null;
        }

        internal static string Summary(List<KeyboardNode> nodes)
        {
            var outside=nodes.FirstOrDefault(n=>!n.Internal && n.Enabled);
            var targets=outside==null ? null : Targets(nodes,outside.Id,KeyboardUsage.Inspect);
            if (targets!=null && Interfaces(targets)!=null)
                return "1 " + nodes.Where(n=>!n.Internal).Select(n=>n.Group).Distinct().Count() + " qdeck";
            return Keyboards.Summary(nodes,targets!=null);
        }

        // Also used by the third-party backend without opening any QDeck driver handle.
        internal bool BindExternal(List<KeyboardNode> nodes,string id)
        {
            external=id;
            return watches.TryGetValue(id,out verified) && SameConnection(nodes);
        }

        internal bool Start(List<KeyboardNode> nodes,string id,Func<bool> stillReady)
        {
            if (!BindExternal(nodes,id)) return false;
            targets=Targets(nodes,id,KeyboardUsage.Inspect);
            if (targets==null || !Alive() || files.Count!=0) return false;
            var paths=Interfaces(targets);
            if (paths==null) return false;
            foreach (string path in paths)
            {
                var file=CreateFileW(path,0x40000000,0,IntPtr.Zero,3,0,IntPtr.Zero);
                if (file.IsInvalid) { file.Dispose(); return false; }
                files.Add(file);
            }
            return Check(Arm,stillReady);
        }

        private bool Check(uint code,Func<bool> stillReady=null)
        {
            if (ConnectionLost || !Alive() || files.Count==0) return false;
            var nodes=Keyboards.Scan();
            if (!SameConnection(nodes)) return false;
            var current=Targets(nodes,external,KeyboardUsage.Inspect);
            return current!=null && targets.SequenceEqual(current) &&
                   files.All(f=>!ConnectionLost && Alive() && (code!=Arm || (stillReady!=null && stillReady())) &&
                                Send(f,code)) && !ConnectionLost;
        }

        internal bool Keep() { return Check(Renew); }

        internal static bool ReleaseAll<T>(IEnumerable<T> handles, Func<T,bool> release) where T : IDisposable
        {
            bool confirmed=true;
            foreach (var file in handles) {
                try { if (!release(file)) confirmed=false; }
                catch (Exception) { confirmed=false; }
                finally { file.Dispose(); }
            }
            return confirmed;
        }

        internal bool ReleaseConfirmed { get; private set; }

        public void Dispose()
        {
            ReleaseConfirmed=ReleaseAll(files,file=>Send(file,Release));
            files.Clear();
            foreach (var watch in watches.Values) watch.Dispose();
            watches.Clear();
        }
    }
}
