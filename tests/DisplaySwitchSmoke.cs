using System;
using System.Collections.Generic;
using System.Linq;
using QDeck.Sampling;

// No reference to WindowsDisplayIo. A test cannot acquire real devices.
internal static class DisplaySwitchSmoke
{
    private sealed class MockIo : IDisplayIo
    {
        public int Sku = 48, Current = 1, Boot = 1, Hdmi, Dds = 1, Calls, Writes;
        public bool Protected, Pending, FailDrivers, FailWrite, Lost, RolledBack, BusyNow;
        public bool? Disable;
        public bool Busy() { return BusyNow; }
        public bool RestartPending() { return Pending; }
        public void SetPending(bool value) { Pending = value; }
        public bool EncryptionOff() { return !Protected; }
        public bool PrepareDrivers(bool value) { return true; }
        public bool ChangeDrivers(bool value) { Disable = value; return !FailDrivers; }
        public bool UndoDrivers() { return RolledBack = true; }
        public void Submit(int target)
        {
            Writes++;
            if (FailWrite) throw new Exception();
            if (!Lost && !Pending) Current = target;
        }
        public byte[] Query(int code)
        {
            Calls++;
            int[] data = new int[8];
            if (code == 513) { data[0] = 269; data[1] = Sku; }
            else if (code == 514) data[5] = Dds;
            else if (code == 515) { data[1] = Current; data[2] = Hdmi; data[3] = Boot; }
            else throw new Exception("Unexpected query");
            return data.SelectMany(x => BitConverter.GetBytes(x)).ToArray();
        }
    }
    static int checks;
    static void Check(bool passed)
    {
        checks++;
        if (!passed) throw new Exception("Failure at assertion " + checks);
    }
    static string Apply(MockIo io, string target, Action change = null)
    {
        var d = new DisplaySwitch(io);
        string query = "display " + io.Sku + " 269";
        string response = d.Execute(query.Split(' '));
        Check(response.StartsWith("ready ") && io.Writes == 0 && io.Disable == null);
        string[] args = (query + " " + target + " " + response.Split(' ')[1]).Split(' ');
        if (change != null) change();
        string result = d.Execute(args);
        Check(d.Execute(args) == "changed");
        return result;
    }
    static void Main()
    {
        string[] targets = { "hybrid", "discrete", "uma" };
        for (int sku=48; sku<=63; sku++)
        for (int current=1; current<=3; current++)
        for (int next=1; next<=3; next++)
        {
            var io = new MockIo { Sku=sku, Current=current, Boot=current };
            string result = Apply(io, targets[next-1]);
            bool legacy = sku < 52;
            bool change = current != next && !(legacy && current == 2 && next == 3);
            bool restart = change && (!legacy || current == 2 || next == 2);
            Check(io.Writes == (change ? 1 : 0));
            Check(io.Pending == restart);
            Check(result == (current == next ? "same" : !change ? "hybrid_first" :
                             restart ? "restart" : "verified"));
            Check(io.Disable == (change && legacy && (current == 3 || next == 3)
                                 ? (bool?)(next == 3) : null));
        }
        var hdmi = new MockIo { Hdmi=1 };
        Check(Apply(hdmi, "uma") == "hdmi" && hdmi.Writes == 0 && hdmi.Disable == null);
        var race = new MockIo();
        Check(Apply(race, "uma", () => race.Hdmi=1) == "changed" && race.Writes == 0);
        var stale = new MockIo();
        Check(Apply(stale, "uma", () => stale.Sku=49) == "identity" && stale.Writes == 0);
        var crypto = new MockIo { Protected=true };
        Check(Apply(crypto, "discrete") == "encrypted" && crypto.Writes == 0);
        var fail = new MockIo { FailDrivers=true };
        Check(Apply(fail, "uma") == "aborted" && fail.RolledBack && fail.Writes == 0);
        var lost = new MockIo { Lost=true };
        Check(Apply(lost, "uma") == "uncertain" && lost.RolledBack && lost.Writes == 1);
        var crash = new MockIo { FailWrite=true };
        Check(Apply(crash, "discrete") == "uncertain" && crash.Pending && crash.Writes == 1);
        var locked = new MockIo { BusyNow=true };
        Check(new DisplaySwitch(locked).Execute("display 48 269".Split(' ')) == "busy" && locked.Calls == 0);
        var dynamic = new MockIo { Dds=2 };
        Check(new DisplaySwitch(dynamic).Execute("display 48 269".Split(' ')) == "dynamic" && dynamic.Calls == 2);
        Console.WriteLine("Display switching: 144 transitions + fault cases passed, " + checks + " assertions");
    }
}
