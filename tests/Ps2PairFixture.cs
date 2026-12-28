using System;
using System.IO;

// Compile only with Ps2PairCheck.cs. Each simulated endpoint is a private
// temporary file. No HID libraries, service calls or real queries are linked.
internal static class Ps2DescriptorCheck
{
    internal static string FindControl() { return "fixture"; }

    internal static void WithVerifiedControl(Action<FileStream> inspect,string expected)
    {
        string mode=Environment.GetCommandLineArgs()[1];
        bool peer=mode=="--peer" || mode=="--held-peer";
        if (expected!=FindControl() || (peer && File.Exists("changed"))) throw new IOException();
        string name=peer ? "peer" : "standby";
        if (peer && !File.Exists("standby")) throw new IOException();
        using (var handle=new FileStream(name,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.None,
                                         4096,FileOptions.DeleteOnClose))
            inspect(handle);
    }
}

internal static class Ps2Query
{
    internal const int IdleMilliseconds=50;
    internal static string QueryHeld(FileStream handle,string path)
    {
        bool peer=Path.GetFileName(handle.Name)=="peer";
        bool after=handle.Position!=0;
        if (path!="fixture" || (after && File.Exists("peer"))) throw new IOException();
        handle.WriteByte(1);
        File.AppendAllText("trace",peer ? "P" : after ? "A" : "B");
        if (File.Exists("idle-change") && handle.Position==6) return "changed";
        if (File.Exists("held-failure") && Environment.GetCommandLineArgs()[1]=="--held-peer")
            throw new IOException();
        if (peer && File.Exists("failed")) throw new IOException();
        if ((peer && File.Exists("different")) || (after && File.Exists("late"))) return "changed";
        return "stable";
    }
}
