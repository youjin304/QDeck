using System;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Principal;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace QDeck.Sampling
{
    internal sealed class KeyboardSetup : Form
    {
        static readonly KeyboardMachine machine=new KeyboardMachine();
        static readonly KeyboardInstall setup=new KeyboardInstall(machine);
        static bool English=CultureInfo.CurrentUICulture.TwoLetterISOLanguageName!="zh";
        static string T(string zh,string en) {return English ? en : zh;}
        readonly Label status=new Label(), detail=new Label();
        readonly Button install=new Button(), local=new Button(), remove=new Button(), close=new Button();
        bool working;
        string approved;

        internal KeyboardSetup()
        {
            Text=T("QDeck · 键盘驱动管理","QDeck · Keyboard driver");
            Font=new Font("Microsoft YaHei UI",10);
            AutoScaleMode=AutoScaleMode.Dpi;
            AutoScaleDimensions=new SizeF(96,96);
            ClientSize=new Size(578,442);
            FormBorderStyle=FormBorderStyle.FixedDialog;
            StartPosition=FormStartPosition.CenterScreen;
            MaximizeBox=MinimizeBox=false;
            BackColor=Color.White;
            Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            var title=new Label {Text=T("内置键盘过滤驱动","Built-in keyboard filter"),Font=new Font(Font.FontFamily,15,FontStyle.Bold)};
            title.SetBounds(24,20,528,41);
            status.SetBounds(25,68,528,86);
            status.ForeColor=Color.FromArgb(40,76,167);
            var warning=new Label { ForeColor=Color.FromArgb(154,48,28),
                Text=T("反作弊兼容风险：FACEIT 明确拦截 Interception 键盘驱动。退出 QDeck 后驱动仍可能加载。常玩受反作弊保护的游戏，建议不安装。",
                    "Anti-cheat risk: FACEIT blocks this keyboard driver. Exiting QDeck does not unload it. If you play protected games, skip installation.") };
            warning.SetBounds(25,155,528,76);
            detail.SetBounds(25,235,528,132);
            detail.Text=T("Interception 1.0.1 · 实验功能，仅供非商业使用。\n安装只作用于内置打字接口。Windows 可能拒绝加载此旧签名驱动。请保留外接键盘和屏幕键盘等恢复途径，不要关闭系统安全保护。\n\n安装或解除挂载后，请自行重启，再打开 QDeck 完成检查。",
                "Interception 1.0.1 · Experimental, non-commercial use only.\nOnly the internal typing interface is targeted. Windows may reject this legacy driver. Keep an external keyboard available and leave system security enabled.\n\nRestart Windows, then reopen QDeck to finish checks or removal.");
            install.Text=T("在线下载安装","Download");
            local.Text=T("选择本地 ZIP","Local ZIP");
            remove.Text=T("卸载驱动","Remove");
            close.Text=T("关闭","Close");
            int x=24;
            foreach(Button b in new[]{install,local,remove,close}) {
                b.SetBounds(x,382,125,37);
                b.FlatStyle=FlatStyle.System;
                x+=135;
            }
            Controls.AddRange(new Control[]{title,status,warning,detail,install,local,remove,close});
            CancelButton=close;
            close.Click+=(s,e)=>Close();
            install.Click+=(s,e)=>Begin(null);
            local.Click+=(s,e)=>{
                using(var picker=new OpenFileDialog {Filter="Interception.zip|*.zip",RestoreDirectory=true}) {
                    if(picker.ShowDialog(this)==DialogResult.OK) Begin(picker.FileName);
                }
            };
            remove.Click+=(s,e)=>{
                if(ConfirmRemoval()) Run(()=>setup.Remove() ? T("已卸载并清理。","Removed.") : Restart());
            };
            FormClosing+=(s,e)=>e.Cancel=working;
            Shown+=(s,e)=>RefreshState();
        }

        static string Restart()
        {
            return T("请重启 Windows，再打开 QDeck 完成检查或清理。","Restart Windows and reopen QDeck to finish.");
        }

        static bool ConfirmRemoval()
        {
            return MessageBox.Show(T("解除内置键盘过滤并卸载本组件？不会停止正在运行的驱动。若提示重启，重启后请再次打开 QDeck 完成清理。",
                "Detach the internal filter and remove this component? If a restart is required, reopen QDeck afterwards."),"QDeck",
                MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)==DialogResult.Yes;
        }

        void RefreshState()
        {
            install.Enabled=local.Enabled=remove.Enabled=false;
            try {
                var state=machine.Load();
                if(state!=null) {
                    remove.Enabled=true;
                    status.Text=state.Phase=="active" ? T("已由 QDeck 安装 · 仅限内置打字接口","Installed by QDeck · Internal typing interface only") :
                        (state.Phase=="restart" || state.Phase=="removing" ? Restart() :
                         T("检测到安装中断，请尝试卸载。","Interrupted setup. Choose Remove to recover."));
                } else if(BoardFilter.Installed()) {
                    status.Text=T("检测到外部管理的驱动。为保护现有配置，QDeck 不会接管或卸载。",
                        "An externally managed driver is present. QDeck will not take ownership or remove it.");
                } else {
                    approved=machine.Target();
                    install.Enabled=local.Enabled=true;
                    status.Text=T("未安装 · 已识别一个内置打字接口及外接键盘。\n支持从 GitHub 下载或选择官方 Interception.zip。",
                        "Not installed · One internal typing interface and an external keyboard detected. Use GitHub or the official Interception.zip.");
                }
            } catch(Exception ex) {
                status.Text=T("已停止操作。"+ex.Message,"Unavailable. Check for existing filters and connect an external typing keyboard. No changes made.");
            }
        }

        static string VerifyExternal()
        {
            string path=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"QDeck.Keyboard.exe");
            var start=new ProcessStartInfo(path,"--verify "+Process.GetCurrentProcess().Id) {
                UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardInput=true
            };
            using(var helper=Process.Start(start)) {
                // The foreground-only guard reports an identity and a final verdict, never a key log.
                var output=helper.StandardOutput.ReadToEndAsync();
                if(!helper.WaitForExit(22500) || !output.Wait(500)) {
                    helper.StandardInput.Close();
                    throw new TimeoutException();
                }
                var lines=output.Result.Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries);
                if(helper.ExitCode==0 && lines.Length==3 && lines[0]=="waiting" && lines[2]=="verified" &&
                    lines[1].StartsWith("keyboard:") && lines[1].Length==73 &&
                    lines[1].Substring(9).All(Uri.IsHexDigit)) return lines[1].Substring(9);
                throw new InvalidOperationException(T("未验证外接 F8，没有安装驱动。","External F8 not verified. Nothing installed."));
            }
        }

        void Begin(string file)
        {
            if(MessageBox.Show(this,T("确认用于非商业用途，并安装 Interception 键盘驱动？\n\nFACEIT 已禁止此驱动。部分游戏可能无法启动，恢复兼容性可能需要卸载驱动并重启。\n\n仅挂载到检测到的内置打字接口。若驱动无法加载，内置键盘可能暂时不可用。请先确认外接键盘能输入。安装后需要重启。",
                "Confirm non-commercial use and install the Interception keyboard driver?\n\nFACEIT blocks this driver. Some games may require removal and a restart.\n\nA load failure could disable internal input. Verify that the external keyboard works first. Restart required."),
                "QDeck",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
            Run(()=>{
                byte[] sys=KeyboardPackage.Acquire(file);
                Invoke((Action)(()=>{Activate();status.Text=T("保持此窗口在前台，20 秒内在外接键盘上按下并松开 F8。","Keep this window active. Tap F8 on the external keyboard within 20 seconds.");}));
                machine.Proof=VerifyExternal();
                try {setup.Install(approved,sys);}
                finally {machine.Proof=null;}
                return Restart();
            });
        }

        async void Run(Func<string> action)
        {
            working=true;
            install.Enabled=local.Enabled=remove.Enabled=close.Enabled=false;
            status.Text=T("正在检查文件、签名和设备状态…","Checking package, signature and devices…");
            try {
                string result=await Task.Run(action);
                MessageBox.Show(this,result,"QDeck");
            } catch(Exception ex) {
                MessageBox.Show(this,T("操作未完成。请检查驱动状态。如下载失败，可选择官方 1.0.1 压缩包。\n","Operation incomplete. Check status or use the official 1.0.1 ZIP.\n")+ex.Message,
                    "QDeck",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            } finally {
                working=false;
                close.Enabled=true;
                RefreshState();
            }
        }

        [STAThread]
        static int Main(string[] args)
        {
            var mode=args.Length==0 ? "--manage" : args.Length==1 ? args[0] : "";
            try {
                if(mode=="--status" && Console.IsOutputRedirected) {
                    var boards=Keyboards.Scan();
                    Console.WriteLine("record="+(machine.Load()==null ? "none" : machine.Load().Phase)+
                        " scoped="+BoardFilter.Installed()+" externalTyping="+boards.Count(n=>!n.Internal && KeyboardUsage.Inspect(n.Id)=="typing")+
                        " internalTyping="+boards.Count(n=>n.Internal && KeyboardUsage.Inspect(n.Id)=="typing"));
                    return 0;
                }
                if(mode!="--manage" && mode!="--remove" && mode!="--recover") return 2;
                if(mode!="--manage" && machine.Load()==null) return 0;
                if(!new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator)) {
                    if(mode=="--recover") return 5;
                    using(var child=Process.Start(new ProcessStartInfo(Application.ExecutablePath,mode) {
                        UseShellExecute=true,Verb="runas",WorkingDirectory=Environment.SystemDirectory
                    })) { child.WaitForExit();return child.ExitCode; }
                }
                using(var gate=new Mutex(false,BoardFilter.SessionLock)) {
                    try {
                        if(!gate.WaitOne(0)) throw new InvalidOperationException(T("请先关闭自动屏蔽并恢复内置键盘。","Stop filtering and restore internal input first."));
                    } catch(AbandonedMutexException) {}
                    try {
                        if(Process.GetProcessesByName("QDeck.Keyboard").Any(p=>p.Threads.Count>1))
                            throw new InvalidOperationException(T("检测到键盘会话，请先关闭。","Close the active keyboard session first."));
                        if(mode=="--remove") {
                            if(!ConfirmRemoval()) return 2;
                            return setup.Remove() ? 0 : 3010;
                        }
                        if(mode=="--recover") return setup.Recover();
                        Application.EnableVisualStyles();
                        Application.Run(new KeyboardSetup());
                        var state=machine.Load();
                        return state!=null && (state.Phase=="restart" || state.Phase=="removing") ? 3010 : 0;
                    } finally {gate.ReleaseMutex();}
                }
            } catch(Exception ex) {
                if(mode=="--manage" || mode=="--remove")
                    MessageBox.Show(ex.Message,"QDeck",MessageBoxButtons.OK,MessageBoxIcon.Warning);
                return 1;
            }
        }
    }
}
