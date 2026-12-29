using System;
using System.IO;
using QDeck.Sampling;

internal static class KeyboardDiagnosticsSmoke
{
    static void Check(bool condition) { if(!condition) throw new Exception("Keyboard diagnostics regression"); }
    static void Main()
    {
        Check(KeyboardDiagnostics.BeatFailure(1000,250,999)=="worker_heartbeat_timeout");
        Check(KeyboardDiagnostics.BeatFailure(1000,999,250)=="guard_heartbeat_timeout");
        Check(KeyboardDiagnostics.BeatFailure(1000,250,250)=="both_heartbeats_timeout");
        Check(KeyboardDiagnostics.BeatFailure(1000,1001,999)=="peer_clock_invalid");
        Check(KeyboardDiagnostics.StopReason(null)=="pipe_closed");
        Check(KeyboardDiagnostics.StopReason("stop:shortcut")=="user_shortcut");
        Check(KeyboardDiagnostics.StopReason("stop:button")=="user_button");
        Check(KeyboardDiagnostics.StopReason("stop:ack_timeout")=="worker_ack_timeout");
        Check(KeyboardDiagnostics.StopReason("stop:queue_full")=="ui_queue_full");
        Check(KeyboardDiagnostics.StopReason("stop:shutdown")=="app_shutdown");
        Check(KeyboardDiagnostics.StopReason("stop:auto_off")=="auto_off");
        Check(KeyboardDiagnostics.StopReason("stop:pulse_timeout")=="ui_sender_timeout");
        Check(KeyboardDiagnostics.StopReason("stop:report_timeout")=="worker_report_timeout");
        Check(KeyboardDiagnostics.StopReason("stop:unknown\nuntrusted")==null);
        string dir=Path.GetFullPath("logs"), path=Path.Combine(dir,"keyboard.log");
        string full=new String('x',KeyboardDiagnostics.Limit);
        KeyboardDiagnostics.Append(dir,full);
        KeyboardDiagnostics.Append(dir,"first");
        Check(File.ReadAllText(path)=="first" && File.ReadAllText(path+".1")==full);
        KeyboardDiagnostics.Append(dir,full);
        Check(File.ReadAllText(path+".1")=="first" && Directory.GetFiles(dir).Length==2);
    }
}
