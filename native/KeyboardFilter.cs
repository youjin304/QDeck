using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.IO;

namespace QDeck.Sampling
{
    // Match the most specific PnP hardware ID, never a generic compatible ID.
    internal static class BoardFilter
    {
        internal static bool Recent(long now,long last)
        {
            return last>=0 && now>=last && now-last<60000;
        }

        internal static string PrimaryId(string ids)
        {
            string id=ids.Split('\0')[0].ToUpperInvariant();
            return id.StartsWith(@"HID\") || id.StartsWith(@"ACPI\") ? id : null;
        }

        internal static bool Matches(List<KeyboardNode> nodes)
        {
            var inside=nodes.Where(n=>n.Internal).ToArray();
            return inside.Length>0 && inside.Length<10 && inside.All(n=>n.Enabled) &&
                inside.Select(n=>n.Group).Distinct().Count()==1 &&
                nodes.Any(n=>!n.Internal && n.Enabled) &&
                inside.All(n=>!String.IsNullOrEmpty(n.HardwareId) &&
                    nodes.Count(other=>other.HardwareId==n.HardwareId)==1);
        }

        // Check the entire driver inventory, including virtual/unknown keyboards.
        internal static Dictionary<int,string> Map(List<KeyboardNode> nodes, Func<int,string> identify)
        {
            if (!Matches(nodes)) return null;
            var targets=new HashSet<string>(nodes.Where(n=>n.Internal).Select(n=>n.HardwareId));
            var result=new Dictionary<int,string>();
            for (int device=1; device<=10; device++)
            {
                string id=identify(device);
                if (!targets.Contains(id)) continue;
                if (result.ContainsValue(id)) return null;
                result.Add(device,id);
            }
            return result.Count==targets.Count ? result : null;
        }

        [DllImport("kernel32.dll", CharSet=CharSet.Unicode)]
        private static extern uint QueryDosDevice(string name, StringBuilder target, int size);

        // The keyboard-only LGPL user library and the original x64 driver are pinned independently.
        private const string LibraryHash="C5BFB42DC776E77B5D9FF54393947F923FE8C1628327B93E980534BDF732BC8E";
        internal const string DriverHash="2CB5EC142CFAC879BCE4A2F9549258DB972AEBBD24F4551B6B748B464EB7DBA9";

        internal static bool ReviewedFile(string path,string expected)
        {
            try {
                using (var stream=File.OpenRead(path))
                using (var sha=System.Security.Cryptography.SHA256.Create())
                    return stream.Length<=1024*1024 &&
                        BitConverter.ToString(sha.ComputeHash(stream)).Replace("-","")==expected;
            }
            catch (IOException) { return false; }
            catch (UnauthorizedAccessException) { return false; }
        }

        // An optional adjacent API library keeps the system directory untouched.
        // Never load by bare name, from PATH or from the working directory.
        internal static string LibraryPath()
        {
            return Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"QDeck.KeyboardApi.dll");
        }

        internal static IntPtr LoadReviewedLibrary()
        {
            string path=LibraryPath();
            using (File.OpenRead(path)) {
                if (!ReviewedFile(path,LibraryHash)) return IntPtr.Zero;
                return LoadLibraryExW(path,IntPtr.Zero,0x800); // LOAD_LIBRARY_SEARCH_SYSTEM32
            }
        }

        [DllImport("kernel32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)]
        private static extern IntPtr LoadLibraryExW(string path,IntPtr reserved,uint flags);

        private static bool ClassIsClear(string suffix,string name)
        {
            try {
                var filters=Microsoft.Win32.Registry.GetValue(
                    @"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\Class\{4D36E96"+suffix+"-E325-11CE-BFC1-08002BE10318}",
                    "UpperFilters",null) as string[];
                return filters!=null && !filters.Contains(name,StringComparer.OrdinalIgnoreCase);
            } catch (Exception) { return false; }
        }

        internal const string Journal=@"SOFTWARE\QDeckKeyboard";
        internal const string SessionLock=@"Global\QDeck.Keyboard.Operation.5371";

        internal static bool Endpoint()
        {
            return QueryDosDevice("interception00",new StringBuilder(512),512)!=0;
        }

        internal static bool LibraryReady() { return ReviewedFile(LibraryPath(),LibraryHash); }

        private static bool ReadyPhase()
        {
            try {
                using(var key=Microsoft.Win32.Registry.LocalMachine.OpenSubKey(Journal)) {
                    if(key==null) return true; // Previously scoped external installation.
                    var data=key.GetValue("Transaction") as string[];
                    return data!=null && data.Length==3 && data[2]=="active";
                }
            } catch {return false;}
        }

        internal static bool Installed()
        {
            return Environment.Is64BitProcess && ClassIsClear("B","keyboard") && ClassIsClear("F","mouse") &&
                ReadyPhase() && Endpoint() && LibraryReady() &&
                ReviewedFile(Path.Combine(Environment.SystemDirectory,"drivers","keyboard.sys"),DriverHash);
        }

        internal static bool SameMap(Dictionary<int,string> original,Dictionary<int,string> current)
        {
            return current!=null && current.Count==original.Count &&
                original.All(pair=>current.ContainsKey(pair.Key) && current[pair.Key]==pair.Value);
        }
    }

    internal interface IKeyboardFilterApi : IDisposable
    {
        bool Open();
        string Identify(int slot);
        ushort Mask(int slot);
        int Error { get; }
        void Set(Func<int,bool> select, ushort mask);
        int Poll();
        bool Discard(int slot);
    }

    internal sealed class InterceptionApi : IKeyboardFilterApi
    {
        [DllImport("kernel32.dll",ExactSpelling=true,CharSet=CharSet.Ansi)]
        private static extern IntPtr GetProcAddress(IntPtr module,string name);
        [DllImport("kernel32.dll")] private static extern bool FreeLibrary(IntPtr module);
        private delegate int Predicate(int device);
        private delegate IntPtr CreateContext();
        private delegate void DestroyContext(IntPtr context);
        private delegate uint GetHardwareId(IntPtr context,int device,[Out] byte[] buffer,uint size);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl, SetLastError=true)]
        private delegate ushort GetFilter(IntPtr context,int device);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl, SetLastError=true)]
        private delegate void SetFilter(IntPtr context,Predicate select,ushort filter);
        private delegate int Wait(IntPtr context,uint timeout);
        private delegate int Receive(IntPtr context,int device,[Out] byte[] buffer,uint count);

        private IntPtr module;
        private DestroyContext destroy;
        private GetHardwareId identify;
        private GetFilter read;
        private SetFilter write;
        private Wait wait;
        private Receive receive;

        private T Export<T>(string name) where T:class
        {
            IntPtr address=GetProcAddress(module,"interception_"+name);
            if (address==IntPtr.Zero) throw new EntryPointNotFoundException(name);
            return (T)(object)Marshal.GetDelegateForFunctionPointer(address,typeof(T));
        }

        private IntPtr context;
        private readonly byte[] ids=new byte[4096], discard=new byte[32*32];

        public string Identify(int device)
        {
            uint length=identify(context,device,ids,(uint)ids.Length);
            if (length==0 || length>=ids.Length || length%2!=0) return null;
            return BoardFilter.PrimaryId(Encoding.Unicode.GetString(ids,0,(int)length));
        }

        public bool Open()
        {
            if (!BoardFilter.Installed()) return false;
            module=BoardFilter.LoadReviewedLibrary();
            if (module==IntPtr.Zero) return false;
            destroy=Export<DestroyContext>("destroy_context");
            identify=Export<GetHardwareId>("get_hardware_id");
            read=Export<GetFilter>("get_filter");
            write=Export<SetFilter>("set_filter");
            wait=Export<Wait>("wait_with_timeout");
            receive=Export<Receive>("receive");
            context=Export<CreateContext>("create_context")();
            return context!=IntPtr.Zero;
        }

        [DllImport("kernel32.dll",ExactSpelling=true)]
        private static extern void SetLastError(uint error);
        public int Error { get; private set; }
        public ushort Mask(int device)
        {
            SetLastError(0);
            ushort value=read(context,device);
            Error=Marshal.GetLastWin32Error();
            return value;
        }
        public void Set(Func<int,bool> select,ushort mask)
        {
            SetLastError(0);
            write(context,d=>select(d) ? 1 : 0,mask);
            Error=Marshal.GetLastWin32Error();
        }
        public int Poll() { return wait(context,0); }

        public bool Discard(int device)
        {
            try { return receive(context,device,discard,32)>0; }
            finally { Array.Clear(discard,0,discard.Length); }
        }

        public void Dispose()
        {
            if (context!=IntPtr.Zero) destroy(context);
            context=IntPtr.Zero;
            if (module!=IntPtr.Zero) FreeLibrary(module);
            module=IntPtr.Zero;
        }
    }

    internal sealed class KeyboardFilter : IDisposable
    {
        // INTERCEPTION_FILTER_KEY_DOWN. Keep key-up events flowing for held keys.
        private const ushort KeyDown=1;
        private readonly IKeyboardFilterApi api;
        private readonly Func<string,string> inspect;
        private Dictionary<int,string> devices;
        private bool enabled,disposed,opened;
        private string externalId;
        // The linked keyboard must be positively identified by Windows
        // and absent from the filter stack. Replugging may change its slot.
        private bool ExternalSafe(List<KeyboardNode> nodes)
        {
            return nodes.Any(n=>n.Id==externalId && !n.Internal && n.Enabled) &&
                   nodes.All(n=>n.Internal || n.FilterAttached==false);
        }

        internal KeyboardFilter() : this(new InterceptionApi(),KeyboardUsage.Inspect) { }
        internal KeyboardFilter(IKeyboardFilterApi api,Func<string,string> inspect)
        {
            this.api=api;
            this.inspect=inspect;
        }

        private Dictionary<int,string> TypingMap(List<KeyboardNode> nodes)
        {
            if (!ExternalSafe(nodes) || !BoardFilter.Matches(nodes)) return null;
            var targets=LabSession.Targets(nodes,externalId,inspect);
            if (targets==null || nodes.Any(n=>n.Internal && n.FilterAttached!=targets.Contains(n.Id))) return null;
            var typing=nodes.Where(n=>n.Internal && targets.Contains(n.Id)).ToList();
            var expected=new HashSet<string>(typing.Select(n=>n.HardwareId));
            var result=new Dictionary<int,string>();
            for (int i=1;i<=10;i++) {
                string id=api.Identify(i);
                if (String.IsNullOrEmpty(id)) continue;
                // Unexpected hardware (including an external keyboard) or
                // duplicate slots invalidate the entire session.
                if (!expected.Remove(id)) return null;
                result.Add(i,id);
            }
            return expected.Count==0 ? result : null;
        }

        internal string Failure { get; private set; }
        // A numeric diagnostic never carries input data or device identifiers.
        internal int Diagnostic { get; private set; }
        private bool zeroReadback;
        internal bool AwaitingInput { get; private set; }

        internal bool Start(List<KeyboardNode> nodes,Func<bool> ready,string external)
        {
            Failure="filter_open";
            if (disposed || enabled) return false;
            externalId=external;
            if (!ExternalSafe(nodes)) { Failure="external_missing"; return false; }
            if (!opened && !(opened=api.Open())) return false;
            Diagnostic=0;
            AwaitingInput=zeroReadback=false;
            Failure="filter_busy";
            for (int device=1; device<=10; device++)
                if (api.Mask(device)!=0) return false;
            Failure="filter_map";
            devices=TypingMap(nodes);
            if (devices==null || devices.Count==0) return false;
            Failure="cancelled";
            if (!ready()) return false;
            Failure="filter_verify";
            // Recheck both ends immediately before writing. Never follow a
            // remembered slot number across a USB detach/attach.
            if (!ExternalSafe(nodes) || devices.Any(p=>api.Identify(p.Key)!=p.Value) ||
                !ready()) return false;
            enabled=true;
            api.Set(devices.ContainsKey,KeyDown);
            int lastWriteError=api.Error;
            if (!Valid(nodes)) {
                if (Diagnostic!=33 || devices.Count!=1 || lastWriteError!=0) {
                    if (Diagnostic==33 && lastWriteError!=0) Diagnostic=0x10000 | (lastWriteError & 0xffff);
                    return false;
                }
                // A zero read is not proof of filtering. A single verified
                // typing slot can prove delivery in a bounded foreground trial.
                zeroReadback=AwaitingInput=true;
            }
            if (!ready()) { Diagnostic=35; return false; }
            Failure=null;
            return true;
        }

        internal bool Valid(List<KeyboardNode> nodes)
        {
            if (disposed || !enabled || !BoardFilter.SameMap(devices,TypingMap(nodes))) {
                Diagnostic=31;
                return false;
            }
            foreach (var pair in devices) {
                if (api.Identify(pair.Key)!=pair.Value) { Diagnostic=32; return false; }
                ushort mask=api.Mask(pair.Key);
                if (mask==KeyDown) zeroReadback=false;
                if (mask!=KeyDown) {
                    int error=api.Error;
                    if (zeroReadback && mask==0 && error==0) continue;
                    Diagnostic=mask!=0 ? 0x20000 | mask : error!=0 ? 0x30000 | (error & 0xffff) : 33;
                    return false;
                }
            }
            return true;
        }

        internal bool Drain()
        {
            if (disposed || !enabled) return false;
            for (int i=0;i<8;i++)
            {
                int device=api.Poll();
                if (device==0) break;
                if (!devices.ContainsKey(device) || api.Identify(device)!=devices[device] ||
                    !api.Discard(device)) return false;
                AwaitingInput=false;
            }
            return true;
        }

        internal static bool ClearAndCheck(IEnumerable<int> slots,Action clear,Func<int,ushort> read)
        {
            clear();
            bool confirmed=true;
            foreach (int slot in slots)
                if (read(slot)!=0) confirmed=false;
            return confirmed;
        }

        internal bool ClearObserved { get { return !enabled; } }

        // Release the selected mask before closing the entire driver context.
        internal bool Release()
        {
            if (!enabled) return true;
            enabled=!ClearAndCheck(devices.Keys,()=>api.Set(devices.ContainsKey,0),
                d=>api.Identify(d)==devices[d] && api.Mask(d)==0 && api.Error==0 ? (ushort)0 : (ushort)0xffff);
            return !enabled;
        }

        public void Dispose()
        {
            if (disposed) return;
            disposed=true;
            try { Release(); }
            finally { api.Dispose(); }
        }
    }
}
