// Interactive local bench only. Uses the same helper and UI heartbeat protocol
// as QDeck. Requires a live external F8 and a physical internal A at each checkpoint.
using System;
using System.Diagnostics;
using System.Linq;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;
using QDeck.Sampling;

internal class Ps2Bench : Form
{
    [DllImport("kernel32.dll")] static extern long GetTickCount64();
    static long Now { get {return GetTickCount64();} }
    [StructLayout(LayoutKind.Sequential)]
    struct Device { public ushort Page,Usage; public uint Flags; public IntPtr Target; }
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
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr hwnd,int show);
    readonly Label title=new Label(), detail=new Label(), progress=new Label();
    readonly Label stop=new Label {TextAlign=ContentAlignment.MiddleCenter,BackColor=Color.AliceBlue,ForeColor=Color.RoyalBlue,Cursor=Cursors.Hand};
    readonly Timer timer=new Timer {Interval=100};
    string inside,token,mode="start";
    int step;
    Process child;
    long limit,beat,began;
    bool fault,peer,clear,exiting,removed;
    static void Log(string s) {Console.WriteLine(Now+" "+s);Console.Out.Flush();}
    void Prompt(string text,string hint,int ms=60000)
    {
        progress.Text="QDeck    /    原厂键盘安全测试                             "+(step==0 ? "准备" : Math.Min(step,3)+" / 3");
        title.Text=text;
        detail.Text=hint;
        limit=Now+ms;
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
    void Launch()
    {
        mode="launch";clear=fault=peer=false;
        var args=(step==0 ? "--verify " : "--oem-auto ")+Process.GetCurrentProcess().Id+
            (step==0 ? "" : " "+token);
        var info=new ProcessStartInfo(System.IO.Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"QDeck.Keyboard.exe"),args) {
            UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true
        };
        info.EnvironmentVariables["QDECK_KEYBOARD_BENCH"]=step==1 ? "guard" : step==2 ? "stall" : "";
        var p=Process.Start(info);
        child=p;beat=0;
        p.OutputDataReceived+=(s,e)=>{
            try {BeginInvoke((Action)(()=>{if(child==p) Status(e.Data);}));}
            catch(InvalidOperationException) { }
        };
        p.BeginOutputReadLine();
        Prompt("正在检查连接","请保持窗口在前台，松开所有按键。",6500);
        Log("launch "+step);
    }
    void EndInput()
    {
        try { if(child!=null)child.StandardInput.Close(); } catch(Exception) {}
    }
    void Abort(string why)
    {
        if(exiting)return;
        exiting=true;
        Log("stop "+why);
        EndInput();
        Prompt("测试已停止","已请求解除屏蔽。请检查内置输入。若无法输入，请用外接键盘保存工作并重启。",16000);
        stop.Text="关闭";
    }
    void AskA()
    {
        mode="a";
        Prompt(step==1 ? "守护进程已退出，轻按内置 A" :
               step==2 ? "守护进程已接手，轻按内置 A" :
               step==3 ? "接收器已拔出，轻按内置 A" : "已解除屏蔽，轻按内置 A",
               step==3 ? "先验证内置输入，再把接收器插回原口。" : "轻按并松开一次，验证恢复后将继续。");
    }
    bool Present()
    {
        var nodes=Keyboards.Scan();
        return nodes.Any(n=>Keyboards.Accepts(nodes,n.Id,token));
    }
    void Status(string line)
    {
        if(line!=null && line.StartsWith("keyboard:")) {
            if(step==0 && line.Length==73)token=line.Substring(9);
            return;
        }
        if(line!="renewed") Log(step+" "+(line??"eof"));
        if(exiting)return;
        switch(line) {
            case "waiting": mode="verify";Prompt("轻按并松开外接 F8","识别外接键盘。三轮测试只需验证一次。",19500);return;
            case "verified":
                if(token==null) { Abort("missing link");return; }
                break;
            case "standby":
                if(mode=="locked" && step==3 && clear) {
                    if(Present()) {Abort("unplug not verified");return;}
                    removed=true; AskA();return;
                }
                if(mode=="launch") {
                    mode="ready";
                    Prompt(step==1 ? "强制结束守护进程" : step==2 ? "模拟工作进程卡死" : "拔插接收器",
                           "在外接键盘上轻按一次字母 X开始本轮。\n"+(step==3 ?
                           "看到拔出提示后，请拔下键盘接收器，暂时不要插回。" :
                           "屏蔽约 1 秒后自动测试。请等待恢复提示，再按内置 A。"));
                }
                return;
            case "renewed": case "arming":return;
            case "locked":
                if(mode!="ready" && mode!="replug"){Abort("unexpected activation");return;}
                began=Now;mode="locked";clear=false;
                if(step==3 && removed) {
                    step=4;
                    Prompt("重插后已再次屏蔽","正在验证关联输入。1 秒后自动解除。",4000);
                } else if(step==3)
                    Prompt("现在拔出键盘接收器","请拔出键盘接收器，保留鼠标接收器。看到提示后再按内置 A。",18000);
                else Prompt(step==1 ? "内置已屏蔽 · 即将结束守护进程" : "内置已屏蔽 · 即将暂停工作进程",
                    "无需操作，请等到提示后再轻按内置 A。",5200);
                return;
            case "bench-guard-killed":case "bench-worker-stall":fault=true;return;
            case "bench-peer-restored":peer=true;return;
            case "bench-clear":clear=true;return;
            case "restored":
                if(!clear || (step==1 && (!fault || peer)) || (step==2 && (!fault || !peer)) ||
                   (step!=1 && step!=2 && step!=4)) {Abort("unverified");return;}
                break;
            default:Abort(line??"unexpected end");return;
        }
        EndInput();
        var old=child;child=null;
        if(!old.WaitForExit(1100)) {old.Dispose();Abort("worker teardown");return;}
        old.Dispose();
        if(step==0){step=1;Launch();}else AskA();
    }
    void Check()
    {
        if(Now>=limit) {if(exiting)Close();else Abort("timeout");return;}
        if(exiting)return;
        if(step==4 && mode=="locked" && Now-began>=1100) {
            mode="finishing"; EndInput();
        }
        if(child!=null && step>0 && mode!="finishing" && !child.HasExited && Now-beat>=175) {
            beat=Now;
            try {child.StandardInput.WriteLine(beat);child.StandardInput.Flush();}
            catch(Exception) { } // Process may have sent its final result.
        }
    }
    protected override void WndProc(ref Message m)
    {
        if(!exiting && m.Msg==0xff && (mode=="a" || mode=="start") && ActiveForm==this) {
            Key k;
            uint size=(uint)Marshal.SizeOf(typeof(Key));
            if(GetRawInputData(m.LParam,0x10000003,out k,ref size,(uint)(8+2*IntPtr.Size))==size &&
                k.Type==1 && k.Code==0x41 && k.Message==0x101 && Id(k.Device)==inside) {
                Log("internal A up step="+step);
                if(step==0) Launch();
                else if(step<=2) {step++;Launch();}
                else if(step==3) {
                    mode="replug";
                    Prompt("将接收器插回原口","等待 2 秒，再用外接键盘轻按几次字母 X。\n检测到关联输入后会短暂屏蔽并自动恢复。");
                } else {
                    exiting=true;
                    Prompt("三轮均通过，内置键盘已恢复","进程退出、卡死恢复、接收器断开和重连均已验证。",6000);
                    stop.Text="关闭";Log("complete");
                }
            }
        }
        base.WndProc(ref m);
    }
    Ps2Bench()
    {
        Text="QDeck · 原厂键盘安全测试";
        BackColor=Color.White;ForeColor=Color.FromArgb(24,43,73);
        StartPosition=FormStartPosition.CenterScreen;
        Font=new Font("Microsoft YaHei UI",11);
        ClientSize=new Size(610,266);
        FormBorderStyle=FormBorderStyle.FixedDialog;MaximizeBox=MinimizeBox=false;
        progress.SetBounds(22,18,565,33);progress.ForeColor=Color.RoyalBlue;
        title.SetBounds(21,63,570,47);title.Font=new Font(Font.FontFamily,15,FontStyle.Bold);
        detail.SetBounds(22,119,565,79);stop.SetBounds(405,205,180,42);
        stop.Text="停止并恢复";stop.Click+=(s,e)=>{if(exiting)Close();else Abort("manual");};
        Controls.AddRange(new Control[]{progress,title,detail,stop});
        inside=Keyboards.Scan().Single(n=>n.Internal && KeyboardUsage.Inspect(n.Id)=="typing").Id;
        Shown+=(s,e)=>{
            var dev=new Device {Page=1,Usage=6,Target=Handle};
            if(!RegisterRawInputDevices(new[]{dev},1,Marshal.SizeOf(dev))){Close();return;}
            Prompt("请先轻按并松开内置 A","请保持窗口在前台，按提示逐步操作。第三轮需要拔插键盘接收器。\n切出窗口会提前结束。",180000);
            if(!IsWindowVisible(Handle))ShowWindowAsync(Handle,5);
            Activate();timer.Tick+=(a,b)=>Check();timer.Start();
        };
        Deactivate+=(s,e)=>{if(step>0)Abort("focus lost");};
        FormClosing+=(s,e)=>{timer.Stop();EndInput();};
    }
    [STAThread] static void Main()
    {
        Application.EnableVisualStyles();
        using(var f=new Ps2Bench())Application.Run(f);
    }
}
