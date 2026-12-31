using System;
using System.Threading;
using QDeck.Fans;

// Compiled only in the offline suite. Faults operate on the ordinal of an
// actual request, so Python must still perform preflight and both readbacks.
static class FanReplayHost
{
    static int Main(string[] args)
    {
        if (args.Length != 1 || !Console.IsInputRedirected) return 2;
        string scenario = args[0];
        var link = new ReplayLink { Channels = new byte[] { 255, 255 } };
        if (scenario == "initial-zero") link.Channels[0] = 0;
        if (scenario.StartsWith("pawnio", StringComparison.Ordinal))
        {
            using (var gate = new Mutex())
            {
                var ports = new PawnIoReplay {
                    LoseWrite = scenario == "pawnio-lost",
                    IgnoreWrite = scenario == "pawnio-ignored",
                    Fault = "empty"
                };
                // A read uses six calls and a write uses seven.
                if (scenario == "pawnio-empty") ports.FaultAt = 6;
                if (scenario == "pawnio-event") ports.StatusFlags = 0x20;
                if (scenario == "pawnio-status") ports.FaultAt = 2 * 6 + 7;
                if (scenario == "pawnio-release-status" || scenario == "pawnio-release-ignored")
                {
                    ports.FaultAt = 4 * 6 + 3 * 7;
                    if (scenario == "pawnio-release-ignored")
                        ports.OnExecute = delegate { ports.IgnoreWrite = ports.Calls == ports.FaultAt - 1; };
                }
                if (scenario == "pawnio-stale")
                {
                    ports.FaultAt = 2 * 6 + 7;
                    ports.Fault = "stale";
                }
                if (scenario == "pawnio-release-read") ports.FaultAt = 4 * 6 + 4 * 7 + 6;
                var protocol = new FanProtocol(new FanExchange(new PawnIoFanLink(ports, gate), 8));
                string request;
                while ((request = Console.ReadLine()) != null)
                    Console.WriteLine(protocol.Execute(request, CancellationToken.None));
                return 0;
            }
        }
        return Replay(scenario, link);
    }

    static int Replay(string scenario, ReplayLink link)
    {
        var protocol = new FanProtocol(new FanExchange(link, 8));
        PawnIoSession host = null;
        if (scenario == "release-busy-auto" || scenario == "release-busy-manual")
        {
            host = new PawnIoSession(link, delegate { return true; });
            protocol = new FanProtocol(host.Request);
        }
        if (scenario == "timeout-start") link.Busy = true;
        if (scenario == "timeout-input") link.OnStatus = delegate { link.Busy = true; };
        if (scenario == "timeout-exception") link.OnStatus = delegate { throw new TimeoutException(); };
        string deferred = null, line;
        int n = 0;
        while ((line = Console.ReadLine()) != null)
        {
            ++n;
            link.Fail = scenario == "lost" && n == 3 ? "lost" : null;
            int before = link.Polls;
            int delay = Array.IndexOf(new[] { "write-start", "write-input", "write-target", "write-finish" }, scenario);
            if (delay >= 0 && n == 3)
            {
                link.Busy = delay == 0;
                link.OnStatus = delegate { link.Busy = link.Polls - before >= delay; };
            }
            link.Contended = (scenario == "busy" && n == 3) || (scenario == "late" && n == 4)
                || (scenario == "retry-release" && n >= 4 && n <= 15) || (host != null && n == 7);
            // Firmware may already have reclaimed CPU when its release request was busy.
            if (scenario == "release-busy-auto" && n == 7) link.Channels[0] = 255;
            link.ReadyAfter = (scenario == "no-ready" && n == 5) || scenario == "timeout-receive" ? 8 : 0;
            link.Stale = scenario == "stale" && n == 1;
            string reply;
            try { reply = protocol.Execute(line, CancellationToken.None); }
            catch (FormatException) { return 3; }
            if (delay >= 0 && n == 3)
            {
                if (link.Polls - before != 8 + delay || link.Sends != (delay == 3 ? 1 : 0) || link.Locked)
                    return 6;
                link.Busy = false;
                link.OnStatus = null;
            }
            if (host != null && n == 10 && host.OwesRelease != (scenario == "release-busy-manual"))
                return 7;
            if (scenario.StartsWith("timeout-", StringComparison.Ordinal))
            {
                int expected = scenario == "timeout-start" ? 8 : scenario == "timeout-input" ? 9 :
                               scenario == "timeout-receive" ? 10 : 1;
                if (link.Polls != expected || link.Reads != 0 || link.Sends != 0 || link.Locked) return 5;
            }

            if (scenario == "hung" && n == 3) Thread.Sleep(60000);
            if ((scenario == "exit-write" && n == 3) || (scenario == "exit-release" && n == 8))
                return 4;
            if ((scenario == "late" && n == 3) || (scenario == "late-read" && n == 5)
                || (scenario == "retry-release" && n == 3) || scenario == "hold-" + n)
            {
                // Deliver the expired reply only after a new request arrives.
                deferred = reply;
                continue;
            }
            if (deferred != null)
            {
                Console.WriteLine(deferred);
                deferred = null;
            }
            if (scenario == "wrong-channel" && n == 3) reply = reply.Replace(" cpu ", " gpu ");
            if (scenario == "future" && n == 3) reply = "4 cpu Sent - 1";
            if (scenario == "bad-flag" && n == 3) reply = "3 cpu Sent - 0";
            if (scenario == "bad-completion" && n == 3) reply = "3 cpu StatusReadFailed - 0";
            if (scenario == "bad-read" && n == 1) reply = "1 cpu StatusReadFailed - 1";
            if (scenario == "invalid-zero" && n == 1) reply = "1 cpu IoError 0 0";
            if (scenario == "malformed" && n == 1) reply = "truncated";
            if (scenario == "exit-after-confirm" && n == 6)
            {
                Console.WriteLine(reply);
                return 5;
            }
            Console.WriteLine(reply);
        }
        return 0;
    }
}
