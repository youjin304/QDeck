using System;
using System.Diagnostics;
using System.IO;
using System.Threading;

namespace QDeck.Sampling
{
    // Never own driver handles in the process that supervises the session.
    // A crash closes the only writer. A suspended relay cannot renew the
    // worker lease because the original UI timestamps pass through unchanged.
    internal static class GuardSupervisor
    {
        internal static int Run(string[] args,int pid)
        {
            string worker=args[0]+"-worker "+pid+(args.Length==3 ? " "+args[2] : "");
            var info=new ProcessStartInfo(Process.GetCurrentProcess().MainModule.FileName,worker) {
                UseShellExecute=false, CreateNoWindow=true,
                RedirectStandardInput=true, RedirectStandardOutput=true
            };
            try {
                using (var parent=Process.GetProcessById(pid))
                using (var child=Process.Start(info)) {
                    var input=child.StandardInput;
                    input.AutoFlush=true;
                    var forward=new Thread(delegate() {
                        try {
                            string pulse;
                            while ((pulse=Console.ReadLine())!=null) input.WriteLine(pulse);
                        } catch (IOException) { }
                        catch (ObjectDisposedException) { }
                        finally {
                            try { input.Close(); } catch (IOException) { }
                        }
                    }) { IsBackground=true };
                    forward.Start();
                    var output=child.StandardOutput;
                    var response=output.ReadLineAsync();
                    var clock=Stopwatch.StartNew();
                    long closing=-1;
                    while (true) {
                        if (response.Wait(100)) {
                            string message=response.Result;
                            if (message==null) break;
                            Console.WriteLine(message);
                            Console.Out.Flush();
                            if (!Live(message)) return 0;
                            response=output.ReadLineAsync();
                        }
                        if (!forward.IsAlive || parent.HasExited) {
                            if (closing<0) closing=clock.ElapsedMilliseconds;
                            if (clock.ElapsedMilliseconds-closing>=1500) {
                                if (!child.HasExited) child.Kill();
                                break;
                            }
                        }
                    }
                }
            }
            catch (Exception) { }
            try { Console.WriteLine("unconfirmed"); } catch (IOException) { }
            return 3;
        }

        internal static bool Live(string line)
        {
            return line=="waiting" || line=="standby" || line=="pending" || line=="arming" ||
                   line=="renewed" || line=="trial" || line=="locked" || line.StartsWith("keyboard:");
        }
    }
}
