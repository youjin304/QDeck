// Standalone local diagnostic. Never bundled with QDeck. No persistent setting,
// device re-open or automatic retry of the enable command. All processes keep
// their original handles open. A fully wedged miniport can still require restart.
using System;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Diagnostics;
using System.Threading;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Drawing;
using System.Windows.Forms;
using Microsoft.Win32.SafeHandles;
using QDeck.Sampling;

internal static class Ps2ShortTest
{
    [DllImport("kernel32.dll")] internal static extern long GetTickCount64();
    static long Now { get {return GetTickCount64();} }
    static MemoryMappedViewAccessor state;
    const int Stage=64, Ready=68, Start=72, Pulse=80, Release=88, Verified=92, GuardResult=96;
    const int Waiting=0, Preparing=1, Rehearse=2, Armed=3, Active=4, Finished=5;
    static int Phase { get {return state.ReadInt32(Stage);} set {state.Write(Stage,value);} }
    static void Check(bool ok,string reason) {if(!ok) throw new InvalidOperationException(reason);}
    static Process guard;
    static long started;
    static string source,initialPath;
    static bool permit,attempted,confirmed,restored;
    static Ps2Protocol wire;
    static Guid handleScope;
    static bool isGuard;
    static void Log(string msg) {Console.WriteLine("{0} {1}",Now,msg);}

#if PS2_FIXTURE
    static Ps2Reports reports;
    static int fault;
#else
    [DllImport("hid.dll",SetLastError=true)]
    static extern byte HidD_SetFeature(SafeFileHandle handle,[In] byte[] request,int length);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool DeviceIoControl(SafeFileHandle handle,uint code,IntPtr input,int length,
        [In,Out] byte[] output,int capacity,out int count,IntPtr async);
    static SafeFileHandle file;
    static void Inventory(string id)
    {
        var nodes=Keyboards.Scan();
        Check(Keyboards.InspectPs2Stack(nodes)==Keyboards.Ps2Stack.NoInterceptionDetected,"Unexpected keyboard stack");
        var typing=nodes.Single(n=>n.Internal && n.Enabled && KeyboardUsage.Inspect(n.Id)=="typing");
        var external=id==null ? null : nodes.Single(n=>!n.Internal && n.Enabled && n.Id==id);
        // F8 and alphabetic input may be delivered by sibling HID collections.
        // Require fresh raw F8 and a typing collection on the very same parent.
        var parts=typing.Id.Split('\\');
        Check(parts[1].EndsWith("&COL02") && initialPath.ToUpperInvariant().Contains(
            "#"+parts[1].Substring(0,parts[1].Length-6)+"&COL05#") &&
            nodes.Where(n=>n.Internal).All(n=>n.Enabled && n.Group==typing.Group) &&
            nodes.Any(n=>!n.Internal && n.Enabled && (external==null || (!String.IsNullOrEmpty(external.Group) && external.Group==n.Group)) &&
                KeyboardUsage.Inspect(n.Id)=="typing"),"Keyboard inventory changed");
    }
#endif

    static void Open(string expected,Action action)
    {
#if PS2_FIXTURE
        initialPath="fixture";
        reports=new Ps2Reports {Map=state,Journal=Process.GetCurrentProcess().MainModule.FileName};
        Bind(action);
#else
        Ps2Query.VerifyImage();
        initialPath=Ps2DescriptorCheck.FindControl();
        Check(expected==null || expected==initialPath,"Mismatched control");
        Inventory(null);
        Ps2DescriptorCheck.WithVerifiedControl(h=>{
            file=h;
            Bind(action);
        },initialPath);
#endif
    }
    static void Bind(Action action)
    {
        // A scope token for this one open handle only, never persisted or
        // transferred to another connection as proof of a device lifetime.
        handleScope=Guid.NewGuid();
        wire=new Ps2Protocol(()=>initialPath,()=>handleScope,Exchange);
        try {
            Check(wire.Observe()==Ps2State.Clear,"OEM state not clear or protocol mismatch");
            action();
        } finally {wire.Invalidate();handleScope=Guid.Empty;}
    }
    static Ps2Transfer Exchange(byte[] req)
    {
        int op=BitConverter.ToUInt16(req,3);
        if(op==0x1400 || op==0x1402) {
            if(req[7]!=0) {
                Check(!isGuard && permit && req[7]==1 && Fresh() &&
                    ((op==0x1400 && Phase==Active && Now-started<150) ||
                     (op==0x1402 && (Phase==Preparing || Phase==Armed))),"Consent expired");
            }
        } else Check(op==0x1000 || op==0x1101 || op==0x1301 || op==0x1401 || op==0x1403,"Unexpected operation");
#if PS2_FIXTURE
        var result=reports.Exchange(req);
        if(!isGuard && op==0x1400 && req[7]==1) {
            if(fault==1) Environment.Exit(42);
            if(fault==2) throw new IOException("Lost acknowledgement");
            if(fault==3) Thread.Sleep(3600);
            if(fault==4) guard.Kill();
        }
        return Ps2Reports.Transfer(result);
#else
        var reply=new byte[17];
        reply[0]=9;
        int count;
        if(file.IsClosed || file.IsInvalid || HidD_SetFeature(file,req,req.Length)==0 ||
           !DeviceIoControl(file,0xB0192,IntPtr.Zero,0,reply,reply.Length,out count,IntPtr.Zero) || count!=12)
            throw new IOException("Incomplete OEM exchange");
        return new Ps2Transfer(reply,count,true);
#endif
    }
    // The controller owns only the worker it launched. It keeps the operation
    // mutex and a third verified connection alive across the worker exit.
    const int Parked=104, Detected=112, ClearedAt=120, BlockRead=128, Disabled=132,
              ResetSelection=136, BeforeA=140, DuringA=144, ControllerPulse=152;
    static bool crashWorker,controller,guardRescuing,passed;
    static long Stamp {get {return Stopwatch.GetTimestamp();}}
    static double Ms(long from,long to) {return (to-from)*1000.0/Stopwatch.Frequency;}
    static void Park()
    {
        // Called only after the worker has observed a stable blocked state.
        // No pending device requests. If the controller goes away, resume
        // the original timer, without ever issuing another enable.
        if(!confirmed || Phase!=Active || guard.HasExited || state.ReadInt64(Parked)!=0 ||
           Now-state.ReadInt64(Pulse)>=200 || Now-state.ReadInt64(ControllerPulse)>=200) return;
        long t=Stamp;
        state.Write(Parked,t);
        while(Ms(t,Stamp)<350 && state.ReadInt32(Release)==0) Thread.Sleep(4);
        state.Write(Parked,-1L);
    }
    static void Supervise(string name)
    {
        controller=true;
        var setup=new ProcessStartInfo(Process.GetCurrentProcess().MainModule.FileName,"--crash-worker") {
            UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,
            RedirectStandardOutput=true,RedirectStandardError=true
        };
        long requested=0;
        state.Write(ControllerPulse,Now);
        using(var child=Process.Start(setup)) {
            // Retain the original child process handle, never look up a PID to terminate.
            Check(child.Handle!=IntPtr.Zero,"Child handle unavailable");
            child.StandardInput.WriteLine(name);
            child.StandardInput.WriteLine(initialPath);
            child.StandardInput.Close();
            bool announced=false;
            while(!child.WaitForExit(6)) {
                state.Write(ControllerPulse,Now);
                if(!announced && state.ReadInt32(Ready)==1) {
                    announced=true;
                    Log("three connections ready; awaiting local proof");
                }
                long parked=state.ReadInt64(Parked);
                if(requested==0 && parked>0 && Ms(parked,Stamp)<100 &&
                   Phase==Active && state.ReadInt32(Ready)==2 && state.ReadInt32(Release)==0 &&
                   Now-state.ReadInt64(Start)<1900 && Now-state.ReadInt64(Pulse)<180) {
                    requested=Stamp;
                    try {child.Kill();}
                    catch(Exception e) {Log("No forced exit: "+e.Message);break;}
                }
                if(requested!=0 && Ms(requested,Stamp)>1000) break;
            }
            if(!child.HasExited && !child.WaitForExit(3500)) {
                state.Write(Release,1);
                if(Phase==Active) Clear();
                throw new IOException("Worker exit unconfirmed");
            }
            if(requested==0 && Phase==Waiting) {
                Log("Cancelled before activation");
                return;
            }
            long limit=Now+1000;
            while(state.ReadInt32(GuardResult)==0 && Now<limit) Thread.Sleep(4);
            int result=state.ReadInt32(GuardResult);
            long detected=state.ReadInt64(Detected), cleared=state.ReadInt64(ClearedAt);
            bool fallback=result!=1 || wire.Observe()!=Ps2State.Clear;
            if(fallback) Clear();
            restored=wire.Observe()==Ps2State.Clear;
            bool read=state.ReadInt32(BlockRead)==1, off=state.ReadInt32(Disabled)==1,
                 reset=state.ReadInt32(ResetSelection)==1;
            passed=requested>0 && child.ExitCode==-1 && detected>=requested && cleared>=detected &&
                read && off && reset && restored && !fallback && state.ReadInt32(Verified)==0;
            Log("worker exit="+child.ExitCode+" forced="+(requested>0)+" deadDetected="+(detected>0));
            Log("guard observedBlocked="+read+" disabled="+off+" selectionReset="+reset+
                " guardResult="+result+" workerRestored="+state.ReadInt32(Verified));
            if(detected>=requested && requested>0 && cleared>=detected)
                Log(String.Format("killToDetectMs={0:F2} detectToClearMs={1:F2} killToClearMs={2:F2}",
                    Ms(requested,detected),Ms(detected,cleared),Ms(requested,cleared)));
            Log("fallback="+fallback+" finalClear="+restored+" crashRecovery="+passed);
            Phase=Finished;
#if !PS2_FIXTURE
            if(requested!=0 || !restored) {
                Application.EnableVisualStyles();
                using(var resultForm=new Panel()) Application.Run(resultForm);
            }
#endif
        }
    }

    static bool Clear()
    {
        for(int i=0;i<16;i++) {
            try {
                var value=wire.ReadForRecovery(initialPath,handleScope);
                if(value==Ps2State.TypingBlocked) {
                    if(guardRescuing) state.Write(BlockRead,1);
                    wire.Disable();
                    if(guardRescuing) state.Write(Disabled,1);
                    value=wire.ReadForRecovery(initialPath,handleScope);
                }
                if(value==Ps2State.TypingSelected) {
                    wire.ClearSelection();
                    if(guardRescuing) state.Write(ResetSelection,1);
                    value=wire.Observe();
                }
                if(value==Ps2State.Clear && wire.Observe()==Ps2State.Clear) return true;
                if(value==Ps2State.Other) return false;
            } catch(Exception) { /* Read again before deciding which step, if any, is still needed. */ }
            Thread.Sleep(Math.Min(200,10*(i+1)));
        }
        return false;
    }
    static bool Fresh()
    {
        return (!crashWorker || Now-state.ReadInt64(ControllerPulse)<250) &&
            !guard.HasExited && Now-state.ReadInt64(Pulse)<250 && state.ReadInt32(Release)==0 &&
            Now-proof<2000;
    }
    static long proof;
    static void Watch(Process owner)
    {
        long end=Now+240000, prep=0;
        state.Write(Pulse,Now);
        state.Write(Ready,1);
        for(;;) {
            long now=Now;
            bool dead=owner.HasExited;
            int phase=Phase;
            if(phase==Waiting && (dead || now>=end || state.ReadInt32(Release)!=0)) return;
            if(phase==Finished && state.ReadInt32(Verified)==1) {
                if(wire.Observe()==Ps2State.Clear) {state.Write(GuardResult,1);return;}
            }
            if(phase>=Preparing && prep==0) prep=now;
            if(phase>=Preparing && (dead || now>=end || phase==Finished ||
               (phase<Active && now-prep>=1800) ||
               (phase==Active && now-state.ReadInt64(Start)>=3070))) {
                if(dead) state.Write(Detected,Stamp);
                guardRescuing=dead;
                state.Write(Release,1);
                bool ok=Clear();
                if(ok) state.Write(ClearedAt,Stamp);
                state.Write(GuardResult,ok ? 1 : -1);
                return;
            }
            if(phase==Rehearse && state.ReadInt32(Ready)==1) {
                bool ok=wire.Observe()==Ps2State.TypingSelected && Clear();
                state.Write(Ready,ok ? 2 : -1);
                if(!ok) {state.Write(Release,1);Clear();return;}
            }
            state.Write(Pulse,Now);
            Thread.Sleep(6);
        }
    }
    static void Restore()
    {
        permit=false;
        bool ok=Clear();
        if(ok) state.Write(Verified,1);
        Phase=Finished;
        long ms=started==0 ? -1 : Now-started;
        Log("worker clear="+ok+" elapsedToClearMs="+ms);
        if(!guard.WaitForExit(4200)) Log("guard timed out");
        bool peer=state.ReadInt32(GuardResult)==1;
        restored=(ok || peer) && wire.Observe()==Ps2State.Clear;
        Log("guard clear="+peer+" final clear="+restored+" observedBlocked="+confirmed);
    }

    static void RunOnce()
    {
        Check(!attempted,"Already used");
        attempted=true;
        proof=Now;
#if !PS2_FIXTURE
        Inventory(source);
        Check(Ps2DescriptorCheck.FindControl()==initialPath,"Device changed");
#endif
        Check(Fresh() && state.ReadInt32(Ready)==1 && wire.Read()==Ps2State.Clear,"Initial conditions changed");
        Phase=Preparing;
        try {
            permit=true;
            wire.SelectTyping(); // gate still off
            Phase=Rehearse;
            while(state.ReadInt32(Ready)==1 && Now-proof<700 && !guard.HasExited) Thread.Sleep(5);
            Check(state.ReadInt32(Ready)==2 && Fresh(),"Backup could not clear selection");
            Log("guard cleared selection with gate off");
            Phase=Armed;
            Check(wire.Read()==Ps2State.Clear,"Backup readback failed");
            wire.SelectTyping();
            Check(wire.Read()==Ps2State.TypingSelected && Fresh(),"Selection not confirmed");
#if !PS2_FIXTURE
            Check(Panel.Eligible(),"Window or keys changed");
#endif
            started=Now;
            state.Write(Start,started);
            Phase=Active;
            wire.Enable();
            permit=false;
            confirmed=wire.Observe()==Ps2State.TypingBlocked;
            Check(confirmed,"Gate not confirmed");
        } catch {Restore();throw;}
    }
    static void Owner(string name)
    {
        var setup=new ProcessStartInfo(Process.GetCurrentProcess().MainModule.FileName,"--guard") {
            UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,
            RedirectStandardOutput=true,RedirectStandardError=true
        };
        using(guard=Process.Start(setup)) {
            guard.StandardInput.WriteLine(name);
            guard.StandardInput.WriteLine(Process.GetCurrentProcess().Id);
            guard.StandardInput.WriteLine(initialPath);
            guard.StandardInput.Close();
            long until=Now+6000;
            while(!guard.HasExited && state.ReadInt32(Ready)==0 && Now<until) Thread.Sleep(12);
            Check(!guard.HasExited && state.ReadInt32(Ready)==1,"No backup connection");
            Log("both connections clear; waiting for external F8");
#if PS2_FIXTURE
            RunOnce();
            while(Now-started<3000 && !guard.HasExited) {
                if(crashWorker && Now-started>=1200) Park();
                Thread.Sleep(5);
            }
            Restore();
#else
            Application.EnableVisualStyles();
            using(var form=new Panel()) Application.Run(form);
#endif
            if(Phase==Active) Restore();
            if(Phase==Waiting) {state.Write(Release,1);guard.WaitForExit(500);}
        }
    }

    [STAThread] static int Main(string[] args)
    {
        try {
            if(args.Length==1 && args[0]=="--crash-worker" && Console.IsInputRedirected && Console.IsOutputRedirected) {
                crashWorker=true;
                string name=Console.ReadLine();
                using(var m=MemoryMappedFile.OpenExisting(name))
                using(state=m.CreateViewAccessor()) {
                    Check(Phase==Waiting && Now-state.ReadInt64(ControllerPulse)<500,"Controller missing");
                    Open(Console.ReadLine(),()=>Owner(name));
                }
                return 3;
            }
            if(args.Length==1 && args[0]=="--guard" && Console.IsInputRedirected) {
                isGuard=true;
                string shared=Console.ReadLine();
                using(var p=Process.GetProcessById(int.Parse(Console.ReadLine())))
                using(var m=MemoryMappedFile.OpenExisting(shared))
                using(state=m.CreateViewAccessor()) {
                    Open(Console.ReadLine(),()=>Watch(p));
                }
                return 0;
            }
#if PS2_FIXTURE
            fault=int.Parse(args[0]);
            bool terminateTrial=fault==5;
#else
            if(args.Length!=1 || (args[0]!="--check" && args[0]!="--short" && args[0]!="--crash-trial") || !Console.IsOutputRedirected) return 2;
            bool terminateTrial=args[0]=="--crash-trial";
#endif
            using(var gate=new Mutex(false,@"Global\QDeck.Keyboard.Operation.5371")) {
                Check(gate.WaitOne(0),"Another keyboard operation is running");
                try {
                    string name=@"Local\QDeck.Ps2.Short."+Guid.NewGuid().ToString("N");
#if PS2_FIXTURE
                    if(args.Length>1) name=args[1];
                    using(var m=MemoryMappedFile.CreateOrOpen(name,256))
#else
                    using(var m=MemoryMappedFile.CreateNew(name,256))
#endif
                    using(state=m.CreateViewAccessor()) {
                        Open(null,()=>{
                            if(args[0]=="--check") Log("protocol=0102 gate=0 classes=0 rules=0 forward=0");
                            else if(terminateTrial) Supervise(name);
                            else Owner(name);
                        });
                        if(terminateTrial) return passed ? 0 : 3;
                        return args[0]=="--check" || (confirmed && restored) ? 0 : 3;
                    }
                } finally {gate.ReleaseMutex();}
            }
        } catch(Exception ex){Log(ex.Message);return 1;}
    }

#if !PS2_FIXTURE
    sealed class Panel : Form
    {
        [StructLayout(LayoutKind.Sequential)]
        struct Device { public ushort Page, Usage; public uint Flags; public IntPtr Target; }
        [StructLayout(LayoutKind.Sequential)]
        struct Key {
            public uint Type,Size;
            public IntPtr Device,Param;
            public ushort Scan,Flags,Reserved,Code;
            public uint Message,Extra;
        }
        [DllImport("user32.dll")] static extern bool RegisterRawInputDevices(Device[] list,uint count,int size);
        [DllImport("user32.dll")] static extern uint GetRawInputData(IntPtr raw,uint cmd,out Key data,ref uint size,uint header);
        [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern uint GetRawInputDeviceInfoW(IntPtr dev,uint cmd,StringBuilder path,ref uint size);
        [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
        [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr hwnd,int show);
        [DllImport("user32.dll")] static extern short GetAsyncKeyState(int vk);
        static IntPtr window;
        readonly F8Confirmation confirm=new F8Confirmation();
        readonly Label heading=new Label(), hint=new Label();
        readonly Button stop=new Button();
        readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer {Interval=12};
        long finish,expires;
        bool before,during,after,closing;
        string inside;
        public Panel()
        {
            Text="QDeck   ·   原厂键盘实测";
            Font=new Font("Microsoft YaHei UI",11);
            ClientSize=new Size(600,244);
            BackColor=Color.White; ForeColor=Color.FromArgb(22,40,68);
            FormBorderStyle=FormBorderStyle.FixedDialog; MaximizeBox=MinimizeBox=false;
            StartPosition=FormStartPosition.CenterScreen;
            heading.SetBounds(24,23,555,46);
            heading.Font=new Font(Font.FontFamily,15,FontStyle.Bold);
            hint.SetBounds(25,82,555,94);
            stop.SetBounds(412,183,158,42);
            heading.Text="准备好后，轻按外接键盘 F8";
            hint.Text="请先用内置键盘轻按 A，再用外接键盘轻按并松开 F8。\n屏蔽期间和恢复后，分别用内置键盘轻按几次 A。\n请勿长按。离开窗口会提前恢复。";
            stop.Text="取消测试";
            if(crashWorker) {
                heading.Text="异常恢复测试 · 请先用内置键盘轻按 A";
                hint.Text="再用外接键盘轻按并松开 F8。屏蔽后约 1.2 秒，测试进程会退出。\n请保持窗口在前台。看到恢复结果后，再用内置键盘轻按 A。\n不要长按。切出窗口会取消测试或提前恢复。";
            }
            if(controller) {
                before=state.ReadInt32(BeforeA)==1;
                during=state.ReadInt32(DuringA)==1;
                attempted=true;
                heading.Text=restored ? "已解除屏蔽，请用内置键盘轻按 A" : "未能确认解除，请检查内置输入";
                heading.ForeColor=restored ? Color.SeaGreen : Color.Firebrick;
                hint.Text=passed ? "工作进程已被强制结束。守护进程已独立恢复，备用连接复核通过。" :
                    restored ? "已读回清零，本轮未能单独确认守护进程恢复。" :
                    "请用外接键盘保存工作，必要时重启电脑。";
                stop.Text="关闭";
                finish=Now+45000;
            }
            stop.Click+=(s,e)=>{if(Phase==Active) End();else Close();};
            Controls.AddRange(new Control[]{heading,hint,stop});
            inside=Keyboards.Scan().Single(n=>n.Internal && KeyboardUsage.Inspect(n.Id)=="typing").Id;
            Shown+=(s,e)=>{
                window=Handle;
                var dev=new Device {Page=1,Usage=6,Flags=0x2000,Target=Handle};
                if(!RegisterRawInputDevices(new[]{dev},1,Marshal.SizeOf(dev))) {Close();return;}
                expires=Now+180000;
                confirm.Reset(F8Confirmation.F8Down());
                timer.Tick+=(a,b)=>Tick();
                timer.Start();
                if(!IsWindowVisible(Handle)) ShowWindowAsync(Handle,5);
                Activate();
            };
            Deactivate+=(s,e)=>{confirm.Reset(true);if(Phase==Active) End();};
            FormClosing+=(s,e)=>{if(Phase==Active)End();timer.Stop();};
            FormClosed+=(s,e)=>{timer.Dispose();Log("internal A before="+before+" during="+during+" after="+after);};
        }
        static string Id(IntPtr dev)
        {
            uint chars=1024;
            var path=new StringBuilder((int)chars);
            if(dev==IntPtr.Zero || GetRawInputDeviceInfoW(dev,0x20000007,path,ref chars)==uint.MaxValue) return null;
            string raw=path.ToString().ToUpperInvariant();
            int end=raw.LastIndexOf("#{",StringComparison.Ordinal);
            return end>4 ? raw.Substring(4,end-4).Replace('#','\\') : null;
        }
        internal static bool Eligible()
        {
            if(GetForegroundWindow()!=window || F8Confirmation.Modified()) return false;
            for(int k=8;k<255;k++) if((GetAsyncKeyState(k)&0x8000)!=0) return false;
            return true;
        }
        protected override void WndProc(ref Message m)
        {
            if(m.Msg==0xfe && state!=null && Phase==Active) End();
            if(m.Msg==0xff && GetForegroundWindow()==window) {
                Key k;
                uint size=(uint)Marshal.SizeOf(typeof(Key));
                if(GetRawInputData(m.LParam,0x10000003,out k,ref size,(uint)(8+2*IntPtr.Size))==size && k.Type==1) {
                    if(k.Code==0x77 && !attempted) {
                        confirm.Observe(Id(k.Device),k.Device,k.Message==0x100,
                            (k.Message==0x100 || k.Message==0x101) && !F8Confirmation.Modified(),Now);
                    }
                    if(k.Code==0x41 && k.Message==0x100 && Id(k.Device)==inside) {
                        if(Phase==Waiting) {before=true;state.Write(BeforeA,1);heading.Text="内置 A 正常，请轻按外接键盘 F8";}
                        else if(Phase==Active) {during=true;state.Write(DuringA,1);}
                        else if(restored) {
                            if(!after && controller) {
                                Log("post-exit internal A received");
                                finish=Now+3500;
                            }
                            after=true;heading.Text="已恢复，内置 A 输入正常";
                        }
                    }
                }
            }
            base.WndProc(ref m);
        }
        void End()
        {
            if(closing) return;
            closing=true;
            if(Phase==Active) Restore();
            finish=Now+18000;
            stop.Text="关闭";
            heading.ForeColor=restored ? Color.SeaGreen : Color.Firebrick;
            heading.Text=restored ? "已读回解除状态，请用内置键盘轻按 A" : "未能核实恢复状态";
            hint.Text=restored ? "两项原厂设置均已清零。请验证内置键盘能正常输入。" :
                "请用外接键盘检查输入。如内置键盘仍无法使用，请保存工作并重启。";
        }
        void Tick()
        {
            try {
                if(finish!=0) {if(Now>=finish)Close();return;}
                if(Phase==Active) {
                    long left=3000-(Now-started);
                    if(left<=0 || guard.HasExited || Now-state.ReadInt64(Pulse)>250 ||
                       GetForegroundWindow()!=window || state.ReadInt32(Release)!=0) {End();return;}
                    if(crashWorker) {
                        heading.Text="屏蔽中 · 即将结束工作进程";
                        if(Now-started>=1200) Park();
                    } else heading.Text="屏蔽中    "+(left/1000.0).ToString("F1")+" 秒";
                    return;
                }
                if(Now>=expires || guard.HasExited) {Close();return;}
                string id=confirm.Take(GetForegroundWindow()==window && !F8Confirmation.Modified(),Now);
                if(id==null || !Eligible())return;
                if(!before){heading.Text="请先用内置键盘轻按 A，再按外接 F8";return;}
                if(!Keyboards.Accepts(Keyboards.Scan(),id,null)) {heading.Text="请在外接键盘上按 F8";return;}
                source=id;
                RunOnce();
                stop.Text="立即恢复";
                hint.Text="现在请在内置键盘上轻按几次 A，不要长按。\n倒计时结束后再试一次。";
                if(crashWorker) hint.Text="请等待恢复窗口出现，然后用内置键盘轻按 A。";
                heading.ForeColor=Color.Firebrick;
            } catch(Exception e) {
                Log(e.Message);
                if(Phase==Active) End();
                if(!confirmed) {
                    heading.Text="已停止测试";
                    hint.Text=(!attempted || Phase==Waiting || restored) ? "没有确认屏蔽。请关闭窗口查看检查结果。" :
                        "未确认恢复。请用外接键盘检查输入，必要时保存工作并重启。";
                    stop.Text="关闭";finish=Now+15000;
                }
            }
        }
    }
#endif
}
