using System;
using System.Collections.Generic;
using QDeck.Sampling;

internal static class KeyboardSmoke
{
    static void Check(bool ok)
    {
        if (!ok) throw new Exception("keyboard simulation failure");
    }

    sealed class TestApi : IKeyboardFilterApi
    {
        public string[] Slots;
        public ushort[] Masks=new ushort[21];
        public int Next, Discarded, Writes;
        public bool Closed, FailClear, ZeroRead;
        public bool Open() { return !Closed; }
        public string Identify(int slot) { return Slots[slot]; }
        public int Error { get; set; }
        public ushort Mask(int slot) { return ZeroRead ? (ushort)0 : Masks[slot]; }
        public void Set(Func<int,bool> select,ushort mask)
        {
            for(int i=1;i<=20;++i) {
                if (!select(i)) continue;
                Check(i==2 && (mask==1 || mask==0));
                if (!FailClear || mask!=0) Masks[i]=mask;
                Writes++;
            }
        }
        public int Poll() { int n=Next; Next=0; return n; }
        public bool Discard(int slot) { Check(slot==2); Discarded++; return true; }
        public void Dispose() { Closed=true; }
    }

    static void CheckFiltering(List<KeyboardNode> nodes,string[] slots)
    {
        Func<string,string> usage=id=>id==nodes[1].Id ? "typing" : "special";
        string externalHardware=slots[8];
        slots=(string[])slots.Clone();
        slots[8]=slots[5]=null;
        foreach (var node in nodes) node.FilterAttached=node==nodes[1];
        var api=new TestApi { Slots=(string[])slots.Clone() };
        var filter=new KeyboardFilter(api,usage);
        using(filter) {
            Check(filter.Start(nodes,()=>true,nodes[2].Id));
            Check(api.Writes==1 && api.Mask(2)==1 && filter.Valid(nodes));
            api.Next=2;
            Check(filter.Drain() && api.Discarded==1);
            foreach(int other in new[]{5,8,11}) {
                api.Next=other;
                Check(!filter.Drain() && api.Discarded==1);
            }
            Check(!filter.Valid(nodes.GetRange(0,2)));
            api.Slots[2]=slots[8];
            api.Next=2;
            Check(!filter.Valid(nodes) && !filter.Drain() && api.Discarded==1);
            api.Slots[2]=slots[2];
        }
        Check(api.Writes==2 && api.Mask(2)==0 && api.Closed && filter.ClearObserved);
        api=new TestApi { Slots=(string[])slots.Clone(), ZeroRead=true };
        using (filter=new KeyboardFilter(api,usage)) {
            Check(filter.Start(nodes,()=>true,nodes[2].Id) && filter.AwaitingInput);
            Check(filter.Drain() && filter.AwaitingInput);
            api.Next=8;
            Check(!filter.Drain() && filter.AwaitingInput && api.Discarded==0);
            api.Next=2;
            Check(filter.Drain() && !filter.AwaitingInput && api.Discarded==1 && filter.Valid(nodes));
            api.Slots[2]=slots[8];
            Check(!filter.Valid(nodes));
        }
        Check(api.Closed && api.Masks[2]==0);
        api=new TestApi { Slots=(string[])slots.Clone(), ZeroRead=true, Error=1 };
        using (filter=new KeyboardFilter(api,usage)) {
            Check(!filter.Start(nodes,()=>true,nodes[2].Id) && !filter.AwaitingInput);
            Check(filter.Diagnostic==0x30001 && filter.Failure=="filter_verify");
        }
        Check(api.Closed && api.Masks[2]==0);
        api=new TestApi { Slots=(string[])slots.Clone() };
        using (filter=new KeyboardFilter(api,usage)) {
            for(int round=0;round<4;round++) {
                Check(filter.Start(nodes,()=>true,nodes[2].Id) && api.Mask(2)==1);
                Check(filter.Release() && api.Mask(2)==0 && !api.Closed);
            }
        }
        Check(api.Closed && api.Writes==8);
        foreach (bool? state in new bool?[]{true,null}) {
            api=new TestApi { Slots=(string[])slots.Clone() };
            nodes[2].FilterAttached=state;
            using (filter=new KeyboardFilter(api,usage))
                Check(!filter.Start(nodes,()=>true,nodes[2].Id) && api.Writes==0);
            nodes[2].FilterAttached=false;
        }
        for (int i=1;i<=10;i++) {
            api=new TestApi { Slots=(string[])slots.Clone() };
            using (filter=new KeyboardFilter(api,usage)) {
                Check(filter.Start(nodes,()=>true,nodes[2].Id));
                api.Slots[i]=externalHardware;
                Check(!filter.Valid(nodes));
                api.Next=i;
                Check(!filter.Drain() && api.Discarded==0);
            }
            Check(api.Closed && api.Masks[2]==0);
        }
        api=new TestApi { Slots=(string[])slots.Clone() };
        api.Slots[8]=externalHardware;
        using(filter=new KeyboardFilter(api,usage))
            Check(!filter.Start(nodes,()=>true,nodes[2].Id) && api.Writes==0);
        foreach(string reason in new[]{"busy","unknown","special","duplicate","timeout","lost","unclear"}) {
            api=new TestApi { Slots=(string[])slots.Clone() };
            if (reason=="busy") api.Masks[8]=1;
            if (reason=="duplicate") api.Slots[7]=slots[2];
            if (reason=="unclear") api.FailClear=true;
            filter=new KeyboardFilter(api,id=>reason=="unknown" || reason=="special" ? reason : usage(id));
            int checks=0;
            using(filter) {
                bool started=filter.Start(nodes,()=>reason!="timeout" && (reason!="lost" || ++checks<=2),nodes[2].Id);
                Check(started==(reason=="unclear"));
                string expected=reason=="busy" ? "filter_busy" : reason=="timeout" ? "cancelled" :
                    reason=="lost" ? "filter_verify" : reason=="unclear" ? null : "filter_map";
                Check(filter.Failure==expected);
            }
            Check(api.Closed && filter.ClearObserved==(reason!="unclear"));
            Check(api.Writes==(reason=="lost" || reason=="unclear" ? 2 : 0));
        }
    }

    static void CheckConfirmation()
    {
        var proof=new F8Confirmation();
        IntPtr a=new IntPtr(1), b=new IntPtr(2);
        proof.Reset(true); // Key already down at registration
        proof.Observe("A",a,true,true,0);
        proof.Observe("A",a,false,true,50);
        Check(proof.Take(true,100)==null);
        proof.Observe("A",a,true,true,125);
        Check(proof.Take(true,135)==null);
        proof.Observe("A",a,false,true,150);
        Check(proof.Take(true,200)=="A" && proof.Take(true,201)==null);
        Action<Action> reject=delegate(Action scenario) {
            proof.Reset(false);
            scenario();
            Check(proof.Take(true,700)==null);
            proof.Observe("B",b,true,true,3000);
            proof.Observe("B",b,false,true,3050);
            Check(proof.Take(true,3100)=="B");
        };
        Action press=()=>proof.Observe("A",a,true,true,500);
        Action release=()=>proof.Observe("A",a,false,true,600);
        reject(()=>{ proof.Observe("A",a,true,false,500); release(); });
        reject(()=>{ press(); press(); release(); });
        reject(()=>{ press(); proof.Observe("B",b,true,true,550); release(); });
        reject(()=>{ press(); Check(proof.Take(false,550)==null); release(); });
        reject(()=>{ press(); proof.Observe("B",a,false,true,600); });
        reject(()=>{ press(); proof.Observe("A",b,false,true,600); });
        reject(()=>{ press(); proof.Observe("A",IntPtr.Zero,false,true,600); });
        reject(()=>{ press(); proof.Observe("A",a,false,false,600); });
        reject(()=>{ press(); release(); Check(proof.Take(false,650)==null); });
        press(); release();
        Check(proof.Take(true,1350)==null); // No delayed verification
        press();
        proof.Observe("A",a,false,true,2600);
        Check(proof.Take(true,2700)==null);
    }

    static void Main()
    {
        CheckConfirmation();
        Func<int, bool> released = key => false;
        Func<string> noScan = () => { throw new Exception("Unexpected keyboard scan"); };
        foreach (int held in new[] { 65, 16, 17, 18, 91, 92 })
            Check(PeripheralShortcuts.Resolve("toggle_internal_keyboard", 65, key => key == held, noScan) == "wait");
        Check(PeripheralShortcuts.Resolve("toggle_touchpad", 65, released, noScan) == "touchpad");
        Check(PeripheralShortcuts.Resolve("clean_keyboard", 65, released, noScan) == "unavailable");
        Check(PeripheralShortcuts.Resolve("invalid", 65, released, noScan) == "unavailable");
        foreach (string mode in new[] { "setup", "filter", "unsupported", "yes", "qdeck", "oem" }) {
            string snapshot = "1 1 " + mode + " external";
            Check(PeripheralShortcuts.Resolve("identify_keyboard", 65, released, () => snapshot) == "verify " + snapshot);
            Check(PeripheralShortcuts.Resolve("toggle_internal_keyboard", 65, released, () => snapshot)
                == (mode == "qdeck" || mode == "filter" || mode == "oem" ? "arm " : "unavailable ") + snapshot);
        }
        // F8-only replay. A low-level callback may precede its own Raw Input.
        var timing=new F8Stats();
        timing.Hook(1,0);
        timing.Raw(1,1,F8Stats.Internal,true);
        timing.Raw(2,15,F8Stats.Internal,false);
        timing.Hook(3,60);
        timing.Raw(3,61,F8Stats.External,true);
        timing.Hook(4,85);
        timing.Raw(4,86,F8Stats.External,true);
        timing.Hook(5,187);
        timing.Raw(5,188,F8Stats.Internal,true);
        Check(timing.Summary()=="2:2:1:1:2");
        var ambiguous=new F8Stats();
        ambiguous.Raw(1,1,F8Stats.Internal,true);
        ambiguous.Hook(1,2);
        ambiguous.Hook(1,2);
        ambiguous.Raw(1,3,F8Stats.External,true);
        Check(ambiguous.Summary()=="1:1:0:0:2");
        string[] board = { @"ACPI\CBKB0001\1" };
        string[] usb = { @"USB\VID_A&MI_00\1", @"USB\VID_A\1" };
        var first = Keyboards.Identify(@"HID\CBKB0001&COL01\1", board, 255, 1, 1);
        var second = Keyboards.Identify(@"HID\CBKB0001&COL02\1", board, 255, 1, 1);
        var external = Keyboards.Identify(@"HID\VID_A\1", usb, 0, 3, 1);
        var media = Keyboards.Identify(@"HID\VID_A&COL02\1", usb, 0, 3, 1);
        Check(Keyboards.Identify(@"ROOT\VIRTUAL\1", board, 255, 1, 1)==null);
        Check(Keyboards.Identify(@"HID\UNKNOWN\1", usb, -1, 1, 1)==null);
        Check(Keyboards.Identify(@"HID\VID_A\1", usb, 0, 3, 0)==null);
        Check(Keyboards.Identify(@"HID\BT\1", new[]{@"BTHLEDEVICE\A"},0,3,1)!=null);
        var nodes = new List<KeyboardNode>{first,second,external,media};
        first.HardwareId=BoardFilter.PrimaryId(@"HID\VEN_CBKB&DEV_0001&Col01"+"\0HID_DEVICE");
        second.HardwareId=@"HID\CBKB0001&COL02";
        external.HardwareId=@"HID\VID_A";
        string link=Keyboards.Identity(new[]{external,media});
        Check(Keyboards.Accepts(nodes,external.Id,link));
        Check(Keyboards.Accepts(nodes,media.Id,link));
        Check(!Keyboards.Accepts(nodes,first.Id,link));
        Check(link==Keyboards.Identity(new[]{media,external}));
        Check(!Keyboards.Accepts(nodes,external.Id,Keyboards.Identity(new[]{external})));
        Check(BoardFilter.Matches(nodes));
        Check(!BoardFilter.Matches(new List<KeyboardNode>{first,second}));
        Check(Keyboards.Summary(nodes,true)==(BoardFilter.Installed() ? "1 1 filter" : "1 1 setup"));
        var slots=new string[11];
        slots[5]=first.HardwareId;
        slots[8]=external.HardwareId;
        Check(BoardFilter.Map(nodes,i=>slots[i])==null);
        slots[2]=second.HardwareId;
        Check(KeyboardTiming.Fresh(749,0) && !KeyboardTiming.Fresh(750,0));
        Check(!KeyboardTiming.Fresh(5,-1) && !KeyboardTiming.Fresh(5,8));
        CheckFiltering(nodes,slots);
        var map=BoardFilter.Map(nodes,i=>slots[i]);
        Check(map.Count==2 && map.ContainsKey(5) && !map.ContainsKey(8));
        Check(BoardFilter.SameMap(map,BoardFilter.Map(nodes,i=>slots[i])));
        Check(!BoardFilter.SameMap(map,null));
        slots[5]=null;
        slots[4]=first.HardwareId;
        Check(!BoardFilter.SameMap(map,BoardFilter.Map(nodes,i=>slots[i])));
        slots[4]=null;
        slots[5]=first.HardwareId;
        int reads=0;
        bool cleared=false;
        Check(!KeyboardFilter.ClearAndCheck(map.Keys,()=>cleared=true,i=>{
            Check(cleared); reads++; return (ushort)(i==2 ? 1 : 0);
        }));
        Check(reads==2);
        Check(KeyboardFilter.ClearAndCheck(map.Keys,()=>{},i=>0));
        Check(!BoardFilter.ReviewedFile(typeof(KeyboardSmoke).Assembly.Location,"wrong"));
        slots[10]=first.HardwareId;
        Check(BoardFilter.Map(nodes,i=>slots[i])==null);
        var other=Keyboards.Identify(@"HID\ABC0001\1",new[]{@"ACPI\ABC0001\2"},255,1,1);
        other.HardwareId=@"HID\ABC0001";
        Check(!BoardFilter.Matches(new List<KeyboardNode>{first,other,external}));
        var single=new List<KeyboardNode>{other,external};
        Check(BoardFilter.Map(single,i=>i==7 ? other.HardwareId : null)[7]==other.HardwareId);
        other.HardwareId=external.HardwareId;
        Check(!BoardFilter.Matches(single));
        other.HardwareId=null;
        Check(!BoardFilter.Matches(single));
        first.CanDisable = true;
        Check(!Keyboards.Ready(nodes));
        second.CanDisable = true;
        Check(Keyboards.Summary(nodes)=="1 1 yes");
        var states = new Dictionary<string,int>();
        foreach (var n in nodes) states[n.Id]=1;
        Func<string,int> read = id=>states[id];
        Func<string,bool,bool> change = (id,on)=>{
            Check(id==first.Id || id==second.Id);
            states[id]=on?1:0;
            return true;
        };
        var lease = new KeyboardLease();
        Check(!lease.Acquire(nodes,first.Id,change,read));
        Check(!lease.Acquire(nodes,"other",change,read));
        Check(!lease.Acquire(nodes,external.Id,(id,on)=>id!=second.Id && change(id,on),read));
        Check(states[first.Id]==0 && states[second.Id]==1);
        Check(lease.Restore(change,read));
        Check(lease.Acquire(nodes,external.Id,change,read));
        Check(states[first.Id]==0 && states[second.Id]==0 && states[external.Id]==1);
        states[media.Id]=-1;
        Check(!lease.LostExternal(read));
        states[external.Id]=-1;
        Check(lease.LostExternal(read));
        Check(!lease.Restore((id,on)=>false,read));
        Check(lease.Restore(change,read));
        Check(states[first.Id]==1 && states[second.Id]==1);
        first.Enabled=false;
        Check(!Keyboards.Ready(nodes));
    }
}
