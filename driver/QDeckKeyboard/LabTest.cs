using System;
using System.Collections.Generic;
namespace QDeck.Sampling
{
    internal static class LabTest
    {
        static void Check(bool ok) { if (!ok) throw new Exception("lab policy failed"); }
        static void Main()
        {
            var a=new KeyboardNode {Internal=true,Enabled=true,Group=@"ACPI\ABC\1",Id=@"HID\A"};
            var b=new KeyboardNode {Internal=true,Enabled=true,Group=a.Group,Id=@"HID\B"};
            var usb=new KeyboardNode {Enabled=true,Id=@"HID\USB",Group=@"USB\PORT_A"};
            using (var proof=new ExternalWatch(usb))
            using (var other=new ExternalWatch(new KeyboardNode {Enabled=true,Id=@"HID\OTHER",Group=@"USB\B"})) {
                Check(proof.Matches(usb));
                other.Invalidate();
                Check(proof.Matches(usb));
                Check(!proof.Matches(a));
                usb.Group=@"USB\PORT_B";
                Check(!proof.Matches(usb));
                usb.Group=@"USB\PORT_A";
                proof.Invalidate(); // removal and replug between scans, same ID and group
                Check(!proof.Matches(usb) && proof.Changed);
                using (var next=new ExternalWatch(usb)) Check(next.Matches(usb));
            }
            var nodes=new List<KeyboardNode>{usb,b,a};
            Check(LabSession.Targets(nodes,usb.Id,x=>"typing")[0]==a.Id);
            Check(LabSession.Targets(nodes,a.Id,x=>"typing")==null);
            Check(LabSession.Targets(nodes,"unknown",x=>"typing")==null);
            var keys=new HashSet<int>{0xe2,0x4c,0xe0};
            Check(KeyboardUsage.Classify(keys)=="special");
            keys.Add(4);
            Check(KeyboardUsage.Classify(keys)=="unknown");
            for (int k=0;k<=255;k++) keys.Add(k);
            Check(KeyboardUsage.Classify(keys)=="typing");
            var only=LabSession.Targets(nodes,usb.Id,x=>x==a.Id ? "special" : "typing");
            Check(only.Length==1 && only[0]==b.Id);
            Check(LabSession.Targets(nodes,usb.Id,x=>"special")==null);
            Check(LabSession.Targets(nodes,usb.Id,x=>x==a.Id ? "unknown" : "typing")==null);
            usb.Enabled=false;
            Check(LabSession.Targets(nodes,usb.Id,x=>"typing")==null);
            usb.Enabled=true;
            b.Group=@"ACPI\OTHER\2";
            Check(LabSession.Targets(nodes,usb.Id,x=>"typing")==null);
            b.Group=a.Group;
            b.Id=a.Id;
            Check(LabSession.Targets(nodes,usb.Id,x=>"typing")==null);
            nodes.Remove(b);
            Check(LabSession.Targets(nodes,usb.Id,x=>"typing").Length==1);
            a.Group=@"USB\OTHER";
            Check(LabSession.Targets(nodes,usb.Id,x=>"typing")==null);
            Check(!LabSession.Fresh(1000,-1));
            Check(!LabSession.Fresh(1000,1001));
            Check(LabSession.Fresh(1000,251));
            Check(!LabSession.Fresh(1000,250));
            Check(LabSession.NextPulse(1000,-1,1000));
            Check(LabSession.NextPulse(1000,251,999));
            Check(!LabSession.NextPulse(1000,250,1000));
            Check(!LabSession.NextPulse(1000,990,990));
            Check(!LabSession.NextPulse(1000,990,989));
            Check(!LabSession.NextPulse(1000,990,1001));
            Check(!LabSession.NextPulse(1000,-1,250));
            var handles = new[] {new System.IO.MemoryStream(),new System.IO.MemoryStream(),new System.IO.MemoryStream()};
            int attempts=0;
            Check(!LabSession.ReleaseAll(handles,h=>{
                attempts++;
                if (attempts==1) throw new System.IO.IOException();
                return attempts!=2;
            }));
            Check(attempts==3 && !handles[0].CanRead && !handles[1].CanRead && !handles[2].CanRead);
            Check(LabSession.ReleaseAll(new[]{new System.IO.MemoryStream()}, h=>true));
            // Read-only integration smoke test. No driver or keyboard handles opened.
            foreach (var node in Keyboards.Scan()) {
                if (node.Internal || !node.Enabled) continue;
                using (var watch=new ExternalWatch(node)) Check(watch.Register());
            }
        }
    }
}
