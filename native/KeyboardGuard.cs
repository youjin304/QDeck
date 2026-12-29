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

        private readonly Stopwatch elapsed = Stopwatch.StartNew();
        private Process parent;
        private volatile bool stop;
        private string selected;
        private readonly F8Confirmation confirmation = new F8Confirmation();
        private bool active, useFilter, verifyOnly, automatic;
        private string candidate;
        private IntPtr source, ignoredSource;
        private long ignoreUntil;
        // Fresh input is required only to arm a new connection.
        private long candidateAt=-1;
        private long lastAck;
        private bool pendingInput, topologyChanged;
        private string stopCause,changeCause,scanStage;
        private int workerId;
        private long lockedAt=-1,scanMs=-1,scanMax;
        private void Cause(string value)
        {
            System.Threading.Interlocked.CompareExchange(ref stopCause,value,null);
        }
        private void Trace(string action,string detail)
        {
            if(!useFilter) return;
            string backend="filter";
#if QDECK_PS2
            if(oem) backend="oem";
#endif
            KeyboardDiagnostics.Write(workerId,"mode="+(automatic ? "auto" : "manual")+
                " backend="+backend+" event="+action+" "+detail);
        }
        private void Locked()
        {
            lockedAt=elapsed.ElapsedMilliseconds;
            scanMs=-1;scanMax=0;
            Report("locked");
            Trace("locked","connection=verified");
        }
        private void Released(bool confirmed,string timing,long uiAge)
        {
            string action=lockedAt<0 ? "arm_failed" : "release";
            Trace(action,"cause="+(stopCause ?? reason)+" result="+(confirmed ? "clear_confirmed" : "clear_unconfirmed")+
                " duration_ms="+(lockedAt<0 ? -1 : elapsed.ElapsedMilliseconds-lockedAt)+
                " ui_age_ms="+uiAge+" ui_max_gap_ms="+filterWatch.MaxGap+
                " scan_ms="+scanMs+" scan_max_ms="+scanMax+timing);
            lockedAt=-1;
        }
        [DllImport("kernel32.dll")] private static extern long GetTickCount64();
        private KeyboardFilter filter;
#if QDECK_PS2
        private bool oem;
        private Ps2Live original;
#if QDECK_PS2_LAB
        private long activeSince;
        private string experiment;
        private bool injected;
#endif
        private bool ReleaseOriginal()
        {
            if(original==null) return true;
            long uiAge=filterWatch.PulseAge;
            original.Dispose();
#if QDECK_PS2_LAB
            if(original.PeerRestored) Report("bench-peer-restored");
            if(original.ClearObserved) Report("bench-clear");
#endif
            bool ok=original.ClearObserved;
            Released(ok,original.Timing,uiAge);
            original=null;
            if(!ok) reason="unconfirmed";
            return ok;
        }
        private bool StartOriginal(System.Collections.Generic.List<KeyboardNode> nodes, string id)
        {
            original=new Ps2Live();
            if(!original.Start(nodes,FilterReady,id)) {
                Cause(original.Failure ?? "oem_arm_failed");
                return false;
            }
#if QDECK_PS2_LAB
            activeSince=GetTickCount64();
#endif
            return true;
        }
        private void PollOriginal()
        {
#if QDECK_PS2_LAB
            if(!injected && GetTickCount64()-activeSince>=1200 && experiment!=null) {
                injected=true;
                if(experiment=="guard") {
                    original.TerminateOwnGuard();
                    Report("bench-guard-killed");
                } else if(experiment=="stall") {
                    Report("bench-worker-stall");
                    System.Threading.Thread.Sleep(1250);
                }
            }
#endif
            if(!original.Keep() || !filterWatch.Alive()) {
                Cause(original.Failure ?? "ui_heartbeat_timeout");
                reason="restored";
                Application.ExitThread();
                return;
            }
            if(topologyChanged || filterWatch.ConnectionLost) {
                Cause(filterWatch.ConnectionLost ? "linked_device_change" : changeCause);
                if(automatic) Standby(); else Application.ExitThread();
                return;
            }
            if(elapsed.ElapsedMilliseconds<nextCheck) return;
            nextCheck=elapsed.ElapsedMilliseconds+350;
            long start=elapsed.ElapsedMilliseconds;
            string failure=null;
            try {
                scanStage="enumeration_error";
                var current=Keyboards.Scan();
                scanStage="connection_check_error";
                if(!filterWatch.SameConnection(current)) failure="linked_interface_missing";
                else if(!Keyboards.Accepts(current,verified,selected)) failure="linked_identity_changed";
                else {
                    scanStage="oem_validation_error";
                    if(!original.Valid(current)) failure=original.Failure ?? "oem_invalid";
                }
                scanStage=null;
            } finally {
                scanMs=elapsed.ElapsedMilliseconds-start;
                scanMax=Math.Max(scanMs,scanMax);
            }
            if(failure!=null) {
                Cause(failure);
                if(automatic) Standby(); else Application.ExitThread();
                return;
            }
            Report("renewed");
        }
#endif
        private F8Probe probe;
        private LabSession lab;
        private LabSession filterWatch;
        private LabSession Heartbeat { get { return lab ?? filterWatch; } }
        private string verified;
        private long nextCheck, proofDeadline;
        private string reason = "cancelled";

        private static int State(string id)
        {
            uint node;
            return Keyboards.CM_Locate_DevNodeW(out node,id,0)==0 ? Keyboards.State(node) : -1;
        }

        private bool Foreground()
        {
            uint pid;
            GetWindowThreadProcessId(GetForegroundWindow(),out pid);
            return pid == parent.Id;
        }

        private void Listen(bool on)
        {
            var device = new InputDevice { Page=1, Usage=6, Flags=on ? (automatic ? 0x2100u : 0x100u) : 1u,
                Target=on ? Handle : IntPtr.Zero };
            if (!RegisterRawInputDevices(new[] {device},1,Marshal.SizeOf(device)) && on)
                throw new InvalidOperationException();
        }

        private static string SourceId(IntPtr device)
        {
            if (device==IntPtr.Zero) return null;
            uint count=1024;
            var path=new StringBuilder((int)count);
            if (GetRawInputDeviceInfoW(device,0x20000007,path,ref count)==UInt32.MaxValue) return null;
            string name=path.ToString().ToUpperInvariant();
            int end=name.LastIndexOf("#{",StringComparison.Ordinal);
            return end>4 ? name.Substring(4,end-4).Replace('#','\\') : null;
        }

        // In automatic mode only read RID_HEADER. No scan code or key value
        // is needed to detect activity on the previously paired interface.
        private void Activity(IntPtr input)
        {
            // Once armed, keyboard traffic is not a heartbeat. PnP and the
            // independent process watchdogs remain active without typing.
            if (active) return;
            RawKey header;
            uint size=(uint)(8+2*IntPtr.Size);
            if (GetRawInputData(input,0x10000005,out header,ref size,size)!=size ||
                header.Type!=1 || header.Device==IntPtr.Zero) return;
            if (candidate!=null || (ignoredSource==header.Device && GetTickCount64()<ignoreUntil)) return;
            candidate=SourceId(header.Device);
            source=header.Device;
            candidateAt=GetTickCount64();
        }

        private bool Standby()
        {
#if QDECK_PS2
            if(!ReleaseOriginal()) { Application.ExitThread();return false; }
#endif
            if (filter!=null) {
                long uiAge=filterWatch.PulseAge;
                filter.Dispose();
                Released(filter.ClearObserved,"",uiAge);
                if (!filter.ClearObserved) {
                    reason="unconfirmed";
                    Application.ExitThread();
                    return false;
                }
                filter=null;
            }
            topologyChanged=false;
            changeCause=null;
            if(!stop) stopCause=null;
            ignoredSource=IntPtr.Zero;
            filterWatch.Unbind();
            active=pendingInput=false;
            verified=candidate=null;
            source=IntPtr.Zero;
            candidateAt=-1;
            nextCheck=0;
            reason="cancelled";
            Report("standby");
            return true;
        }

        private void TryLinked()
        {
            if (topologyChanged) { Standby(); return; }
            if (elapsed.ElapsedMilliseconds-lastAck>=400) {
                lastAck=elapsed.ElapsedMilliseconds;
                Report("renewed");
            }
            if (candidate==null || !filterWatch.Alive()) return;
            string id=candidate;
            candidate=null;
            if (!LabSession.Fresh(GetTickCount64(),candidateAt)) return;
            var nodes=Keyboards.Scan();
            if (!Keyboards.Accepts(nodes,id,selected) || !BoardFilter.Matches(nodes)) {
                ignoredSource=source;
                ignoreUntil=GetTickCount64()+3000;
                return;
            }
            filterWatch.WatchExternal(nodes);
            verified=id;
            if (!filterWatch.BindExternal(nodes,id) || !FilterReady()) { Standby(); return; }
#if QDECK_PS2
            if(oem) {
                Report("arming");
                if(!StartOriginal(nodes,id)) {
                    reason="oem_failed";Application.ExitThread();return;
                }
                active=true;reason="restored";Locked();return;
            }
#endif
            if (filter==null) filter=new KeyboardFilter();
            Report("arming");
            if (!filter.Start(nodes,FilterReady,id) || !FilterReady()) {
                reason=filter.Failure ?? "filter_verify";
                Application.ExitThread();
                return;
            }
            active=true;
            reason="restored";
            pendingInput=filter.AwaitingInput;
            if(pendingInput) Report("pending"); else Locked();
        }

        protected override void WndProc(ref Message message)
        {
            // Paired sessions use source-only headers. Manual proof remains foreground F8.
            if (automatic && !stop && message.Msg==0xff) Activity(message.LParam);
            else if (automatic && message.Msg==0xfe) {
                // End any old mapping before accepting another keyboard report.
                topologyChanged=active || filter!=null;
                changeCause=message.WParam==new IntPtr(1) ? "raw_keyboard_arrival" : "raw_keyboard_removal";
                ignoredSource=IntPtr.Zero;
                source=IntPtr.Zero;
                candidate=null;
                candidateAt=-1;
            }
            else if (message.Msg==0xff && !active && !stop)
            {
                RawKey key;
                uint size=(uint)Marshal.SizeOf(typeof(RawKey));
                if (GetRawInputData(message.LParam,0x10000003,out key,ref size,(uint)(8+2*IntPtr.Size))==size &&
                    key.Type==1 && key.Key==0x77)
                {
                    bool down=key.Message==0x100 || key.Message==0x104;
                    bool normal=key.Message==0x100 || key.Message==0x101;
                    bool focused=Foreground();
                    string id=focused && normal ? SourceId(key.Device) : null;
                    if (probe!=null) {
                        if (id!=null) probe.Raw(id,down);
                    } else {
                        confirmation.Observe(id,key.Device,down,focused && normal && !F8Confirmation.Modified(),
                                             elapsed.ElapsedMilliseconds);
                    }
                }
            }
            base.WndProc(ref message);
        }

        private bool ReadyToConfirm()
        {
            return !stop && !parent.HasExited && elapsed.ElapsedMilliseconds<20000 &&
                   Foreground() && !F8Confirmation.F8Down() && !F8Confirmation.Modified();
        }

        private bool FilterReady()
        {
            return (automatic ? !stop && !parent.HasExited && LabSession.Fresh(GetTickCount64(),candidateAt)
                              : ReadyToConfirm()) && !filterWatch.ConnectionLost &&
                filterWatch.Alive() && State(verified)==1;
        }

        private void Poll(object sender,EventArgs args)
        {
            try
            {
                if (stop || parent.HasExited) {
                    Cause(stop ? "input_closed" : "parent_exited");
                    Application.ExitThread(); return;
                }
                if (probe!=null) {
                    if (elapsed.ElapsedMilliseconds>=nextCheck) {
                        nextCheck=elapsed.ElapsedMilliseconds+500;
                        Report("stats:"+probe.Stats.Summary());
                    }
                    if (!Foreground() || elapsed.ElapsedMilliseconds>=20000) {
                        reason="compared";
                        Application.ExitThread();
                    }
                    return;
                }
                if (automatic && !active) { TryLinked(); return; }
                if (active)
                {
#if QDECK_PS2
                    if(original!=null) {PollOriginal();return;}
#endif
                    if (lab!=null)
                    {
                        if (!lab.Keep()) { reason=lab.ConnectionLost ? "device_changed" : "failed"; Application.ExitThread(); }
#if !QDECK_KMDF_LAB
                        else Report("renewed");
#endif
                        return;
                    }
                    if (filter!=null)
                    {
                        if (automatic && filterWatch.Alive() &&
                            (topologyChanged || filterWatch.ConnectionLost)) {
                            Cause(filterWatch.ConnectionLost ? "linked_device_change" : changeCause);
                            Standby();
                            return;
                        }
                        if (!filterWatch.Alive() || filterWatch.ConnectionLost)
                        {
                            Cause(filterWatch.ConnectionLost ? "linked_device_change" : "ui_heartbeat_timeout");
                            reason=filterWatch.ConnectionLost ? "device_changed" : "restored";
                            Application.ExitThread();
                            return;
                        }
                        if (proofDeadline!=0 && (elapsed.ElapsedMilliseconds>=proofDeadline || !Foreground())) {
                            reason="filter_verify";
                            Application.ExitThread();
                            return;
                        }
                        if (!filter.Drain()) { reason="failed"; Application.ExitThread(); return; }
                        if (elapsed.ElapsedMilliseconds < nextCheck) return;
                        nextCheck=elapsed.ElapsedMilliseconds+400;
                        var current=Keyboards.Scan();
                        if (!filterWatch.SameConnection(current) || !Keyboards.Accepts(current,verified,selected) ||
                            !filter.Valid(current)) {
                            Cause("filter_mapping_changed");
                            if (automatic) Standby();
                            else { reason="device_changed"; Application.ExitThread(); }
                        }
                        else if (pendingInput && !filter.AwaitingInput) {
                            pendingInput=false;
                            Locked();
                        }
                        else if (proofDeadline!=0 && !filter.AwaitingInput) {
                            if (!Foreground() || elapsed.ElapsedMilliseconds>=proofDeadline ||
                                !filterWatch.Alive() || filterWatch.ConnectionLost || stop || parent.HasExited) {
                                reason="filter_verify";
                                Application.ExitThread();
                                return;
                            }
                            proofDeadline=0;
                            Locked();
                        }
                        else Report("renewed");
                    }
                    return;
                }
                if (elapsed.ElapsedMilliseconds>=20000) { reason="timeout"; Application.ExitThread(); return; }
                string id=confirmation.Take(Foreground() && !F8Confirmation.Modified(),elapsed.ElapsedMilliseconds);
                if (id==null || F8Confirmation.F8Down()) return;
                var nodes=Keyboards.Scan();
                if (elapsed.ElapsedMilliseconds>=20000) { reason="timeout"; Application.ExitThread(); return; }
                if (!ReadyToConfirm() || !Keyboards.Accepts(nodes,id,selected)) return;
                Listen(false);
                if (verifyOnly)
                {
                    reason=State(id)==1 ? "verified" : "failed";
                    if (reason=="verified") {
                        var group=nodes.First(n=>n.Id==id).Group;
                        Report("keyboard:"+Keyboards.Identity(nodes.Where(n=>!n.Internal && n.Enabled && n.Group==group)));
                    }
                    Application.ExitThread();
                    return;
                }
                bool acquired;
                if (lab!=null)
                {
                    verified=id;
                    acquired=lab.Start(nodes,id,ReadyToConfirm) && State(id)==1 && !lab.ConnectionLost && ReadyToConfirm();
                }
                else
                if (useFilter)
                {
                    verified=id;
                    Report("arming");
                    var sourceGroup=nodes.First(k=>k.Id==id).Group;
                    selected=Keyboards.Identity(nodes.Where(n=>!n.Internal && n.Enabled && n.Group==sourceGroup));
                    Report("keyboard:"+selected);
#if QDECK_PS2
                    if(oem) {
                        acquired=filterWatch.BindExternal(nodes,id) && StartOriginal(nodes,id);
                        if(!acquired) {reason="oem_failed";Application.ExitThread();return;}
                    } else
#endif
                    {
                        filter=new KeyboardFilter();
                        acquired=BoardFilter.Matches(nodes) && filterWatch.BindExternal(nodes,id) &&
                            filter.Start(nodes,FilterReady,id) && FilterReady();
                    }
                }
                else acquired=false;
                if (!acquired)
                {
                    reason=filter==null ? "unsupported" : (filter.Failure ?? "filter_verify");
                    if (Heartbeat!=null && Heartbeat.ConnectionLost) reason="device_changed";
                    Application.ExitThread();
                    return;
                }
                active=true;
                reason="restored";
                ((Timer)sender).Interval=useFilter ? 50 : 500;
                if (lab!=null) ((Timer)sender).Interval=250;
                if (filter!=null && filter.AwaitingInput) {
                    proofDeadline=elapsed.ElapsedMilliseconds+6000;
                    Report("trial");
                }
                else Locked();
            }
            catch { Cause(scanStage ?? "worker_exception");reason="failed"; Application.ExitThread(); }
        }

        private static void Report(string text)
        {
            try { Console.WriteLine(text); Console.Out.Flush(); }
            catch (System.IO.IOException) { }
        }

        [STAThread]
        private static int Main(string[] args)
        {
#if QDECK_PS2
            if(args.Length==1 && args[0]=="--oem-rescue") return Ps2Live.Rescue();
            if(args.Length>=2 && (args[0]=="--oem" || args[0]=="--oem-auto")) {
                if(args[0]=="--oem-auto" && args.Length!=3) return 2;
                using(var lease=new System.Threading.Mutex(false,BoardFilter.SessionLock)) {
                    try { if(!lease.WaitOne(0)) {Report("filter_busy");return 2;} }
                    catch(System.Threading.AbandonedMutexException) { }
                    try {return Run(args,true);} finally {lease.ReleaseMutex();}
                }
            }
#endif
            return Run(args,false);
        }

        private static int Run(string[] args,bool originalMode)
        {
#if !QDECK_KMDF_LAB
            // Report topology only. Do not open an Interception endpoint,
            // poll a filter mask or send an OEM Feature report.
            if (args.Length==1 && args[0]=="--ps2-stack" && Console.IsOutputRedirected)
            {
                try {
                    var status=Keyboards.InspectPs2Stack(Keyboards.Scan());
                    Report("ps2-stack "+status);
                    return status==Keyboards.Ps2Stack.NoInterceptionDetected ? 0 : 2;
                } catch (Exception) { Report("ps2-stack Unknown"); return 1; }
            }
            if (args.Length==1 && args[0]=="--scope" && Console.IsOutputRedirected)
            {
                try {
                    var boards=Keyboards.Scan();
#if QDECK_PS2
                    Report(Ps2Support.Summary(boards));
#else
                    Report(LabSession.Summary(boards));
#endif
                    foreach (var board in boards) {
                        var role=board.Internal ? KeyboardUsage.Inspect(board.Id) : "external";
                        Report(role+" "+(board.FilterAttached.HasValue ?
                            (board.FilterAttached.Value ? "filtered" : "clear") : "unknown"));
                    }
                    return 0;
                } catch (Exception) { return 1; }
            }
            if (args.Length==1 && (args[0]=="--list" || args[0]=="--inspect") && Console.IsOutputRedirected)
            {
                try {
                    var nodes=Keyboards.Scan();
                    var names=Keyboards.ExternalNames(nodes);
                    if (args[0]=="--inspect") {
                        // Only expose collection labels, never full device instances.
                        var roles=nodes.Where(n=>n.Internal).Select(n=>{
                            var col=System.Text.RegularExpressions.Regex.Match(n.Id,@"&COL([0-9A-F]{2})\\");
                            var usage=n.Enabled ? KeyboardUsage.Inspect(n.Id) : "unknown";
                            return usage+":"+(col.Success ? "COL"+col.Groups[1].Value : "HID");
                        });
                        Report("roles "+String.Join(" ",roles));
                    }
                    Report((nodes.Where(n=>n.Internal).Select(n=>n.Group).Distinct().Count()+" "+
                        nodes.Where(n=>!n.Internal).Select(n=>n.Group).Distinct().Count()+" setup "+names).TrimEnd());
                    return 0;
                } catch (Exception) { return 1; }
            }
#endif
            int pid;
            if ((args.Length!=2 && args.Length!=3) || !Int32.TryParse(args[1],out pid)
                || !Console.IsInputRedirected || !Console.IsOutputRedirected) return 2;
#if QDECK_KMDF_LAB
            if (args[0]!="--lab") return 2;
#else
            // The supervisor owns the UI heartbeat. Only the independent
            // worker opens a filter context, and releases on loss of either peer.
            if (args[0]=="--auto" || args[0]=="--filter") {
                if (args[0]=="--auto" && args.Length!=3) return 2;
                if (args.Length==3 && (args[2].Length!=64 || !args[2].All(Uri.IsHexDigit))) return 2;
                using(var lease=new System.Threading.Mutex(false,BoardFilter.SessionLock)) {
                    try { if(!lease.WaitOne(0)) { Report("filter_busy"); return 2; } }
                    catch(System.Threading.AbandonedMutexException) {}
                    try {
                        if (!BoardFilter.Installed()) { Report("unsupported"); return 2; }
                        return GuardSupervisor.Run(args,pid);
                    } finally {lease.ReleaseMutex();}
                }
            }
            if (!originalMode && args[0]!="--compare" && args[0]!="--qdeck" && args[0]!="--verify" && args[0]!="--filter-worker" && args[0]!="--auto-worker") return 2;
            if (args[0]=="--auto-worker" && args.Length!=3) return 2;
            if (args[0].EndsWith("-worker") && !BoardFilter.Installed()) return 2;
#endif
            if (args.Length==3 && (args[2].Length!=64 || !args[2].All(Uri.IsHexDigit))) return 2;
            var guard = new KeyboardGuard { selected=args.Length==3 ? args[2] : null, useFilter=args[0]=="--filter-worker" || args[0]=="--auto-worker", automatic=args[0]=="--auto-worker", verifyOnly=args[0]=="--verify" };
#if QDECK_PS2
            if(originalMode) {
                guard.useFilter=guard.oem=true;
                guard.automatic=args[0]=="--oem-auto";
#if QDECK_PS2_LAB
                guard.experiment=Environment.GetEnvironmentVariable("QDECK_KEYBOARD_BENCH");
#endif
            }
#endif
            if(guard.useFilter) {
                guard.workerId=Process.GetCurrentProcess().Id;
                guard.Trace("start","state="+(guard.automatic ? "standby" : "waiting"));
            }
            try
            {
                if (args[0]=="--lab" || args[0]=="--qdeck")
                {
                    guard.lab=new LabSession();
                    guard.lab.WatchExternal(Keyboards.Scan());
                }
                if (guard.useFilter)
                {
                    guard.filterWatch=new LabSession();
                    if (!guard.automatic) guard.filterWatch.WatchExternal(Keyboards.Scan());
                }
                guard.parent=Process.GetProcessById(pid);
                guard.CreateHandle(new CreateParams { Parent=new IntPtr(-3) });
                guard.Listen(true);
                guard.confirmation.Reset(F8Confirmation.F8Down());
                if (args[0]=="--compare") {
                    guard.probe=new F8Probe(Keyboards.Scan(),guard.selected,guard.Foreground,
                        ()=>guard.elapsed.ElapsedMilliseconds);
                    if (!guard.Foreground() || !guard.probe.Start()) throw new InvalidOperationException();
                }
                new System.Threading.Thread(delegate() {
                    try {
                        if (guard.Heartbeat==null) Console.ReadLine();
                        else while (true) {
                            string line=Console.ReadLine();
                            if(guard.Heartbeat.Beat(line)) continue;
                            guard.Cause(KeyboardDiagnostics.StopReason(line) ?? guard.Heartbeat.PulseFailure);
                            break;
                        }
                    }
                    catch (System.IO.IOException) { guard.Cause("pipe_error"); }
                    finally { guard.stop=true; }
                }) { IsBackground=true }.Start();
                using (var timer=new Timer { Interval=125 })
                {
                    timer.Tick+=guard.Poll;
                    guard.elapsed.Restart();
                    timer.Start();
                    Report(guard.automatic ? "standby" : "waiting");
                    Application.Run();
                }
            }
            catch { guard.reason="failed"; }
            finally
            {
                if (guard.probe!=null) {
                    guard.probe.Dispose();
                    if (guard.reason!="failed") {
                        Report("stats:"+guard.probe.Stats.Summary());
                        guard.reason="compared";
                    }
                }
                if (guard.lab!=null) {
                    guard.lab.Dispose();
                    if (!guard.lab.ReleaseConfirmed) guard.reason="unconfirmed";
                }
                try {
                    if (guard.filter!=null) {
                        long uiAge=guard.filterWatch.PulseAge;
                        guard.filter.Dispose();
                        guard.Released(guard.filter.ClearObserved,"",uiAge);
                        if (!guard.filter.ClearObserved) guard.reason="unconfirmed";
                        else if (guard.reason=="restored") guard.reason="filter_stopped";
                    }
                }
                catch { guard.reason="unconfirmed"; }
#if QDECK_PS2
                guard.ReleaseOriginal();
#endif
                if (guard.filterWatch!=null) guard.filterWatch.Dispose();
                Report(guard.reason);
                if(guard.useFilter) {
                    guard.Trace("end","cause="+(guard.stopCause ?? guard.reason)+" status="+guard.reason);
                    KeyboardDiagnostics.Flush();
                }
                if (guard.Handle!=IntPtr.Zero) guard.DestroyHandle();
            }
            if (guard.reason=="unconfirmed") return 3;
            if (guard.filter!=null && guard.reason=="filter_verify")
                return guard.filter.Diagnostic==0 ? 36 : guard.filter.Diagnostic;
            return 0;
        }
    }
}
