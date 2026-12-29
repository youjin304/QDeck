using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading;

namespace QDeck.Sampling
{
    // One bounded queue per process. Never wait for a file or another process
    // on a heartbeat, device notification or recovery path.
    internal static class KeyboardDiagnostics
    {
        internal const int Limit = 256 * 1024;
        static readonly Queue<string> pending = new Queue<string>();
        static readonly ManualResetEvent idle = new ManualResetEvent(true);
        static bool running;

        internal static string BeatFailure(long now,long worker,long guard)
        {
            if(worker>now || guard>now) return "peer_clock_invalid";
            if(!KeyboardTiming.Fresh(now,worker))
                return KeyboardTiming.Fresh(now,guard) ? "worker_heartbeat_timeout" : "both_heartbeats_timeout";
            return "guard_heartbeat_timeout";
        }

        // Do not log the pipe itself. Only these non-numeric stop tokens are
        // understood, and all of them terminate the lease just like EOF.
        internal static string StopReason(string line)
        {
            switch (line) {
                case null: return "pipe_closed";
                case "stop:button": return "user_button";
                case "stop:shortcut": return "user_shortcut";
                case "stop:auto_off": return "auto_off";
                case "stop:shutdown": return "app_shutdown";
                case "stop:ack_timeout": return "worker_ack_timeout";
                case "stop:queue_full": return "ui_queue_full";
                case "stop:pulse_timeout": return "ui_sender_timeout";
                case "stop:report_timeout": return "worker_report_timeout";
                default: return null;
            }
        }

        internal static void Write(int worker,string fields)
        {
            try {
                string line=DateTimeOffset.Now.ToString("yyyy-MM-dd HH:mm:ss.fff zzz",CultureInfo.InvariantCulture)
                    +" worker="+worker+" "+fields+Environment.NewLine;
                lock(pending) {
                    if(pending.Count>=32) pending.Dequeue();
                    pending.Enqueue(line);
                    if(running) return;
                    idle.Reset();
                    running=ThreadPool.QueueUserWorkItem(Drain);
                    if(!running) idle.Set();
                }
            } catch(Exception) { }
        }

        static void Drain(object unused)
        {
            while(true) {
                string line;
                lock(pending) {
                    if(pending.Count==0) {running=false;idle.Set();return;}
                    line=pending.Dequeue();
                }
                try {
                    string local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                    if(String.IsNullOrEmpty(local)) continue;
                    string dir=Path.Combine(local,"QDeck","Keyboard");
                    using(var mutex=new Mutex(false,@"Local\QDeck.Keyboard.Diagnostics")) {
                        try { if(!mutex.WaitOne(150)) continue; }
                        catch(AbandonedMutexException) { }
                        try { Append(dir,line); } finally { mutex.ReleaseMutex(); }
                    }
                } catch(Exception) { }
            }
        }

        static bool Link(string path)
        {
            try { return (File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0; }
            catch(FileNotFoundException) { return false; }
            catch(DirectoryNotFoundException) { return false; }
        }

        internal static void Append(string dir,string line)
        {
            if(Link(Path.GetDirectoryName(dir)) || Link(dir)) return;
            Directory.CreateDirectory(dir);
            string path=Path.Combine(dir,"keyboard.log"), backup=path+".1";
            if(Link(path) || Link(backup)) return;
            byte[] bytes=Encoding.UTF8.GetBytes(line);
            if(bytes.Length>Limit) return;
            if(File.Exists(path) && new FileInfo(path).Length+bytes.Length>Limit) {
                if(File.Exists(backup)) File.Replace(path,backup,null);
                else File.Move(path,backup);
            }
            using(var file=new FileStream(path,FileMode.Append,FileAccess.Write,FileShare.Read))
                file.Write(bytes,0,bytes.Length);
        }

        // Only after releasing devices and reporting the result to the UI.
        internal static void Flush() { try { idle.WaitOne(200); } catch(Exception) { } }
    }
}
