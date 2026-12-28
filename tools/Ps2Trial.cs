using System;
using System.Diagnostics;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Reflection;
using System.Threading;
using QDeck.Sampling;

// Preview only. The only transport in this binary is the synthetic report
// cache. The first 8 bytes are reserved by Ps2Reports. No Windows HID calls.
internal static class Ps2Trial
{
    const string StopName=@"Local\QDeck.Ps2Trial.Stop.5371";
    const string CrashName=@"Local\QDeck.Ps2Trial.Crash.5371.";
    const int WorkerBeat=8, GuardBeat=16, Deadline=24, Active=32, Cancel=33;
    const int Duration=3000;
    static readonly string Target=Keyboards.Identity(new[]{
        new KeyboardNode {Id="SIMULATED-COL02",Group="QDeck.Ps2Trial"}
    });
    static long Now() { return Stopwatch.GetTimestamp()/(Stopwatch.Frequency/1000); }
    static string Name(Guid id) { return @"Local\QDeck.Ps2Trial."+id.ToString("N"); }
    static string Journal(Guid id)
    {
        return Path.Combine(Path.GetTempPath(),"QDeck-Ps2Trial-"+id.ToString("N")+".pending");
    }

    static Ps2Protocol Board(MemoryMappedViewAccessor view,Guid id)
    {
        var slot=new Ps2Reports {Map=view,Journal=Journal(id)};
        // The map lifetime is unique to this simulation, never a hardware ID.
        return new Ps2Protocol(()=>Target,()=>id,r=>Ps2Reports.Transfer(slot.Exchange(r)));
    }

    static void Report(string line)
    {
        try { Console.WriteLine(line); Console.Out.Flush(); }
        catch (IOException) { /* A closed UI must not prevent recovery. */ }
    }

    static int Worker(Guid id)
    {
        using (var memory=MemoryMappedFile.OpenExisting(Name(id)))
        using (var view=memory.CreateViewAccessor())
        using (var stop=EventWaitHandle.OpenExisting(StopName)) {
            string ready=Console.ReadLine();
            var session=new Ps2Session(Board(view,id),Target,Journal(id),id);
            long deadline=view.ReadInt64(Deadline);
            if (deadline<=Now() || deadline-Now()>Duration) return 2;
            var result=session.Monitor(ready,()=>{
                long guard=view.ReadInt64(GuardBeat), now=Now();
                view.Write(WorkerBeat,now);
                if (stop.WaitOne(0) || view.ReadByte(Cancel)!=0 || now>=deadline ||
                    !KeyboardTiming.Fresh(now,guard)) return false;
                if (view.ReadByte(0)==1) view.Write(Active,(byte)1);
                return true;
            },ms=>{ Thread.Sleep(ms); return Now()<deadline+2000; });
            return result==Ps2Result.Restored ? 0 : 3;
        }
    }

    static int Run(Guid id,EventWaitHandle stop)
    {
        using (var crash=new EventWaitHandle(false,EventResetMode.ManualReset,
                                             CrashName+Process.GetCurrentProcess().Id))
        using (var memory=MemoryMappedFile.CreateNew(Name(id),40))
        using (var view=memory.CreateViewAccessor()) {
            var rescue=new Ps2Recovery(()=>Board(view,id),Target,Journal(id),id,id);
            string ready=rescue.Prepare();
            if (ready==null) return 2;
            var info=new ProcessStartInfo(Assembly.GetExecutingAssembly().Location,"--worker "+id.ToString("N")) {
                UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true
            };
            using (var child=Process.Start(info)) {
                string reason="timeout";
                var input=new Thread(()=>{
                    try { Console.ReadLine(); } catch (IOException) { }
                    try { stop.Set(); } catch (ObjectDisposedException) { }
                }) {IsBackground=true};
                input.Start();
                long start=Now(), deadline=start+Duration;
                bool active=false;
                int last=-1;
                try {
                    view.Write(GuardBeat,start);
                    view.Write(Deadline,deadline);
                    child.StandardInput.WriteLine(ready);
                    child.StandardInput.Close();
                    while (true) {
                        long worker=view.ReadInt64(WorkerBeat), now=Now();
                        if (stop.WaitOne(0)) { reason="manual"; break; }
                        if (now>=deadline) break;
                        if (child.HasExited || !KeyboardTiming.Fresh(now,worker==0 ? start : worker)) {
                            reason="lost"; break;
                        }
                        view.Write(GuardBeat,now);
                        if (view.ReadByte(Active)!=0) {
                            active=true;
                            int left=(int)((deadline-now+999)/1000);
                            if (left!=last) { Report("active "+left); last=left; }
                            if (crash.WaitOne(0)) {
                                child.Kill();
                                child.WaitForExit(1000);
                                reason="crash";
                                break;
                            }
                        }
                        Thread.Sleep(20);
                    }
                } finally {
                    view.Write(Cancel,(byte)1);
                    stop.Set();
                }
                var result=rescue.Restore(ms=>{ Thread.Sleep(ms); return Now()<deadline+2500; });
                if (!child.WaitForExit(2000) || result!=Ps2Result.Restored ||
                    File.Exists(Journal(id)) || Board(view,id).Observe()!=Ps2State.Clear) return 3;
                if (!active && reason!="manual") return 3;
                Report("restored "+reason);
                return 0;
            }
        }
    }

    static int Main(string[] args)
    {
        try {
            if (args.Length==1 && args[0]=="--restore") {
                using (var stop=EventWaitHandle.OpenExisting(StopName)) return stop.Set() ? 0 : 3;
            }
            int owner;
            if (args.Length==2 && args[0]=="--simulate-crash" && Int32.TryParse(args[1],out owner) && owner>0) {
                // This number selects only a local simulation event. The guard
                // owns and terminates its own synthetic worker, never that PID.
                using (var signal=EventWaitHandle.OpenExisting(CrashName+owner)) return signal.Set() ? 0 : 3;
            }
            if (!Console.IsInputRedirected || !Console.IsOutputRedirected) return 2;
            Guid id;
            if (args.Length==2 && args[0]=="--worker" && Guid.TryParseExact(args[1],"N",out id) &&
                id!=Guid.Empty) return Worker(id);
            if (args.Length!=1 || args[0]!="--simulate") return 2;
            bool created;
            using (var stop=new EventWaitHandle(false,EventResetMode.ManualReset,StopName,out created))
                return created ? Run(Guid.NewGuid(),stop) : 2;
        } catch (Exception e) { Console.Error.WriteLine(e.GetType().Name); return 3; }
    }
}
