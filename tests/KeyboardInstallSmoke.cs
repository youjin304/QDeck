using System;
using System.IO;
using System.Collections.Generic;
using QDeck.Sampling;

internal static class KeyboardInstallSmoke
{
    static void Check(bool ok) { if(!ok) throw new Exception("keyboard setup test failed"); }
    class Fake : IKeyboardMachine
    {
        public const string Id=@"HID\NONVENDOR\1";
        public bool attach,file,service,live,conflict,healthy;
        public string fail,target=Id;
        public Installation record;
        public bool SameBoot {get; set;}
        public Installation Load() {return record==null ? null : new Installation(record.Id,record.Token,record.Phase);}
        public void Save(Installation state,bool boot) {
            if(boot) SameBoot=true;
            record=new Installation(state.Id,state.Token,state.Phase);
        }
        public void Forget(){Check(!file && !service && !attach);record=null;}
        public string Target(){return target;}
        public void Copy(byte[] data){if(fail=="copy") throw new IOException();file=true;}
        public void Register(Installation s){service=true;if(fail=="register")throw new IOException();}
        public void Attach(Installation s){Check(service && file);attach=true;if(fail=="attach") throw new IOException();}
        public void Detach(Installation s){if(conflict) throw new IOException();attach=false;}
        public bool Healthy(Installation s){return healthy;}
        public bool Clean(Installation s){
            Check(!attach);
            if(live) return false;
            service=file=false;return true;
        }
    }
    static void Selection()
    {
        var inside=new KeyboardNode {Internal=true,Enabled=true,Id=Fake.Id,HardwareId=@"HID\A",Group=@"ACPI\ANY",FilterAttached=false};
        var ext=new KeyboardNode {Enabled=true,Id=@"HID\OTHER\1",HardwareId=@"HID\B",Group=@"USB\OTHER",FilterAttached=false};
        var nodes=new List<KeyboardNode>{inside,ext};
        Check(KeyboardInstall.Select(nodes,x=>"typing")==inside.Id);
        Check(KeyboardInstall.Select(nodes,x=>x==ext.Id ? "unknown":"typing")==null);
        ext.FilterAttached=null;
        Check(KeyboardInstall.Select(nodes,x=>"typing")==null);
        ext.FilterAttached=false;
        var other=new KeyboardNode {Internal=true,Enabled=true,Id=@"HID\SPECIAL\2",HardwareId=@"HID\C",Group=inside.Group,FilterAttached=false};
        nodes.Add(other);
        Check(KeyboardInstall.Select(nodes,x=>"typing")==null);
        Check(KeyboardInstall.Select(nodes,x=>x==other.Id ? "special":"typing")==inside.Id);
        other.Group=@"ACPI\AMBIGUOUS";
        Check(KeyboardInstall.Select(nodes,x=>x==other.Id ? "special":"typing")==null);
    }
    static int Main(string[] args)
    {
        Selection();
        foreach(string fail in new[]{"copy","register","attach"}) {
            var m=new Fake{fail=fail};
            try {new KeyboardInstall(m).Install(Fake.Id,null);Check(false);} catch(IOException) {}
            Check(m.record==null && !m.file && !m.service && !m.attach);
        }
        foreach(string phase in new[]{"staging","copied","binding","removing"}) {
            var m=new Fake { file=phase!="staging",service=phase=="binding",attach=phase=="binding" };
            m.Save(new Installation(Fake.Id,Guid.NewGuid().ToString("N"),phase),true);
            new KeyboardInstall(m).Recover();
            Check(m.record==null);
        }
        var hw=new Fake();
        var setup=new KeyboardInstall(hw);
        try {setup.Install("changed",null);Check(false);} catch(InvalidOperationException) {}
        Check(hw.record==null);
        setup.Install(Fake.Id,null);
        setup.Recover(); Check(hw.record.Phase=="restart" && hw.attach);
        hw.SameBoot=false;
        setup.Recover(); Check(hw.record==null && !hw.attach);
        setup.Install(Fake.Id,null);
        hw.SameBoot=false;hw.healthy=hw.live=true;
        setup.Recover();Check(hw.record.Phase=="active" && hw.attach);
        hw.conflict=true;
        try {setup.Remove();Check(false);} catch(IOException) {}
        Check(hw.service && hw.file && hw.attach);
        hw.conflict=false;
        Check(!setup.Remove() && hw.file && hw.service && !hw.attach && hw.record.Phase=="removing");
        hw.live=false;setup.Recover();Check(setup.Remove() && hw.record==null);
        foreach (int length in new[]{0,389118,389119,389120}) {
            try { KeyboardPackage.Extract(new MemoryStream(new byte[length]));Check(false); }
            catch(InvalidDataException) {}
        }
        if(args.Length==1) {
            var data=KeyboardPackage.Acquire(args[0]=="--online" ? null : args[0]);
            Check(data.Length==18536);
            var path=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"signature-fixture.sys");
            using(var stream=new FileStream(path,FileMode.CreateNew,FileAccess.Write)) stream.Write(data,0,data.Length);
            try {Check(KeyboardPackage.Trusted(path));}
            finally {File.Delete(path);}
            var boards=Keyboards.Scan();
            var own=boards.Find(n=>n.Internal && n.FilterAttached==true);
            KeyboardMachine.CheckReferences(own==null ? null : own.Id);
            Console.WriteLine("Read-only PnP preflight passed");
            Console.WriteLine("Verified official ZIP, KBDNT61A64 bytes and Authenticode");
        }
        Console.WriteLine("PASS: selection, mutation failures, interruption, boot, conflict, uninstall, corrupt ZIP");
        return 0;
    }
}
