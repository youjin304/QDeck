using System;
using System.IO;
using System.Linq;
using QDeck.Desktop;

internal static class ConfigCheck
{
    private static void Check(bool value, string message)
    {
        if (!value) throw new Exception(message);
    }

    private static void Reject(Action action)
    {
        try { action(); }
        catch (InvalidOperationException) { return; }
        throw new Exception("Invalid curve change accepted");
    }

    private static void Main(string[] args)
    {
        var config = FanConfig.Read(args[0]);
        config.Write(args[1]);
        var loaded = FanConfig.Read(args[1]);
        Check(loaded.Mode == config.Mode, "mode changed");
        Check(loaded.Profiles.Count == config.Profiles.Count, "profile count changed");
        config.Mode = 0;
        Reject(delegate { config.Edit(0, 0, 44, 35, false); });
        config.Mode = FanConfig.Custom;
        config.Replace(0, FanConfig.Defaults(6));
        config.Edit(0, -1, 45.25, 29.75, false);
        Reject(delegate { config.Edit(0, -1, 46, 60, false); });
        config.SaveProfile("夜间 & 编译");
        config.Edit(0, 1, 46, 75, false);
        Check(!config.Matches(config.Selected), "edited curve still marked active");
        config.Apply(config.Selected);
        Check(config.Matches(config.Selected), "active profile not recognized");
        Check(config.Points(0)[1].Y == 29.75, "profile must be a snapshot");
        config.Edit(0, 1, 47, 33, false);
        config.SaveProfile("更新", config.Selected);
        config.Apply(config.Selected);
        Check(config.Points(0)[1].X == 47, "update failed");
        config.Write(args[2]);
        config.Write(args[2]);
        config.Write(args[2]);
        Check(File.Exists(args[2]+".bak"), "backup missing");
        var copy = FanConfig.Read(args[2]);
        copy.Apply(copy.Selected);
        Check(copy.Points(0)[1].Y == 33, "profile lost on reload");
        copy.Replace(1, copy.Points(0).Take(2));
        Reject(delegate { copy.Edit(1, 0, 0, 0, true); });
        copy.Replace(1, Enumerable.Range(0, 32).Select(n => new Knot(20+2*n, n)));
        Reject(delegate { copy.Edit(1, -1, 100, 0, false); });
    }
}
