using System;
using System.IO;
using System.Linq;
using System.Text;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.ServiceProcess;
using Microsoft.Win32;

namespace QDeck.Sampling
{
    internal sealed class KeyboardMachine : IKeyboardMachine
    {
        const string SystemKey=@"SYSTEM\CurrentControlSet\";
        const string Services=SystemKey+@"Services\";
        const string Service=Services+"keyboard";
        const string Image=@"\SystemRoot\System32\drivers\keyboard.sys";
        const string Devices=SystemKey+@"Enum\";
        const string Upper="UpperFilters";
        const string KeyClass="{4D36E96B-E325-11CE-BFC1-08002BE10318}";
        const string MouseClass="{4D36E96F-E325-11CE-BFC1-08002BE10318}";
        static readonly string FilePath=Path.Combine(Environment.SystemDirectory,@"drivers\keyboard.sys");
        static readonly RegistryKey Root=Registry.LocalMachine;

        static void Require(bool ok,string why="设备或服务状态变化，已停止操作。")
        {
            if(!ok) throw new InvalidOperationException(why);
        }

        static bool Exists(string path)
        {
            using(var key=Root.OpenSubKey(path)) return key!=null;
        }

        public Installation Load()
        {
            using(var key=Root.OpenSubKey(BoardFilter.Journal)) {
                if(key==null) return null;
                var fields=key.GetValue("Transaction") as string[];
                Require(fields!=null && fields.Length==3,"驱动记录异常，已停止操作。");
                return new Installation(fields[0],fields[1],fields[2]);
            }
        }

        public bool SameBoot { get {return Exists(BoardFilter.Journal+@"\ThisBoot");} }

        public void Save(Installation state,bool markBoot)
        {
            var before=Load();
            Require(before==null ? state.Phase=="staging" : before.Token==state.Token && before.Id==state.Id);
            using(var key=Root.CreateSubKey(BoardFilter.Journal)) {
                if(markBoot) using(key.CreateSubKey("ThisBoot",RegistryKeyPermissionCheck.ReadWriteSubTree,
                    RegistryOptions.Volatile)) {}
                key.SetValue("Transaction",new[]{state.Id,state.Token,state.Phase},RegistryValueKind.MultiString);
                key.Flush();
            }
            Require(Load().Phase==state.Phase && (!markBoot || SameBoot));
        }

        public void Forget()
        {
            using(var key=Root.OpenSubKey(BoardFilter.Journal,true)) {
                key.DeleteSubKey("ThisBoot",false);
                key.DeleteValue("FileId",false);
                key.DeleteValue("Transaction",false);
                key.Flush();
            }
            Root.DeleteSubKey(BoardFilter.Journal,false);
        }

        static string[] Filters(string path,string name)
        {
            using(var key=Root.OpenSubKey(path)) {
                Require(key!=null);
                var value=key.GetValue(name);
                Require(value==null || value is string[]);
                return (string[])value;
            }
        }

        static bool Only(string[] filters,string service)
        {
            return filters!=null && filters.Length==1 &&
                String.Equals(filters[0],service,StringComparison.OrdinalIgnoreCase);
        }

        static bool Plain(string guid,string name)
        {
            var path=SystemKey+@"Control\Class\"+guid;
            return Only(Filters(path,Upper),name) && Filters(path,"LowerFilters")==null;
        }

        // Include disconnected keyboard instances before creating or deleting the service.
        internal static void CheckReferences(string except)
        {
            Require(Plain(KeyClass,"kbdclass") && Plain(MouseClass,"mouclass"),
                "检测到其他键盘或鼠标类过滤器。请保留现有配置。");
            foreach(string id in Keyboards.InstanceIds(KeyClass,false)) {
                if(String.Equals(except,id,StringComparison.OrdinalIgnoreCase)) continue;
                foreach(string property in new[]{Upper,"LowerFilters"}) {
                    var list=Filters(Devices+id,property);
                    Require(list==null || !list.Contains("keyboard",StringComparer.OrdinalIgnoreCase),
                        "其他设备仍在使用此驱动。");
                }
            }
        }

        internal string Proof {get;set;}
        string InspectTarget()
        {
            var nodes=Keyboards.Scan();
            if(Proof!=null) Require(nodes.Any(n=>!n.Internal && Keyboards.Accepts(nodes,n.Id,Proof) &&
                KeyboardUsage.Inspect(n.Id)=="typing"),"已验证的外接键盘已断开或发生变化。");
            string id=KeyboardInstall.Select(nodes,KeyboardUsage.Inspect);
            Require(id!=null,"请接入可打字的外接键盘。需唯一识别内置 HID 打字接口，且外接设备未挂载过滤。");
            Require(Filters(Devices+id,Upper)==null && Filters(Devices+id,"LowerFilters")==null,
                "内置接口已有其他过滤器。");
            CheckReferences(null);
            return id;
        }

        public string Target()
        {
            Require(Environment.Is64BitProcess && !Exists(Service) && !Exists(Services+"mouse") &&
                !File.Exists(FilePath) && !BoardFilter.Endpoint(),"已有第三方驱动或残留文件，无法安全接管。");
            Require(BoardFilter.LibraryReady(),"缺少匹配的 QDeck 键盘组件，请重新下载完整包。");
            return InspectTarget();
        }

        static string Staged(Installation state)
        {
            return Path.Combine(Path.GetDirectoryName(FilePath),"QDeck-"+state.Token+".sys");
        }

        [StructLayout(LayoutKind.Sequential)]
        struct FileIdentity {
            public uint attributes,c1,c2,a1,a2,w1,w2,volume,sizeHigh,sizeLow,links,high,low;
        }
        [DllImport("kernel32.dll",SetLastError=true)]
        static extern bool GetFileInformationByHandle(Microsoft.Win32.SafeHandles.SafeFileHandle handle,out FileIdentity info);

        static string Identity(FileStream file)
        {
            FileIdentity info;
            Require(GetFileInformationByHandle(file.SafeFileHandle,out info) && info.links==1 &&
                (info.attributes & 0x400)==0 && (info.low!=0 || info.high!=0));
            return info.volume.ToString("X8")+info.high.ToString("X8")+info.low.ToString("X8");
        }

        static bool OwnedFile(string path)
        {
            if((File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0) return false;
            using(var file=File.OpenRead(path))
            using(var key=Root.OpenSubKey(BoardFilter.Journal))
                return Identity(file)==(string)key.GetValue("FileId");
        }

        public void Copy(byte[] data)
        {
            string path=Staged(Load());
            using(var output=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                using(var key=Root.OpenSubKey(BoardFilter.Journal,true)) {
                    key.SetValue("FileId",Identity(output));
                    key.Flush();
                }
                output.Write(data,0,data.Length);
                output.Flush(true);
            }
            Require(OwnedFile(path) && KeyboardPackage.Trusted(path),"签名或摘要校验失败。请保留 Windows 安全设置。");
        }

        static string Label(Installation state) {return "QDeck Keyboard ("+state.Token+")";}

        static bool Owned(Installation state)
        {
            using(var k=Root.OpenSubKey(Service)) {
                return k!=null && (string)k.GetValue("DisplayName")==Label(state) &&
                    String.Equals(k.GetValue("ImagePath") as string,Image,StringComparison.OrdinalIgnoreCase) &&
                    (int)k.GetValue("Type",0)==1 && (int)k.GetValue("Start",-1)==3;
            }
        }

        [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
        static extern IntPtr OpenSCManagerW(string host,string db,uint access);
        [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
        static extern IntPtr CreateServiceW(IntPtr scm,string name,string label,uint access,uint type,
            uint start,uint error,string path,string group,IntPtr tag,string deps,string user,string password);
        [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
        static extern IntPtr OpenServiceW(IntPtr scm,string name,uint access);
        [DllImport("advapi32.dll",SetLastError=true)]
        static extern bool DeleteService(IntPtr handle);
        [DllImport("advapi32.dll")]
        static extern bool CloseServiceHandle(IntPtr handle);

        static IntPtr CheckHandle(IntPtr handle)
        {
            if(handle==IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error());
            return handle;
        }

        public void Register(Installation state)
        {
            File.Move(Staged(state),FilePath);
            using(var file=File.OpenRead(FilePath)) {
                Require(OwnedFile(FilePath) && KeyboardPackage.Trusted(FilePath),"签名或摘要校验失败。请保留 Windows 安全设置。");
                var scm=CheckHandle(OpenSCManagerW(null,null,3));
                try {
                    var driver=CheckHandle(CreateServiceW(scm,"keyboard",Label(state),4,1,3,1,
                        Image,null,IntPtr.Zero,null,null,null));
                    CloseServiceHandle(driver);
                } finally {CloseServiceHandle(scm);}
                Require(Owned(state));
            }
        }

        [DllImport("cfgmgr32.dll",ExactSpelling=true)]
        static extern uint CM_Set_DevNode_Registry_PropertyW(uint node,uint key,byte[] data,uint length,uint flags);

        static void Change(string id,bool attach)
        {
            uint node;
            Require(Keyboards.CM_Locate_DevNodeW(out node,id,attach?0u:1u)==0);
            var current=Filters(Devices+id,Upper);
            Require(attach ? current==null : Only(current,"keyboard"));
            byte[] data=attach ? Encoding.Unicode.GetBytes("keyboard\0\0") : null;
            uint status=CM_Set_DevNode_Registry_PropertyW(node,0x12,data,data==null ? 0 : (uint)data.Length,0);
            Require(status==0,"Windows 拒绝变更设备属性，CM "+status);
            current=Filters(Devices+id,Upper);
            Require(attach ? Only(current,"keyboard") : current==null);
        }

        public void Attach(Installation state)
        {
            Require(Proof!=null && Owned(state) && state.Id==InspectTarget() && !Exists(Services+"mouse") &&
                BoardFilter.ReviewedFile(FilePath,BoardFilter.DriverHash));
            Change(state.Id,true);
        }

        public bool Healthy(Installation state)
        {
            if(!Owned(state) || !Exists(Devices+state.Id) || !Only(Filters(Devices+state.Id,Upper),"keyboard") ||
                !BoardFilter.ReviewedFile(FilePath,BoardFilter.DriverHash) || !BoardFilter.Endpoint()) return false;
            var nodes=Keyboards.Scan();
            return nodes.Any(n=>n.Internal && n.Enabled && n.Id==state.Id && n.FilterAttached==true) &&
                nodes.Where(n=>n.Id!=state.Id).All(n=>n.FilterAttached==false);
        }

        public void Detach(Installation state)
        {
            if(!Exists(Devices+state.Id)) return;
            var filters=Filters(Devices+state.Id,Upper);
            if(filters==null) return;
            Require(Only(filters,"keyboard") && Owned(state),"配置已由其他软件更改，保留现状。");
            Change(state.Id,false);
        }

        public bool Clean(Installation state)
        {
            var staged=Staged(state);
            if(File.Exists(staged)) {
                Require(OwnedFile(staged));
                File.Delete(staged);
                return true; // Atomic move never completed, no service was created.
            }
            if(state.Phase=="staging") return true;
            CheckReferences(null);
            if(File.Exists(FilePath)) Require(OwnedFile(FilePath) && BoardFilter.ReviewedFile(FilePath,BoardFilter.DriverHash),
                "驱动文件已变化，未删除。");
            if(Exists(Service)) {
                Require(Owned(state),"服务并非此安装创建，未删除。");
                using(var service=new ServiceController("keyboard")) {
                    if(service.Status!=ServiceControllerStatus.Stopped || BoardFilter.Endpoint()) return false;
                }
                var scm=CheckHandle(OpenSCManagerW(null,null,1));
                try {
                    var driver=CheckHandle(OpenServiceW(scm,"keyboard",0x10000));
                    try {
                        Require(Owned(state));
                        if(!DeleteService(driver)) throw new Win32Exception(Marshal.GetLastWin32Error());
                    } finally {CloseServiceHandle(driver);}
                } finally {CloseServiceHandle(scm);}
                if(Exists(Service)) return false;
            }
            if(BoardFilter.Endpoint()) return false;
            if(File.Exists(FilePath)) {
                Require(!Exists(Service) && OwnedFile(FilePath));
                File.Delete(FilePath);
            }
            return !File.Exists(FilePath);
        }
    }
}
