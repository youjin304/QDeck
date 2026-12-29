using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Threading;
using QDeck.Sampling;

// No Windows device libraries are linked. The simulated board outlives both peers.
internal static class Ps2Kb2HidSmoke
{
    const string Journal="recovery";
    const string Parent=@"ACPI\TEST0001\0";
    static readonly Guid Session=Guid.NewGuid();
    // The three offline processes share one synthetic stack, independently of
    // the session ID. Power tests provide their own changing lifetime below.
    static readonly Guid Stack=new Guid("fda18377-c184-4a25-b7b2-a26e23a215ad");
    static Ps2Protocol Replay(Func<byte[],byte[]> exchange)
    {
        return new Ps2Protocol(()=>Target,()=>Stack,request=>Ps2Reports.Transfer(exchange(request)));
    }

    static readonly KeyboardNode External=new KeyboardNode {
        Id=@"HID\GENERIC\3", Group=@"USB\GENERIC\1", Enabled=true, FilterAttached=false
    };
    static readonly List<KeyboardNode> Nodes=new List<KeyboardNode> {
        new KeyboardNode { Id=@"HID\TEST0001&COL01\0", Group=Parent, Internal=true, Enabled=true, FilterAttached=false },
        new KeyboardNode { Id=@"HID\TEST0001&COL02\1", Group=Parent, Internal=true, Enabled=true, FilterAttached=false },
        External
    };
    static readonly Ps2Binding Binding=new Ps2Binding {
        Service="Ps2Kb2Hid", Image=Ps2Binding.ReviewedImage, Parent=Parent,
        ControlId=@"HID\TEST0001&COL05\4", ControlCount=1, ControlEnabled=true,
        ControlCaps=new Ps2Layout.Caps { Page=0x78,Usage=1,FeatureBytes=17,Values=2,Indices=26 },
        ControlValues=new[]{
            new Ps2Layout.Value { Id=9,Page=0x79,Range=1,Width=8,Count=1,First=0,Last=9 },
            new Ps2Layout.Value { Id=10,Page=0x7a,Range=1,Width=8,Count=1,First=10,Last=25 }
        },
        Role=id=>id.Contains("&COL02") ? "typing" : "special"
    };
    static readonly string Target=Binding.Target(Nodes);
    static readonly string Link=Keyboards.Identity(new[]{External});

    static void Check(bool value,string label)
    {
        if (!value) throw new InvalidOperationException(label);
    }

    sealed class Board : IPs2State
    {
        public string Target { get; set; }
        public Guid Lifetime { get { return Stack; } }
        internal Ps2State Local=Ps2State.Clear;
        internal int Failures, Writes;
        internal bool LoseReply, IgnoreEnable;
        public Board() { Target=Ps2Kb2HidSmoke.Target; }
        public Ps2State Observe() { return Local; }
        public Ps2State ReadForRecovery(string target,Guid lifetime)
        {
            return Target==target && Lifetime==lifetime ? Local : Ps2State.Unknown;
        }
        public Ps2State Read() { return Local; }
        void Change(Ps2State before,Ps2State after)
        {
            Check(File.Exists(Journal) && Read()==before,"transition without record or wrong order");
            Writes++;
            Local=after;
        }
        public void SelectTyping() { Change(Ps2State.Clear,Ps2State.TypingSelected); }
        public void Enable()
        {
            if (IgnoreEnable) return;
            Change(Ps2State.TypingSelected,Ps2State.TypingBlocked);
            if (LoseReply) throw new IOException();
        }
        public void Disable()
        {
            if (Failures-->0) throw new IOException();
            Change(Ps2State.TypingBlocked,Ps2State.TypingSelected);
        }
        public void ClearSelection() { Change(Ps2State.TypingSelected,Ps2State.Clear); }
    }

    static void Layout()
    {
        var caps=Binding.ControlCaps;
        var values=Binding.ControlValues;
        Check(Target!=null && Ps2Layout.Matches(caps,new[]{values[1],values[0]}),"report order");
        Check(!Ps2Layout.Matches(caps,null) &&
              !Ps2Layout.Matches(caps,new[]{values[0],values[0]}),"missing or duplicate ID");
        Binding.ControlCaps.FeatureBytes=11;
        Check(Binding.Target(Nodes)==null,"wrong collection capacity");
        Binding.ControlCaps=caps;
        Binding.ControlCaps.Input=1;
        Check(Binding.Target(Nodes)==null,"unexpected input");
        Binding.ControlCaps=caps;
        for (int i=0;i<2;i++) {
            var field=values[i];
            values[i].Last++;
            Check(Binding.Target(Nodes)==null,"changed data indices");
            values[i]=field;
            values[i].Width=16;
            Check(Binding.Target(Nodes)==null,"changed field width");
            values[i]=field;
            values[i].Page++;
            Check(Binding.Target(Nodes)==null,"wrong usage page");
            values[i]=field;
            values[i].Alias=1;
            Check(Binding.Target(Nodes)==null,"alias");
            values[i]=field;
        }
        Check(Binding.Target(Nodes)==Target,"restored descriptor");
    }

    static void QueryOnly()
    {
        var packet=new byte[17];
        packet[0]=10;
        packet[1]=1;
        for (int op=0;op<=65535;op++) {
            packet[3]=(byte)op;
            packet[4]=(byte)(op>>8);
            Check(Ps2QueryPlan.Allowed(packet)==(op==0x1000 || op==0x1101 ||
                  op==0x1401 || op==0x1403),"query whitelist");
        }
        packet[3]=1;
        packet[4]=0x14;
        for (int i=5;i<packet.Length;i++) {
            packet[i]=1;
            Check(!Ps2QueryPlan.Allowed(packet),"no data allowed");
            packet[i]=0;
        }
        foreach (string mode in new[]{"ok","active","version","tag","short","race","consumed"}) {
            var slot=new Ps2Reports();
            if (mode=="active") { slot.Gate=slot.Classes=1; slot.Rules=1; }
            if (mode=="version") slot.Version=0x0101;
            int calls=0, version=0;
            var plan=new Ps2QueryPlan((request,reply)=>{
                Check(Ps2QueryPlan.Allowed(request) && reply[0]==9 && reply.Length==17,"fixed framing");
                calls++;
                if (mode=="race" && calls==5) slot.Gate=1;
                var bytes=slot.Exchange(request);
                if (mode=="consumed") bytes=slot.Consume();
                if (mode=="tag") bytes[2]^=1;
                Array.Copy(bytes,reply,bytes.Length);
                return mode=="short" ? 11 : bytes.Length;
            });
            string result=null;
            try { result=plan.Query(v=>version=v); } catch (InvalidDataException) { }
            Check(slot.Writes==0,"query never changes a setting");
            if (mode=="ok" || mode=="active") {
                Check(calls==7 && version==0x0102 && result.StartsWith(mode=="ok" ?
                      "rules=0 gate=0 classes=0x00" : "rules=1 gate=1 classes=0x01"),"stable query");
            } else Check(result==null && calls==(mode=="race" ? 7 : 1),"stop on unconfirmed query");
        }
    }

    // The real forced-exit check stops only between queries. Exercise the
    // driver's single cached reply at each mid-query boundary in memory.
    static void InterruptedQuery()
    {
        for (int step=1;step<=7;step++) {
            var slot=new Ps2Reports();
            int calls=0;
            byte[] pending=null;
            var peer=new Ps2QueryPlan((request,reply)=>{
                slot.Submit(request);
                if (++calls==step) {
                    pending=(byte[])request.Clone();
                    throw new EndOfStreamException();
                }
                var bytes=slot.Consume();
                Array.Copy(bytes,reply,bytes.Length);
                return bytes.Length;
            });
            try { peer.Query(v=>{}); }
            catch (EndOfStreamException) { }
            Check(pending!=null && slot.Reads==step-1,"interrupt after submit");

            // A fresh submission must replace the unread reply before GET.
            int reads=0;
            bool delayed=false;
            int injectAt=step==1 ? 2 : 1; // choose a different command
            var standby=new Ps2QueryPlan((request,reply)=>{
                slot.Submit(request);
                reads++;
                if (delayed && reads==injectAt) slot.Submit(pending);
                var bytes=slot.Consume();
                Array.Copy(bytes,reply,bytes.Length);
                return bytes.Length;
            });
            Check(standby.Query(v=>{}).StartsWith("rules=0 gate=0 classes=0x00") &&
                  reads==7 && slot.Writes==0,"fresh query after interrupted peer");

            // If an older operation replaces the new reply, stop immediately.
            delayed=true;
            reads=0;
            bool refused=false;
            try { standby.Query(v=>{}); }
            catch (InvalidDataException) { refused=true; }
            Check(refused && reads==injectAt && slot.Writes==0,"delayed peer reply");
        }
    }

    static void Test()
    {
        Check(Target!=null && Ps2Binding.Linked(Nodes,External.Id,Link),"binding");
        Check(!Ps2Binding.Linked(Nodes,External.Id,null) && !Ps2Binding.Linked(Nodes,Nodes[1].Id,Link),"unpaired");
        External.Group=@"BTHLEDEVICE\OTHER";
        Check(!Ps2Binding.Linked(Nodes,External.Id,Link),"replaced");
        Check(Ps2Binding.Linked(Nodes,External.Id,Keyboards.Identity(new[]{External})),"bluetooth");
        Binding.ControlCount=2;
        Check(Binding.Target(Nodes)==null,"ambiguous");
        Binding.ControlCount=1;
        Check(Keyboards.InspectPs2Stack(Nodes)==Keyboards.Ps2Stack.NoInterceptionDetected,"clear topology");
        Check(Keyboards.InspectPs2Stack(new List<KeyboardNode>{External})==Keyboards.Ps2Stack.Unknown,
              "missing internal");
        External.FilterAttached=true;
        Check(Keyboards.InspectPs2Stack(Nodes)==Keyboards.Ps2Stack.ExternalFilter &&
              Binding.Target(Nodes)==null,"external filter");
        External.FilterAttached=false;
        Nodes[1].FilterAttached=true;
        Check(Keyboards.InspectPs2Stack(Nodes)==Keyboards.Ps2Stack.InternalFilter &&
              Binding.Target(Nodes)==null,"existing filter");
        Nodes[1].FilterAttached=null;
        Check(Keyboards.InspectPs2Stack(Nodes)==Keyboards.Ps2Stack.Unknown &&
              Binding.Target(Nodes)==null,"unknown stack");
        Nodes[1].FilterAttached=false;
        Binding.Parent=@"ACPI\OTHER\0";
        Check(Binding.Target(Nodes)==null,"wrong parent");
        Binding.Parent=Parent;
        Binding.Image="unknown";
        Check(Binding.Target(Nodes)==null,"unreviewed");
        Binding.Image=Ps2Binding.ReviewedImage;
        Binding.Role=id=>"typing";
        Check(Binding.Target(Nodes)==null,"multiple typing collections");

        // The guard publishes a newer timestamp while the worker checks it.
        long tick=1000,sample;
        Func<long> clock=()=>tick;
        Func<long> readGuard=()=>{tick=1016;return tick;};
        Check(KeyboardTiming.FreshPair(980,readGuard(),clock,out sample) && sample==1016,"heartbeat crosses clock tick");
        Check(KeyboardTiming.FreshPair(267,267,clock,out sample),"both beats under 750 ms");
        Check(!KeyboardTiming.FreshPair(266,1016,clock,out sample) &&
              !KeyboardTiming.FreshPair(1016,266,clock,out sample),"either peer expired");
        Check(!KeyboardTiming.FreshPair(1017,1016,clock,out sample) &&
              !KeyboardTiming.FreshPair(1016,1017,clock,out sample),"reject future peer");

        var watch=new Ps2Watch();
        Check(watch.PeersAlive(100,100,100) && !watch.PeersAlive(200,99,200),"backwards heartbeat");
        watch=new Ps2Watch();
        Check(!watch.PeersAlive(100,100,101),"future heartbeat");
        watch=new Ps2Watch();
        Check(!watch.Check(800,800,800,50,true),"stale external input");
        watch=new Ps2Watch();
        Check(watch.Check(1,1,1,1,true) && !watch.Check(751,751,751,751,true) &&
              !watch.Check(752,752,752,752,true),"expired and resumed");
        watch=new Ps2Watch();
        Check(watch.Check(1,1,1,1,true) && !watch.Check(2,2,2,2,false) &&
              !watch.Check(3,3,3,3,true),"hotplug latch");
        watch=new Ps2Watch();
        for (int i=0;i<=3600000;i+=250)
            Check(watch.Check(i,i,i,0,true),"one hour idle with healthy peers");
        Check(!watch.Check(3600100,3600100,3600100,0,false),"unplug after idle");
        watch=new Ps2Watch();
        for (int i=0;i<=60000;i+=250) Check(watch.Check(i,i,i,0,true),"idle past minute");
        Check(!watch.Check(60750,60750,60000,0,true),"peer timeout while idle");
        watch=new Ps2Watch();
        Check(watch.Check(1,1,1,1,true) && !watch.Check(2,2,2,3,true),"future external input");

        foreach (Ps2State state in Enum.GetValues(typeof(Ps2State))) {
            if (state==Ps2State.Clear) continue;
            var existing=new Board { Local=state };
            Check(new Ps2Session(existing,Target,Journal,Session).Start(()=>true)==Ps2Result.Refused &&
                  existing.Writes==0 && !File.Exists(Journal),"foreign state");
        }
        for (int fail=1;fail<=4;fail++) {
            var board=new Board();
            int count=0;
            var result=new Ps2Session(board,Target,Journal,Session).Start(()=>++count!=fail);
            Check(result==(fail==1 ? Ps2Result.Refused : Ps2Result.Restored) &&
                  board.Local==Ps2State.Clear && !File.Exists(Journal),"lost peer while arming");
        }
        foreach (var board in new[]{new Board {LoseReply=true},new Board {IgnoreEnable=true}}) {
            Check(new Ps2Session(board,Target,Journal,Session).Start(()=>true)==Ps2Result.Restored &&
                  board.Local==Ps2State.Clear && !File.Exists(Journal),"enable readback");
        }
        var b=new Board {Failures=3};
        var owner=new Ps2Session(b,Target,Journal,Session);
        Check(owner.Start(()=>true)==Ps2Result.Active,"arm");
        Check(new Ps2Session(b,Target,Journal,Guid.NewGuid()).Restore()==Ps2Result.Unconfirmed &&
              b.Writes==2,"stale peer");
        Check(owner.Restore()==Ps2Result.Unconfirmed && File.Exists(Journal),"retain failed restore");
        b.Target=new string('B',64);
        Check(Ps2Recovery.Recover(()=>b,Target,Journal)==Ps2Result.Unconfirmed && b.Writes==2,"changed device");
        b.Target=Target;
        b.Failures=1;
        Check(Ps2Recovery.Recover(()=>b,Target,Journal)==Ps2Result.Restored && b.Local==Ps2State.Clear &&
              !File.Exists(Journal),"retry");
        var replacement=new Ps2Session(b,Target,Journal,Guid.NewGuid());
        Check(replacement.Start(()=>true)==Ps2Result.Active &&
              owner.Restore()==Ps2Result.Unconfirmed && b.Local==Ps2State.TypingBlocked,
              "resumed peer cannot undo a newer session");
        b.Local=Ps2State.Other;
        Check(replacement.Restore()==Ps2Result.Unconfirmed && b.Writes==6 &&
              File.Exists(Journal),"foreign selection during restore");
        b.Local=Ps2State.Unknown;
        Check(replacement.Restore()==Ps2Result.Unconfirmed && b.Writes==6 &&
              File.Exists(Journal),"missing state never counts as success");
        b.Local=Ps2State.Clear;
        Check(replacement.Restore()==Ps2Result.Restored && b.Writes==6,"already clear");
        File.WriteAllText(Journal,"partial");
        Check(Ps2Recovery.Recover(()=>b,Target,Journal)==Ps2Result.Unconfirmed &&
              new Ps2Session(b,Target,Journal,Session).Start(()=>true)==Ps2Result.Unconfirmed &&
              File.ReadAllText(Journal)=="partial" && b.Writes==6,"damaged journal");
    }

    static void Protocol()
    {
        var slot=new Ps2Reports();
        var board=Replay(slot.Exchange);
        Check(board.Read()==Ps2State.Clear,"fresh clear");
        for (int mask=0;mask<256;mask++)
        foreach (int gate in new[]{0,1,2,255}) {
            slot.Gate=(byte)gate;
            slot.Classes=(byte)mask;
            var expected=gate==0 && mask==0 ? Ps2State.Clear :
                gate==0 && mask==1 ? Ps2State.TypingSelected :
                gate==1 && mask==1 ? Ps2State.TypingBlocked : Ps2State.Other;
            Check(board.Read()==expected,"exact class and gate");
        }
        Check(slot.Writes==0,"query mutated flags");
        foreach (var other in new[]{new Ps2Reports{Rules=1},new Ps2Reports{Forward=1},
                                    new Ps2Reports{Version=0x101}}) {
            var incompatible=Replay(other.Exchange);
            Check(new Ps2Session(incompatible,Target,Journal,Session).Start(()=>true)==Ps2Result.Refused &&
                  other.Writes==0 && !File.Exists(Journal),"conflicting mode or version");
        }
        for (int length=0;length<=17;length++) {
            if (length==11 || length==12) continue;
            var truncated=Replay(request=>{
                var reply=slot.Exchange(request);
                Array.Resize(ref reply,length);
                return reply;
            });
            Check(truncated.Read()==Ps2State.Unknown,"ambiguous report size");
        }
        // Introduce one fault at each point of the two-pass query.
        for (int step=1;step<=9;step++)
        for (int fault=0;fault<11;fault++) {
            slot=new Ps2Reports();
            var unreliable=Replay(request=>{
                byte[] reply=slot.Exchange(request);
                if (slot.Reads!=step) return reply;
                if (fault<8) reply[fault]^=1;
                else if (fault==8) return slot.Consume();
                else if (fault==9) return null;
                else throw new IOException();
                return reply;
            });
            Check(unreliable.Read()==Ps2State.Unknown,"invalid, consumed or missing reply");
        }
        slot=new Ps2Reports();
        byte[] old=null;
        var stale=Replay(request=>{
            var reply=slot.Exchange(request);
            if (slot.Reads==5) old=reply;
            return slot.Reads==9 ? old : reply;
        });
        Check(stale.Read()==Ps2State.Unknown,"old reply for the same operation");
        slot=new Ps2Reports();
        var changing=Replay(request=>{
            if (slot.Reads==5) slot.Classes=1;
            return slot.Exchange(request);
        });
        Check(changing.Read()==Ps2State.Unknown,"mixed snapshot");
        slot=new Ps2Reports();
        var foreign=Replay(request=>{
            if (File.Exists(Journal)) slot.Classes=slot.Gate=1;
            return slot.Exchange(request);
        });
        Check(new Ps2Session(foreign,Target,Journal,Session).Start(()=>true)==Ps2Result.Refused &&
              slot.Writes==0 && slot.Classes==1 && slot.Gate==1 && !File.Exists(Journal),
              "do not take over a concurrent setting");
    }

    static void Replies()
    {
        // Lose or corrupt the acknowledgement of every transition in turn.
        for (int step=1;step<=4;step++)
        for (int fault=0;fault<5;fault++) {
            var slot=new Ps2Reports();
            var board=Replay(request=>{
                int before=slot.Writes;
                var reply=slot.Exchange(request);
                if (before==slot.Writes || slot.Writes!=step) return reply;
                if (fault==0) return null;
                if (fault==1) reply[8]=0;
                if (fault==2) reply[2]^=1;
                if (fault==3) Array.Resize(ref reply,11);
                if (fault==4) throw new IOException();
                return reply;
            });
            var session=new Ps2Session(board,Target,Journal,Session);
            var result=session.Start(()=>true);
            if (step>2) {
                Check(result==Ps2Result.Active,"lost reply setup");
                result=session.Restore();
            }
            Check(result==Ps2Result.Restored && slot.Gate==0 && slot.Classes==0 &&
                  !File.Exists(Journal) && slot.Writes==(step==1 ? 2 : 4),"ambiguous acknowledgement");
        }
        var transient=new Ps2Reports();
        int failedReads=0;
        var intermittent=Replay(request=>{
            var reply=transient.Exchange(request);
            if (transient.Gate==1 && BitConverter.ToUInt16(request,3)==0x1000 && failedReads<3) {
                failedReads++;
                return null;
            }
            return reply;
        });
        Check(new Ps2Session(intermittent,Target,Journal,Session).Start(()=>true)==Ps2Result.Restored &&
              failedReads==3 && transient.Writes==4 && transient.Classes==0 && transient.Gate==0 &&
              !File.Exists(Journal),"recover after temporarily unreadable state");

        var blocked=new Ps2Reports();
        var shortReads=Replay(request=>{
            var reply=blocked.Exchange(request);
            if (blocked.Gate==1) Array.Resize(ref reply,11);
            return reply;
        });
        var owner=new Ps2Session(shortReads,Target,Journal,Session);
        Check(owner.Start(()=>true)==Ps2Result.Restored && !File.Exists(Journal) &&
              blocked.Gate==0 && blocked.Classes==0 && blocked.Writes==4,
              "changed length during enable must roll back");
    }

    static void Widths()
    {
        foreach (int width in new[]{11,12}) {
            var slot=new Ps2Reports();
            var protocol=Replay(request=>{
                var reply=slot.Exchange(request);
                Array.Resize(ref reply,width);
                return reply;
            });
            for (int value=0;value<256;value++) {
                slot.Classes=1;
                slot.Gate=(byte)value;
                Check(protocol.Read()==(value==0 ? Ps2State.TypingSelected :
                    value==1 ? Ps2State.TypingBlocked : Ps2State.Other),"gate range");
                slot.Gate=0;
                slot.Classes=(byte)value;
                Check(protocol.Read()==(value==0 ? Ps2State.Clear :
                    value==1 ? Ps2State.TypingSelected : Ps2State.Other),"class range");
            }
            slot.Classes=0;
            var session=new Ps2Session(protocol,Target,Journal,Session);
            Check(session.Start(()=>true)==Ps2Result.Active && slot.Gate==1 &&
                  session.Restore()==Ps2Result.Restored && slot.Writes==4 &&
                  slot.Gate==0 && slot.Classes==0 && !File.Exists(Journal),"consistent report width");
            for (int index=9;index<width;index++) {
                var corrupt=Replay(request=>{
                    var reply=slot.Exchange(request);
                    Array.Resize(ref reply,width);
                    if (BitConverter.ToUInt16(reply,6)==4) reply[index]=1;
                    return reply;
                });
                Check(corrupt.Read()==Ps2State.Unknown,"unexpected high byte");
            }
        }
        for (int change=1;change<=9;change++) {
            var slot=new Ps2Reports();
            var mixed=Replay(request=>{
                var reply=slot.Exchange(request);
                if (slot.Reads==change) Array.Resize(ref reply,11);
                return reply;
            });
            Check(mixed.Read()==Ps2State.Unknown,"mixed lengths within read");
        }
    }

    static void Transfers()
    {
        // A populated buffer is not proof of success or a byte count.
        foreach (int count in new[]{-1,0,10,11,12,13,17,18})
        foreach (bool success in new[]{false,true}) {
            var slot=new Ps2Reports();
            var device=new Ps2Protocol(()=>Target,()=>Stack,request=>{
                var buffer=Ps2Reports.Transfer(slot.Exchange(request)).Buffer;
                if (count==11) buffer[11]=0xA5;
                return new Ps2Transfer(buffer,count,success);
            });
            var expected=success && (count==11 || count==12) ? Ps2State.Clear : Ps2State.Unknown;
            Check(device.Read()==expected && slot.Writes==0,"explicit transfer count");
        }
        foreach (int capacity in new[]{0,10,11,12,16,18}) {
            var slot=new Ps2Reports();
            var device=new Ps2Protocol(()=>Target,()=>Stack,request=>{
                var bytes=slot.Exchange(request);
                Array.Resize(ref bytes,capacity);
                return new Ps2Transfer(bytes,12,true);
            });
            Check(device.Read()==Ps2State.Unknown,"unreviewed buffer capacity");
        }
        var board=new Ps2Reports();
        var missingCount=new Ps2Protocol(()=>Target,()=>Stack,request=>{
            int before=board.Writes;
            var reply=Ps2Reports.Transfer(board.Exchange(request));
            if (board.Writes==2 && before==1) return new Ps2Transfer(reply.Buffer,0,true);
            return reply;
        });
        var owner=new Ps2Session(missingCount,Target,Journal,Session);
        Check(owner.Start(()=>true)==Ps2Result.Restored && board.Writes==4 &&
              board.Classes==0 && board.Gate==0 && !File.Exists(Journal),"ambiguous enable completion");
    }

    static void Outage()
    {
        foreach (string mode in new[]{"reconnect","offline","changed","replaced","startup"}) {
            var slot=new Ps2Reports();
            bool disconnected=false, first=true;
            var board=Replay(request=>{
                if (disconnected) throw new TimeoutException();
                var reply=slot.Exchange(request);
                if (first && slot.Gate==1) {
                    first=false;
                    disconnected=true;
                    return null; // applied, then connection dropped before acknowledgement
                }
                return reply;
            });
            int attempts=0;
            var session=new Ps2Session(board,Target,Journal,Session);
            var delays=new[]{250,500,1000,2000,2000,2000};
            var result=session.Start(()=>true,ms=>{
                Check(attempts<delays.Length && ms==delays[attempts++],"bounded backoff");
                Check(slot.Writes==2 && slot.Gate==1 && File.Exists(Journal),"no blind writes");
                if (attempts<delays.Length) return true;
                if (mode=="offline" || mode=="startup") return false;
                disconnected=false;
                if (mode=="changed") slot.Classes=5;
                if (mode=="replaced") File.WriteAllText(Journal,"new owner");
                return true;
            });
            Check(attempts==delays.Length,"persistent retry");
            if (mode=="startup") {
                Check(result==Ps2Result.Unconfirmed && File.Exists(Journal),"startup record");
                result=Ps2Recovery.Recover(()=>board,Target,Journal,ms=>{
                    disconnected=false;
                    return true;
                });
            }
            if (mode=="reconnect" || mode=="startup") {
                Check(result==Ps2Result.Restored && slot.Writes==4 && slot.Gate==0 &&
                      slot.Classes==0 && !File.Exists(Journal),"recovered after outage");
            } else {
                Check(result==Ps2Result.Unconfirmed && slot.Writes==2 && slot.Gate==1 &&
                      File.Exists(Journal),"never claim recovery without evidence");
                File.Delete(Journal); // discard this isolated fixture
            }
        }
    }

    static void RecoveryChannels()
    {
        foreach (string fault in new[]{"stale","permanent","new-session","new-device","partial"}) {
            var slot=new Ps2Reports();
            var board=Replay(slot.Exchange);
            var owner=new Ps2Session(board,Target,Journal,Session);
            Check(owner.Start(()=>true)==Ps2Result.Active,"arm before channel failure");
            int opens=0, waits=0;
            Ps2Session replacement=null;
            var result=Ps2Recovery.Recover(()=>{
                opens++;
                if (fault=="partial" && opens==1) {
                    // The disable arrived, but this channel lost its reply forever.
                    return Replay(request=>{
                        if (slot.Gate==1) {
                            var response=slot.Exchange(request);
                            if (slot.Gate==1) return response;
                        }
                        throw new TimeoutException();
                    });
                }
                if (fault=="permanent" || opens==1)
                    return Replay(request=>{ throw new TimeoutException(); });
                if (fault=="new-device")
                    return new Ps2Protocol(()=>Target,()=>Session,r=>Ps2Reports.Transfer(slot.Exchange(r)));
                if (fault=="stale" && opens==2) throw new IOException();
                if (fault=="stale" && opens==3) return null;
                return Replay(slot.Exchange);
            },Target,Journal,ms=>{
                waits++;
                Check(ms<=2000 && File.Exists(Journal) && slot.Classes==1,"keep pending record");
                Check(slot.Writes==(fault=="partial" ? 3 : 2),"never blindly repeat a write");
                if (fault=="new-session" && waits==1) {
                    Check(owner.Restore()==Ps2Result.Restored,"old session finished during backoff");
                    replacement=new Ps2Session(board,Target,Journal,Guid.NewGuid());
                    Check(replacement.Start(()=>true)==Ps2Result.Active,"replacement session");
                }
                return waits<256;
            });
            if (fault=="permanent") {
                Check(waits==256 && opens==256 && result==Ps2Result.Unconfirmed &&
                      slot.Gate==1 && slot.Writes==2 && File.Exists(Journal),"permanent failure");
            } else if (fault=="new-device" || fault=="new-session") {
                Check(result==Ps2Result.Unconfirmed && opens==2 && slot.Gate==1 &&
                      slot.Writes==(replacement==null ? 2 : 6) && File.Exists(Journal),"identity changed");
            } else {
                Check(result==Ps2Result.Restored && opens==(fault=="partial" ? 2 : 4) &&
                      slot.Writes==4 && slot.Gate==0 && slot.Classes==0 && !File.Exists(Journal),
                      "fresh connection must resume at the observed step");
                continue;
            }
            Check((replacement ?? owner).Restore()==Ps2Result.Restored,"fixture cleanup");
        }
    }

    static long Now() { return Stopwatch.GetTimestamp()/(Stopwatch.Frequency/1000); }

    // Same PnP identity throughout. Only a new extension gets a fresh token.
    // No OS power events or device operations are performed.
    sealed class PowerModel
    {
        internal Guid Lifetime=Guid.NewGuid();
        internal Ps2Reports Slot=new Ps2Reports();
        internal bool Online=true;
        internal readonly Ps2Protocol Device;

        internal PowerModel() { Device=Connect(); }

        internal Ps2Protocol Connect()
        {
            return new Ps2Protocol(()=>Target,()=>Lifetime,request=>{
                if (!Online) throw new TimeoutException();
                return Ps2Reports.Transfer(Slot.Exchange(request));
            });
        }

        internal void AddDevice()
        {
            Lifetime=Guid.NewGuid();
            Slot=new Ps2Reports();
        }
    }

    static void Standby()
    {
        var model=new PowerModel();
        var owner=new Ps2Session(model.Device,Target,Journal,Session);
        var foreign=new Ps2Recovery(model.Connect,Target,Journal,Guid.NewGuid(),model.Lifetime);
        string wrong=foreign.Prepare();
        Check(wrong!=null && foreign.Prepare()==null,"only one acknowledgement per peer");
        int checks=0;
        Check(owner.Monitor(wrong,()=>++checks<5)==Ps2Result.Refused && checks==0 &&
              model.Slot.Writes==0 && !File.Exists(Journal),"different session cannot authorize arm");
        File.WriteAllText(Journal,"pending");
        Check(new Ps2Recovery(model.Connect,Target,Journal,Session,model.Lifetime).Prepare()==null &&
              File.ReadAllText(Journal)=="pending","do not overwrite an unresolved recovery record");
        File.Delete(Journal);
        var oldConnection=model.Connect();
        var retired=new Ps2Recovery(()=>oldConnection,Target,Journal,Session,model.Lifetime);
        oldConnection.Invalidate();
        Check(retired.Prepare()==null,"retired connection cannot announce readiness");
        var replacement=new Ps2Recovery(model.Connect,Target,Journal,Session,model.Lifetime);
        model.AddDevice();
        Check(replacement.Prepare()==null,"different lifetime cannot announce readiness");
        model.Slot.Gate=model.Slot.Classes=1;
        Check(new Ps2Recovery(model.Connect,Target,Journal,Session,model.Lifetime).Prepare()==null &&
              model.Slot.Writes==0,"preexisting mask");

        model=new PowerModel();
        var held=model.Connect();
        int opens=0;
        var guard=new Ps2Recovery(()=>++opens==1 ? held : model.Connect(),
                                  Target,Journal,Session,model.Lifetime);
        Check(guard.Prepare()!=null,"healthy standby");
        owner=new Ps2Session(model.Device,Target,Journal,Session);
        Check(owner.Start(()=>true)==Ps2Result.Active,"arm before replacement");
        held.Invalidate();
        model.AddDevice();
        model.Slot.Gate=model.Slot.Classes=1;
        Check(guard.Restore()==Ps2Result.Unconfirmed && opens==2 && model.Slot.Writes==0 &&
              model.Slot.Gate==1 && File.Exists(Journal),"no writes to a reused path");
        model.Slot.Gate=model.Slot.Classes=0;
        Check(guard.Restore()==Ps2Result.Restored && model.Slot.Writes==0,"new stack clear");

        var slot=new Ps2Reports();
        bool outage=false;
        var temporary=Replay(request=>{
            if (outage) throw new TimeoutException();
            return slot.Exchange(request);
        });
        opens=0;
        guard=new Ps2Recovery(()=>{
            if (++opens>1) throw new UnauthorizedAccessException();
            return temporary;
        },Target,Journal,Session,Stack);
        Check(guard.Prepare()!=null,"ready before temporary failure");
        owner=new Ps2Session(Replay(slot.Exchange),Target,Journal,Session);
        Check(owner.Start(()=>true)==Ps2Result.Active,"arm before temporary failure");
        outage=true;
        int waits=0;
        var result=guard.Restore(ms=>{
            if (++waits==2) outage=false;
            return waits<=2;
        });
        Check(result==Ps2Result.Restored && opens==2 && waits==2 &&
              slot.Writes==4 && !File.Exists(Journal),"reuse standby after failed reopen");
    }

    static void InterruptedStandby()
    {
        // Three nine-request snapshots and two writes. Retire the endpoint
        // after applying each request, before returning its reply.
        for (int step=1;step<=29;step++) {
            var slot=new Ps2Reports();
            int opens=0, transfers=0, waits=0;
            bool recovering=false;
            Ps2Protocol held=null;
            held=Replay(request=>{
                var response=slot.Exchange(request);
                if (recovering && ++transfers==step) held.Invalidate();
                return response;
            });
            var guard=new Ps2Recovery(()=>++opens==1 ? held : Replay(slot.Exchange),
                                      Target,Journal,Session,Stack);
            Check(guard.Prepare()!=null,"prepare connection");
            var owner=new Ps2Session(Replay(slot.Exchange),Target,Journal,Session);
            Check(owner.Start(()=>true)==Ps2Result.Active,"arm before invalidation");
            recovering=true;
            var result=guard.Restore(ms=>{
                Check(File.Exists(Journal),"in-flight reply retired journal");
                return ++waits<=1;
            });
            Check(result==Ps2Result.Restored && transfers==step && opens==2 && waits==1 &&
                  held.Lifetime==Guid.Empty && slot.Gate==0 && slot.Classes==0 &&
                  slot.Writes==4 && !File.Exists(Journal),"resume once after transfer "+step);
        }
    }

    static void Power()
    {
        var model=new PowerModel();
        var owner=new Ps2Session(model.Device,Target,Journal,Session);
        int activeChecks=0;
        var guard=new Ps2Recovery(model.Connect,Target,Journal,Session,model.Lifetime);
        var result=owner.Monitor(guard.Prepare(),()=>{
            if (model.Slot.Gate==1 && ++activeChecks==2) owner.InterruptForTransition();
            return true;
        });
        Check(result==Ps2Result.Restored && model.Slot.Writes==4 && model.Slot.Gate==0 &&
              model.Slot.Classes==0 && !File.Exists(Journal),"early notification while reachable");
        Check(owner.Start(()=>true)==Ps2Result.Refused,"wake must not re-arm");

        owner=new Ps2Session(model.Device,Target,Journal,Session);
        result=owner.Start(()=>{
            if (model.Slot.Classes==1) owner.InterruptForTransition();
            return true;
        });
        Check(result==Ps2Result.Restored && model.Slot.Writes==6 &&
              model.Slot.Gate==0 && model.Slot.Classes==0,"suspend while selecting");

        owner=new Ps2Session(model.Device,Target,Journal,Session);
        Check(owner.Start(()=>true)==Ps2Result.Active,"arm before power loss");
        model.Online=false;
        owner.InterruptForTransition();
        int waits=0;
        result=owner.Restore(ms=>{
            Check(model.Slot.Gate==1 && model.Slot.Classes==1 && model.Slot.Writes==8 &&
                  File.Exists(Journal),"same extension stays blocked through D3/D0 or stop/start");
            if (++waits==3) model.Online=true;
            return waits<=3;
        });
        Check(result==Ps2Result.Restored && waits==3 && model.Slot.Writes==10 &&
              !File.Exists(Journal),"wake requires explicit verified recovery");
    }

    static void RefusesWrite(Action change,string label)
    {
        try { change(); }
        catch (InvalidOperationException) { return; }
        throw new InvalidOperationException(label);
    }

    static void Observation()
    {
        var model=new PowerModel();
        var board=model.Device;
        var owner=new Ps2Session(board,Target,Journal,Session);
        Check(owner.Start(()=>true)==Ps2Result.Active,"arm before identity loss");
        string intent=File.ReadAllText(Journal);
        Guid stack=model.Lifetime;
        Check(board.ReadForRecovery(Target,stack)==Ps2State.TypingBlocked,"verified original");
        Check(board.Observe()==Ps2State.TypingBlocked,"observe original");
        RefusesWrite(board.Disable,"observation retained old authority");
        model.Lifetime=Guid.Empty;
        Check(board.Read()==Ps2State.Unknown && board.Observe()==Ps2State.TypingBlocked,
              "observation without lifetime");
        Check(Ps2Recovery.Recover(()=>board,Target,Journal)==Ps2Result.Unconfirmed &&
              model.Slot.Writes==2 && model.Slot.Gate==1,"unknown stack must not be changed");
        model.Slot.Gate=model.Slot.Classes=0;
        Check(Ps2Recovery.Recover(()=>board,Target,Journal)==Ps2Result.ObservedClear &&
              File.ReadAllText(Journal)==intent && model.Slot.Writes==2,"clear without ownership proof");
        RefusesWrite(board.SelectTyping,"observed clear allowed selection");
        model.AddDevice();
        model.Slot.Gate=model.Slot.Classes=1;
        Check(owner.Restore()==Ps2Result.Unconfirmed,"reused path");
        RefusesWrite(board.Disable,"replacement read allowed disable");
        Check(board.ReadForRecovery(Target,stack)==Ps2State.Unknown,"stale lifetime");
        model.Slot.Gate=0;
        Check(board.ReadForRecovery(Target,model.Lifetime)==Ps2State.TypingSelected,"recovery read");
        RefusesWrite(board.Enable,"recovery read allowed enabling");
        Check(board.Read()==Ps2State.TypingSelected,"arming read");
        RefusesWrite(board.ClearSelection,"arming read allowed clearing");
        model.Slot.Classes=0;
        Check(owner.Restore()==Ps2Result.Restored && !File.Exists(Journal) &&
              model.Slot.Writes==0,"confirmed replacement clear");
        RefusesWrite(board.SelectTyping,"recovery granted a new selection");

        // Invalidate the identity at each exchange of a double snapshot.
        for (int step=1;step<=9;step++) {
            var slot=new Ps2Reports();
            Guid current=Guid.Empty;
            var changing=new Ps2Protocol(()=>Target,()=>current,request=>{
                var response=slot.Exchange(request);
                if (slot.Reads==step) current=Stack;
                return Ps2Reports.Transfer(response);
            });
            Check(changing.Observe()==Ps2State.Unknown && slot.Writes==0,"unstable identity");
        }
    }

    static void Rebuild()
    {
        var model=new PowerModel();
        var owner=new Ps2Session(model.Device,Target,Journal,Session);
        Check(owner.Start(()=>true)==Ps2Result.Active,"arm before outage");
        model.Online=false;
        int waits=0;
        var result=owner.Restore(ms=>{
            if (++waits==1) model.AddDevice();
            if (waits==2) {
                Check(model.Slot.Gate==0 && model.Slot.Classes==0 && model.Slot.Writes==0 &&
                      File.Exists(Journal),"fresh extension clear but not yet confirmed");
                model.Online=true;
            }
            return waits<=2;
        });
        Check(result==Ps2Result.Restored && waits==2 && model.Slot.Writes==0 &&
              !File.Exists(Journal),"read-only verification after genuine rebuild");

        owner=new Ps2Session(model.Device,Target,Journal,Session);
        Check(owner.Start(()=>true)==Ps2Result.Active,"arm before replacement");
        model.AddDevice();
        model.Slot.Gate=model.Slot.Classes=1; // independent owner, same device path and mask
        Check(owner.Restore()==Ps2Result.Unconfirmed &&
              Ps2Recovery.Recover(()=>model.Device,Target,Journal)==Ps2Result.Unconfirmed &&
              model.Slot.Gate==1 && model.Slot.Writes==0 && File.Exists(Journal),
              "old owner and startup must not write to a replacement");
        model.Slot.Gate=model.Slot.Classes=0;
        Check(Ps2Recovery.Recover(()=>model.Device,Target,Journal)==Ps2Result.Restored &&
              model.Slot.Writes==0 && !File.Exists(Journal),"revalidate after other owner released");

        Check(model.Device.Read()==Ps2State.Clear,"precondition");
        model.AddDevice();
        bool rejected=false;
        try { model.Device.SelectTyping(); }
        catch (InvalidOperationException) { rejected=true; }
        Check(rejected && model.Slot.Writes==0,"lifetime changed before write");
        string target=Target;
        var moved=new Ps2Protocol(()=>target,()=>model.Lifetime,
            request=>Ps2Reports.Transfer(model.Slot.Exchange(request)));
        Check(moved.Read()==Ps2State.Clear,"target precondition");
        target=new string('C',64);
        rejected=false;
        try { moved.SelectTyping(); }
        catch (InvalidOperationException) { rejected=true; }
        Check(rejected && model.Slot.Writes==0,"target changed before write");
        target=Target;
        Check(moved.Read()==Ps2State.Clear,"clear before invalid transition");
        rejected=false;
        try { moved.Enable(); }
        catch (InvalidOperationException) { rejected=true; }
        Check(rejected && model.Slot.Writes==0,"gate cannot skip selection");
        model.Lifetime=Guid.Empty;
        Check(new Ps2Session(model.Device,Target,Journal,Session).Start(()=>true)==Ps2Result.Refused &&
              !File.Exists(Journal),"unknown lifetime");
    }

    static int Peer(string role,Guid id,MemoryMappedViewAccessor map)
    {
        var slot=new Ps2Reports {Map=map};
        Func<IPs2Recovery> connect=()=>{
            if (map.ReadInt32(4)==13) throw new UnauthorizedAccessException("New opens denied");
            var endpoint=new Ps2Reports {Map=map};
            return Replay(endpoint.Exchange);
        };
        if (role=="recover") return Ps2Recovery.Recover(connect,Target,Journal,ms=>{
            map.Write(3,(byte)3);
            Thread.Sleep(ms);
            return true;
        })==Ps2Result.Restored ? 0 : 2;
        bool worker=role=="worker";
        int mine=worker ? 8 : 16, other=worker ? 16 : 8;
        long start=Now();
        var watch=new Ps2Watch();
        var rescuePeer=new Ps2Recovery(connect,Target,Journal,id,Stack);
        // A fresh directory per test emulates one session's private IPC.
        // Publish the acknowledgement before the first rescue heartbeat.
        if (role=="rescue") {
            string ready=rescuePeer.Prepare();
            if (ready==null) {
                map.Write(3,(byte)4);
                return 4;
            }
            File.WriteAllText("ready",ready);
        }
        Func<int,bool> retry=ms=>{
            if (role!="ui") map.Write(worker ? 2 : 3,(byte)2);
            Thread.Sleep(ms);
            return true;
        };
        // The main process is a third, recovery-only participant. It never
        // forwards a heartbeat from a background peer as its own.
        if (role=="ui") {
            while (map.ReadInt64(8)==0 || map.ReadInt64(16)==0) {
                if (map.ReadByte(3)==4) return 4;
                if (Now()-start>4000) return 2;
                map.Write(24,Now());
                Thread.Sleep(10);
            }
            return rescuePeer.Monitor(()=>{
                map.Write(24,Now());
                long writer=map.ReadInt64(8), rescue=map.ReadInt64(16);
                return Now()-start<10000 && watch.PeersAlive(Now(),writer,rescue);
            },retry)==Ps2Result.Restored ? 0 : 3;
        }
        while (map.ReadInt64(other)==0 || map.ReadInt64(24)==0) {
            if (map.ReadByte(3)==4) return 4;
            if (Now()-start>4000) return 2;
            map.Write(mine,Now());
            Thread.Sleep(10);
        }
        long proof=Now();
        Func<bool> healthy=()=>{
            long beat=Now();
            map.Write(mine,beat);
            if (worker && slot.Gate==1) map.Write(2,(byte)1);
            if (map.ReadInt32(4)==mine) Thread.Sleep(1600);
            long ui=map.ReadInt64(24), peer=map.ReadInt64(other);
            int fault=map.ReadInt32(4);
            return beat-start<8000 && watch.Check(Now(),ui,peer,proof,
                fault!=2 && fault!=6 && fault!=7 && Ps2Binding.Linked(Nodes,External.Id,Link));
        };
        if (!worker) return rescuePeer.Monitor(healthy,retry)==Ps2Result.Restored ? 0 : 3;
        var board=Replay(request=>{
            if (map.ReadInt32(4)==12) throw new TimeoutException();
            return slot.Exchange(request);
        });
        var result=new Ps2Session(board,Target,Journal,id).Monitor(File.ReadAllText("ready"),healthy,retry);
        Console.WriteLine(result);
        return result==Ps2Result.Restored ? 0 : 3;
    }

    static int Main(string[] args)
    {
        try {
            if (args.Length==0) { Test(); return 0; }
            if (args[0]=="layout") { Layout(); return 0; }
            if (args[0]=="query-only") { QueryOnly(); return 0; }
            if (args[0]=="interrupted-query") { InterruptedQuery(); return 0; }
            if (args[0]=="reports") { Protocol(); return 0; }
            if (args[0]=="replies") { Replies(); return 0; }
            if (args[0]=="widths") { Widths(); return 0; }
            if (args[0]=="transfers") { Transfers(); return 0; }
            if (args[0]=="outage") { Outage(); return 0; }
            if (args[0]=="channels") { RecoveryChannels(); return 0; }
            if (args[0]=="standby") { Standby(); return 0; }
            if (args[0]=="interrupted-standby") { InterruptedStandby(); return 0; }
            if (args[0]=="power") { Power(); return 0; }
            if (args[0]=="rebuild") { Rebuild(); return 0; }
            if (args[0]=="observe") { Observation(); return 0; }
            using (var file=new FileStream("board",FileMode.Open,FileAccess.ReadWrite,FileShare.ReadWrite))
            using (var memory=MemoryMappedFile.CreateFromFile(file,null,32,MemoryMappedFileAccess.ReadWrite,
                       HandleInheritability.None,false))
            using (var view=memory.CreateViewAccessor())
                return Peer(args[0],Guid.Parse(args[1]),view);
        } catch (Exception error) { Console.Error.WriteLine(error); return 1; }
    }
}
