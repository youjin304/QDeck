using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Reflection;

using System.Threading;
using System.Threading.Tasks;

// The parent holds one standby handle. A forced-exit child must finish its
// fixed query and release the QDeck mutex before signalling from inside the
// open-handle scope. The parent never accepts a PID from the caller.
internal static class Ps2PairCheck
{
    static string RunPeer(string path,bool forced)
    {
        var info=new ProcessStartInfo(Assembly.GetExecutingAssembly().Location,forced ? "--held-peer" : "--peer") {
            UseShellExecute=false, CreateNoWindow=true, RedirectStandardInput=true,
            RedirectStandardOutput=true, RedirectStandardError=true
        };
        using (var peer=Process.Start(info)) {
            try {
                var output=peer.StandardOutput.ReadLineAsync();
                var error=peer.StandardError.ReadToEndAsync();
                peer.StandardInput.WriteLine(path);
                peer.StandardInput.Flush();
                if (!forced) peer.StandardInput.Close();
                if (!output.Wait(6000)) throw new TimeoutException("No peer acknowledgement");
                string line=output.Result;
                string prefix=forced ? "peer-held " : "peer-state ";
                if (line==null || !line.StartsWith(prefix,StringComparison.Ordinal)) {
                    if (peer.WaitForExit(1000) && peer.ExitCode!=0)
                        throw new InvalidOperationException("Peer failed: "+error.Result.Trim());
                    throw new InvalidDataException("Missing peer confirmation");
                }
                string state=line.Substring(prefix.Length);
                if (forced) {
                    if (peer.HasExited) throw new InvalidOperationException("Peer exited before termination");
                    peer.Kill();
                }
                if (!peer.WaitForExit(6000)) throw new TimeoutException("Peer did not finish");
                if (peer.ExitCode!=(forced ? -1 : 0))
                    throw new InvalidOperationException("Unexpected peer exit "+peer.ExitCode);
                Console.WriteLine("peer pid={0} mode={1} exited={2} {3}",peer.Id,
                    forced ? "forced" : "normal",peer.ExitCode,state);
                return state;
            } finally {
                if (!peer.HasExited) {
                    peer.StandardInput.Close();
                    if (!peer.WaitForExit(1000)) {
                        peer.Kill();
                        peer.WaitForExit(1000);
                    }
                }
            }
        }
    }

    static int Peer(bool hold)
    {
        if (!Console.IsInputRedirected) return 2;
        string expected=Console.ReadLine();
        if (String.IsNullOrEmpty(expected)) return 2;
        string state=null;
        var pipe=Console.Out;
        Console.SetOut(TextWriter.Null);
        Ps2DescriptorCheck.WithVerifiedControl(h=>{
            state=Ps2Query.QueryHeld(h,expected);
            if (hold) {
                pipe.WriteLine("peer-held "+state);
                pipe.Flush();
                // EOF if the parent exits. A timeout is never counted as a kill.
                Task.Factory.StartNew(()=>Console.ReadLine()).Wait(10000);
                GC.KeepAlive(h);
            }
        },expected);
        if (hold) return 3;
        pipe.WriteLine("peer-state "+state);
        return 0;
    }

    static int Main(string[] args)
    {
        if (!Environment.Is64BitProcess || !Console.IsOutputRedirected || args.Length!=1) return 2;
        try {
            if (args[0]=="--peer" || args[0]=="--held-peer") return Peer(args[0]=="--held-peer");
            bool endurance=args[0]=="--endurance";
            if (!endurance && args[0]!="--pair") return 2;
            string path=Ps2DescriptorCheck.FindControl();
            int pid=Process.GetCurrentProcess().Id;
            Ps2DescriptorCheck.WithVerifiedControl(held=>{
                var elapsed=Stopwatch.StartNew();
                string before=Ps2Query.QueryHeld(held,path);
                Console.WriteLine("standby pid={0} before {1}",pid,before);
                for (int round=1;round<=(endurance ? 6 : 1);round++) {
                    if (round==5) {
                        Console.WriteLine("idle start ms={0}",Ps2Query.IdleMilliseconds);
                        Console.Out.Flush();
                        var idle=Stopwatch.StartNew();
                        Thread.Sleep(Ps2Query.IdleMilliseconds);
                        if (idle.ElapsedMilliseconds>Ps2Query.IdleMilliseconds+15000)
                            throw new TimeoutException("Unexpected pause; stopping");
                        if (Ps2Query.QueryHeld(held,path)!=before)
                            throw new InvalidDataException("Standby state changed during idle");
                        Console.WriteLine("standby pid={0} idle check passed ms={1}",pid,idle.ElapsedMilliseconds);
                    }
                    if (RunPeer(path,round%2==0)!=before) throw new InvalidDataException("Peer state differs");
                    string after=Ps2Query.QueryHeld(held,path);
                    Console.WriteLine("standby pid={0} round={1} elapsed_ms={2} {3}",pid,round,
                        elapsed.ElapsedMilliseconds,after);
                    if (after!=before) throw new InvalidDataException("Standby state changed");
                }
            },path);
            Console.WriteLine(endurance ? "PASS retained handle, 3 normal, 3 forced, idle, 14 matching queries" :
                                          "PASS retained handle, peer exited, three matching queries");
            return 0;
        } catch (Win32Exception error) {
            Console.Error.WriteLine("{0} (Win32 {1})",error.Message,error.NativeErrorCode);
            return 1;
        } catch (Exception error) {
            Console.Error.WriteLine(error.Message);
            return 1;
        }
    }
}
