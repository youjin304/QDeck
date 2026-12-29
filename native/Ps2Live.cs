using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;
using Microsoft.Win32.SafeHandles;

namespace QDeck.Sampling
{
    // One worker, one recovery-only peer, two handles held for a single
    // activation. No device restart, registry edits or writes after reconnect.
    internal sealed class Ps2Live : IDisposable
    {
        [DllImport("kernel32.dll")] static extern long GetTickCount64();
        [DllImport("hid.dll")] static extern byte HidD_SetFeature(SafeFileHandle device, byte[] data,int size);
        [DllImport("kernel32.dll")] static extern bool DeviceIoControl(SafeFileHandle device,uint code,
            IntPtr input,int length,[In,Out] byte[] output,int size,out int count,IntPtr async);

        const int Phase=0, Ready=4, Worker=8, Guard=16, Retired=24, Result=28, BlockedSince=32;
        const int Idle=0, Selecting=1, Probe=2, Enabled=3, Done=4;
        static long Now {get {return GetTickCount64();}}
        static readonly Func<long> ReadClock=()=>Now;
        MemoryMappedFile shared;
        MemoryMappedViewAccessor map;
        SafeFileHandle file;
        Ps2Protocol wire;
        string target;
        // Only identifies our open handle. Never reused to re-open a path.
        readonly Guid scope=Guid.NewGuid();
        Process peer;
        Func<bool> allow;
        bool writing,disposed,rescue;
        internal bool ClearObserved {get; private set;}
        internal bool PeerRestored {get; private set;}
        internal string Failure {get; private set;}
        long workerAge=-1,guardAge=-1,workerMax,guardMax;
        internal string Timing {
            get {return " worker_age_ms="+workerAge+" guard_age_ms="+guardAge+
                " worker_max_ms="+workerMax+" guard_max_ms="+guardMax;}
        }
        internal bool PeerDead {get {return peer==null || peer.HasExited;}}
        int Step {get {return map.ReadInt32(Phase);} set {map.Write(Phase,value);}}
        internal Ps2Live() { ClearObserved=true; }

        void Open(string path)
        {
            if(path==null) throw new IOException("Unsupported keyboard");
            target=path;
            file=Ps2DescriptorCheck.OpenVerified(path);
            wire=new Ps2Protocol(()=>target,()=>scope,Exchange);
            if(wire.Observe()!=Ps2State.Clear) throw new IOException("Not initially clear");
        }

        Ps2Transfer Exchange(byte[] req)
        {
            int op=BitConverter.ToUInt16(req,3);
            if(op==0x1400 || op==0x1402) {
                if(req[7]!=0 && (rescue || req[7]!=1 || !writing || !Healthy() || !allow()))
                    throw new IOException("Session expired");
            } else if(op!=0x1000 && op!=0x1101 && op!=0x1301 && op!=0x1401 && op!=0x1403)
                throw new IOException("Unreviewed operation");
            var reply=new byte[Ps2Transfer.Capacity];
            reply[0]=9;
            int count;
            if(HidD_SetFeature(file,req,req.Length)==0 ||
               !DeviceIoControl(file,0xB0192,IntPtr.Zero,0,reply,reply.Length,out count,IntPtr.Zero) || count!=12)
                throw new IOException("Incomplete transfer");
            return new Ps2Transfer(reply,count,true);
        }

        bool Clear()
        {
            for(int i=0;i<16;i++) {
                try {
                    var state=wire.ReadForRecovery(target,scope);
                    if(state==Ps2State.TypingBlocked) {
                        wire.Disable();
                        state=wire.ReadForRecovery(target,scope);
                    }
                    if(state==Ps2State.TypingSelected) {
                        wire.ClearSelection();
                        state=wire.Observe();
                    }
                    if(state==Ps2State.Clear && wire.Observe()==Ps2State.Clear) return true;
                    if(state==Ps2State.Other) return false;
                } catch(IOException) { }
                catch(InvalidOperationException) { }
                Thread.Sleep(Math.Min(160,10*(i+1)));
            }
            return false;
        }

        bool BeatsFresh()
        {
            long a=map.ReadInt64(Worker), b=map.ReadInt64(Guard), now;
            bool ok=KeyboardTiming.FreshPair(a,b,ReadClock,out now);
            workerAge=now-a;guardAge=now-b;
            workerMax=Math.Max(workerMax,workerAge);
            guardMax=Math.Max(guardMax,guardAge);
            if(!ok) Failure=KeyboardDiagnostics.BeatFailure(now,a,b);
            return ok;
        }
        bool Healthy()
        {
            bool exited=PeerDead;
            if(map.ReadInt32(Retired)!=0) {Failure="guard_recovering";return false;}
            if(exited) {Failure="guard_exited";return false;}
            return BeatsFresh();
        }
        internal bool Keep()
        {
            if(!Healthy()) return false;
            map.Write(Worker,Now);
            return true;
        }
        internal bool Valid(List<KeyboardNode> nodes)
        {
            if(!Healthy()) return false;
            if(Keyboards.InspectPs2Stack(nodes)!=Keyboards.Ps2Stack.NoInterceptionDetected)
                Failure="oem_stack_changed";
            else if(Ps2DescriptorCheck.FindControl()!=target) Failure="oem_control_changed";
            else return true;
            return false;
        }

        internal bool Start(List<KeyboardNode> nodes,Func<bool> stillReady,string id)
        {
            try {
                var ext=nodes.Single(n=>n.Enabled && !n.Internal && n.Id==id);
                if(String.IsNullOrEmpty(ext.Group) || !nodes.Any(n=>n.Enabled && !n.Internal &&
                   n.Group==ext.Group && KeyboardUsage.Inspect(n.Id)=="typing") || !stillReady()) return false;
                Open(Ps2Support.Target(nodes));
                allow=stillReady;
                var name=@"Local\QDeck.Ps2."+Guid.NewGuid().ToString("N");
                shared=MemoryMappedFile.CreateNew(name,64);
                map=shared.CreateViewAccessor();
                map.Write(Worker,Now);
                peer=Process.Start(new ProcessStartInfo(Process.GetCurrentProcess().MainModule.FileName,"--oem-rescue") {
                    UseShellExecute=false, CreateNoWindow=true, RedirectStandardInput=true, RedirectStandardOutput=true
                });
                peer.StandardInput.WriteLine(name);
                peer.StandardInput.WriteLine(Process.GetCurrentProcess().Id);
                peer.StandardInput.WriteLine(target);
                peer.StandardInput.Close();
                long limit=Now+550;
                while(!PeerDead && map.ReadInt32(Ready)==0 && Now<limit) Thread.Sleep(4);
                if(map.ReadInt32(Ready)!=1 || !Healthy() || !stillReady() ||
                   wire.Read()!=Ps2State.Clear) return false;
                ClearObserved=false;
                writing=true;
                Step=Selecting;
                wire.SelectTyping();
                Step=Probe;
                while(map.ReadInt32(Ready)==1 && Healthy() && Now<limit) Thread.Sleep(4);
                if(map.ReadInt32(Ready)!=2 || !Healthy() || wire.Read()!=Ps2State.Clear) return false;
                Step=Selecting;
                wire.SelectTyping();
                if(wire.Read()!=Ps2State.TypingSelected || !stillReady() || !Healthy()) return false;
                Step=Enabled;
                wire.Enable();
                writing=false;
                if(wire.Observe()!=Ps2State.TypingBlocked || !Keep() || !stillReady()) return false;
                map.Write(BlockedSince,Now);
                return true;
            } catch(Exception) {return false;}
            finally {writing=false;}
        }
        int Watch(Process worker)
        {
            map.Write(Guard,Now);
            map.Write(Ready,1);
            while(true) {
                bool dead=worker.HasExited;
                int step=Step;
                if(step==Done) return 0;
                bool fresh=BeatsFresh();
                if(dead || !fresh) {
                    map.Write(Retired,1);
                    if(step==Idle) return 0;
                    bool ok=false;
                    try {
                        bool blocked=wire.Observe()==Ps2State.TypingBlocked;
                        ok=Clear();
                        map.Write(Result,ok ? (blocked ? 2 : 1) : -1);
                        return ok ? 0 : 3;
                    } finally {
                        long since=map.ReadInt64(BlockedSince);
                        KeyboardDiagnostics.Write(worker.Id,"event=rescue cause="+(dead ? "worker_exited" : Failure)+
                            " result="+(ok ? "clear_confirmed" : "clear_unconfirmed")+
                            " duration_ms="+(since>0 ? Now-since : -1)+Timing);
                    }
                }
                if(step==Probe && map.ReadInt32(Ready)==1) {
                    if(wire.Observe()!=Ps2State.TypingSelected || !Clear()) {
                        map.Write(Retired,1); map.Write(Ready,-1);return 3;
                    }
                    map.Write(Ready,2);
                }
                map.Write(Guard,Now);
                Thread.Sleep(20);
            }
        }

        internal static int Rescue()
        {
            if(!Console.IsInputRedirected || !Console.IsOutputRedirected) return 2;
            try {
                string name=Console.ReadLine();
                using(var owner=Process.GetProcessById(int.Parse(Console.ReadLine())))
                using(var device=new Ps2Live {rescue=true}) {
                    string path=Console.ReadLine();
                    if(!name.StartsWith(@"Local\QDeck.Ps2.") || path!=Ps2Support.Target(Keyboards.Scan())) return 2;
                    device.shared=MemoryMappedFile.OpenExisting(name);
                    device.map=device.shared.CreateViewAccessor();
                    if(device.Step!=Idle || owner.HasExited) return 2;
                    device.Open(path);
                    return device.Watch(owner);
                }
            } catch(Exception) {return 3;}
            finally {KeyboardDiagnostics.Flush();}
        }

#if QDECK_PS2_LAB
        // Only the dedicated bench executable contains fault injection.
        internal void TerminateOwnGuard()
        {
            if(Step!=Enabled || !Healthy()) throw new InvalidOperationException();
            peer.Kill();
            if(!peer.WaitForExit(350) || peer.ExitCode!=-1) throw new InvalidOperationException();
        }
#endif

        public void Dispose()
        {
            if(disposed) return;
            disposed=true;
            try {
                if(!rescue && map!=null) {
                    if(!ClearObserved) {
                        if(map.ReadInt32(Retired)!=0 && !PeerDead) peer.WaitForExit(350);
                        PeerRestored=map.ReadInt32(Result)==2;
                        ClearObserved=Clear();
                    }
                    if(ClearObserved) Step=Done;
                    if(!PeerDead && ClearObserved) peer.WaitForExit(250);
                }
            } catch(Exception) {ClearObserved=false;}
            finally {
                if(wire!=null) wire.Invalidate();
                if(file!=null) file.Dispose();
                if(peer!=null) peer.Dispose();
                if(map!=null) map.Dispose();
                if(shared!=null) shared.Dispose();
            }
        }
    }
}
