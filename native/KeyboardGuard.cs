using System;
using System.Diagnostics;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

namespace QDeck.Sampling
{
    // Runs only for an explicitly requested session. No persistent disable flags.
    internal sealed class KeyboardGuard : NativeWindow
    {
        [StructLayout(LayoutKind.Sequential)]
        private struct InputDevice { public ushort Page, Usage; public uint Flags; public IntPtr Target; }
        [StructLayout(LayoutKind.Sequential)]
        private struct RawKey
        {
            public uint Type, Size;
            public IntPtr Device, Param;
            public ushort Scan, Flags, Reserved, Key;
            public uint Message, Extra;
        }
        [DllImport("user32.dll")] private static extern bool RegisterRawInputDevices(InputDevice[] list,uint count,int size);
        [DllImport("user32.dll")] private static extern uint GetRawInputData(IntPtr raw,uint command,out RawKey data,ref uint size,uint header);
        [DllImport("user32.dll",CharSet=CharSet.Unicode)]
        private static extern uint GetRawInputDeviceInfoW(IntPtr device,uint command,StringBuilder buffer,ref uint size);
        [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr handle,out uint pid);
        [DllImport("cfgmgr32.dll")] private static extern int CM_Disable_DevNode(uint node,uint flags);
        [DllImport("cfgmgr32.dll")] private static extern int CM_Enable_DevNode(uint node,uint flags);

        private readonly KeyboardLease lease = new KeyboardLease();
        private readonly Stopwatch elapsed = Stopwatch.StartNew();
        private Process parent;
        private volatile bool stop;
        private string candidate;
        private bool active, useFilter;
        private KeyboardFilter filter;
        private string verified;
        private long nextCheck;
        private string reason = "cancelled";

        private static int State(string id)
        {
            uint node;
            return Keyboards.CM_Locate_DevNodeW(out node,id,0)==0 ? Keyboards.State(node) : -1;
        }

        private static bool Change(string id, bool enable)
        {
            uint node;
            if (Keyboards.CM_Locate_DevNodeW(out node,id,0)!=0) return false;
            return enable ? CM_Enable_DevNode(node,0)==0 : CM_Disable_DevNode(node,0)==0;
        }

        private bool Foreground()
        {
            uint pid;
            GetWindowThreadProcessId(GetForegroundWindow(),out pid);
            return pid == parent.Id;
        }

        private void Listen(bool on)
        {
            var device = new InputDevice { Page=1, Usage=6, Flags=on ? 0x100u : 1u,
                Target=on ? Handle : IntPtr.Zero };
            if (!RegisterRawInputDevices(new[] {device},1,Marshal.SizeOf(device)) && on)
                throw new InvalidOperationException();
        }

        protected override void WndProc(ref Message message)
        {
            // Only F8 is used to prove which external keyboard is responding.
            if (message.Msg==0xff && !active && !stop)
            {
                RawKey key;
                uint size=(uint)Marshal.SizeOf(typeof(RawKey));
                if (GetRawInputData(message.LParam,0x10000003,out key,ref size,(uint)(8+2*IntPtr.Size))==size &&
                    key.Type==1 && key.Key==0x77 && key.Message==0x100 && Foreground())
                {
                    uint count=1024;
                    var path=new StringBuilder((int)count);
                    if (GetRawInputDeviceInfoW(key.Device,0x20000007,path,ref count)!=UInt32.MaxValue)
                    {
                        string name=path.ToString().ToUpperInvariant();
                        int end=name.LastIndexOf("#{",StringComparison.Ordinal);
                        if (end>4) candidate=name.Substring(4,end-4).Replace('#','\\');
                    }
                }
            }
            base.WndProc(ref message);
        }

        private void Poll(object sender,EventArgs args)
        {
            try
            {
                if (stop || parent.HasExited) { Application.ExitThread(); return; }
                if (active)
                {
                    if (filter!=null)
                    {
                        if (!filter.Drain()) { reason="failed"; Application.ExitThread(); return; }
                        if (elapsed.ElapsedMilliseconds < nextCheck) return;
                        nextCheck=elapsed.ElapsedMilliseconds+400;
                        if (State(verified)!=1 || !filter.Valid()) { reason="removed"; Application.ExitThread(); }
                    }
                    else if (lease.LostExternal(State)) { reason="removed"; Application.ExitThread(); }
                    return;
                }
                if (elapsed.ElapsedMilliseconds>20000) { reason="timeout"; Application.ExitThread(); return; }
                if (candidate==null) return;
                string id=candidate;
                candidate=null;
                var nodes=Keyboards.Scan();
                if (stop || !Foreground() || !nodes.Any(n=>!n.Internal && n.Id==id)) return;
                Listen(false);
                bool acquired;
                if (useFilter)
                {
                    verified=id;
                    filter=new KeyboardFilter();
                    acquired=BoardFilter.Matches(nodes) && State(id)==1 && filter.Start() && State(id)==1;
                }
                else acquired=lease.Acquire(nodes,id,Change,State);
                if (!acquired)
                {
                    reason="unsupported";
                    Application.ExitThread();
                    return;
                }
                active=true;
                reason="restored";
                ((Timer)sender).Interval=useFilter ? 50 : 500;
                Report("locked");
            }
            catch { reason="failed"; Application.ExitThread(); }
        }

        private static void Report(string text)
        {
            try { Console.WriteLine(text); Console.Out.Flush(); }
            catch (System.IO.IOException) { }
        }

        [STAThread]
        private static int Main(string[] args)
        {
            int pid;
            if (args.Length!=2 || (args[0]!="--guard" && args[0]!="--filter") || !Int32.TryParse(args[1],out pid)
                || !Console.IsInputRedirected || !Console.IsOutputRedirected) return 2;
            var guard = new KeyboardGuard { useFilter=args[0]=="--filter" };
            try
            {
                guard.parent=Process.GetProcessById(pid);
                guard.CreateHandle(new CreateParams { Parent=new IntPtr(-3) });
                guard.Listen(true);
                new System.Threading.Thread(delegate() {
                    try { Console.ReadLine(); }
                    catch (System.IO.IOException) { }
                    finally { guard.stop=true; }
                }) { IsBackground=true }.Start();
                using (var timer=new Timer { Interval=125 })
                {
                    timer.Tick+=guard.Poll;
                    timer.Start();
                    Report("waiting");
                    Application.Run();
                }
            }
            catch { guard.reason="failed"; }
            finally
            {
                try { if (guard.filter!=null) guard.filter.Dispose(); }
                catch { guard.reason="unconfirmed"; }
                for (int i=0; guard.lease.HasChanges && i<20; i++)
                {
                    if (guard.lease.Restore(Change,State)) break;
                    if (i==0) Report("retry");
                    System.Threading.Thread.Sleep(500);
                }
                Report(guard.lease.HasChanges ? "unconfirmed" : guard.reason);
                if (guard.Handle!=IntPtr.Zero) guard.DestroyHandle();
            }
            return guard.lease.HasChanges ? 3 : 0;
        }
    }
}
