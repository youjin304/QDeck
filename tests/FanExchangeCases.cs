using System;
using System.Threading;
using QDeck.Fans;

static class FanExchangeCases
{
    const FanChannel Cpu = FanChannel.Cpu, Gpu = FanChannel.Gpu;
    static readonly CancellationToken Run = CancellationToken.None;

    static void Check(bool ok, string what)
    {
        if (!ok) throw new Exception(what);
    }

    static void Expect(ExchangeResult result, ExchangeStatus status, byte? value = null, bool sent = false)
    {
        Check(result.Status == status && result.Value == value && result.MayHaveWritten == sent,
              "Expected " + status + ", got " + result.Status + ", value " + result.Value +
              ", may have written " + result.MayHaveWritten);
    }

    static void ReceiveTiming()
    {
        int sleeps = 0;
        var link = new ReplayLink { ReadyAfter = 3 };
        var bus = new FanExchange(link, 32, delegate { sleeps++; });
        Expect(bus.Read(Cpu, Run, true), ExchangeStatus.Read, 55);
        Check(link.OutputPolls == 4 && sleeps == 0 && link.Starts == 1, "early preflight response");
        Expect(bus.Read(Gpu, Run), ExchangeStatus.Read, 55);
        Check(link.OutputPolls == 4 && sleeps == 3, "ordinary read changed");

        sleeps = 0;
        link.ReadyAfter = 32;
        link.CanResync = false;
        var failed = bus.Read(Cpu, Run, true);
        Expect(failed, ExchangeStatus.Timeout);
        Check(link.OutputPolls == 32 && sleeps == 28 && link.Reads == 2, "preflight budget");
        Check(failed.TimeoutDetail.StartsWith("Receive:32:0:" + new string('0', 32) + ":"),
              "missing receive history");
        Expect(bus.Read(Gpu, Run, true), ExchangeStatus.Unresolved);
        Check(link.Starts == 3 && link.Sends == 0 && !link.Locked, "retried partial command");
    }

    static void Session()
    {
        var link = new ReplayLink { ReadyAfter = 500 };
        var bus = new FanExchange(link, 500);
        for (int n = 1; n <= 25; ++n)
        {
            var channel = n % 2 == 1 ? Cpu : Gpu;
            Expect(bus.Read(channel, Run), ExchangeStatus.Timeout);
            Check(link.OutputPolls == 500 && link.Selected == channel, "poll limit or wrong channel");
            Check(link.Reads == 0 && link.Exits == n && !link.Locked, "consumed stale data or held lock");
        }
        Check(link.Resyncs == 24, "incomplete read forgotten");
        link.ReadyAfter = 499;  // Last permitted poll.
        Expect(bus.Read(Gpu, Run), ExchangeStatus.Read, 55);
        Check(link.Reads == 1 && link.OutputPolls == 500, "last poll did not recover");
    }

    static void Zero()
    {
        var link = new ReplayLink { Data = 0 };
        var bus = new FanExchange(link, 3);
        Expect(bus.Read(Cpu, Run), ExchangeStatus.Read, 0);
        link.Fail = "receive";
        Expect(bus.Read(Cpu, Run), ExchangeStatus.IoError);
        link.Fail = null;
        link.Data = 255;
        Expect(bus.Read(Gpu, Run), ExchangeStatus.Read, 255);
        link.Data = 101;
        Expect(bus.Read(Gpu, Run), ExchangeStatus.InvalidData);
        Check(link.Resyncs == 1, "completed exchange should not require resync");
    }

    static void Stale()
    {
        var link = new ReplayLink { Stale = true };
        var bus = new FanExchange(link, 3);
        Expect(bus.Read(Cpu, Run), ExchangeStatus.UnexpectedOutput);
        Expect(bus.Write(Gpu, 55, Run), ExchangeStatus.UnexpectedOutput);
        Check(link.Starts == 0 && link.Reads == 0, "preexisting output consumed");
        link.Stale = false;
        link.ReadyAfter = 3;
        Expect(bus.Read(Cpu, Run), ExchangeStatus.Timeout);
        link.CanResync = false;
        link.ReadyAfter = 0;  // Late CPU reply happens to match GPU target.
        Expect(bus.Read(Gpu, Run), ExchangeStatus.Unresolved);
        Expect(bus.Write(Gpu, 55, Run), ExchangeStatus.Unresolved);
        Check(link.Starts == 1 && link.Reads == 0 && link.Sends == 0, "cross-channel leakage");
        link.CanResync = true;
        link.Data = 60;
        Expect(bus.Read(Gpu, Run), ExchangeStatus.Read, 60);
    }

    static void Faults()
    {
        foreach (string stage in new[] { "status", "start", "select", "receive", "disconnect" })
        {
            var link = new ReplayLink { Fail = stage };
            var bus = new FanExchange(link, 3);
            Expect(bus.Read(Cpu, Run), ExchangeStatus.IoError);
            Check(!link.Locked && link.Exits == 1 && link.Starts <= 1, stage);
            link.Fail = null;
            Expect(bus.Read(Cpu, Run), ExchangeStatus.Read, 55);
        }
        var busy = new ReplayLink { Contended = true };
        var session = new FanExchange(busy, 3);
        Expect(session.Write(Cpu, 70, Run), ExchangeStatus.Busy);
        Check(busy.Exits == 0 && busy.Polls == 0, "released unowned lock");
        busy.Contended = false;
        busy.Busy = true;
        Expect(session.Write(Cpu, 70, Run), ExchangeStatus.Timeout);
        Check(busy.Exits == 1 && busy.Polls == 3 && busy.Starts == 0, "input timeout");
    }

    static void LostReply()
    {
        foreach (string stage in new[] { "status", "start", "select", "send", "lost" })
        {
            var link = new ReplayLink { Fail = stage };
            var bus = new FanExchange(link, 3);
            bool sent = stage == "send" || stage == "lost";
            Expect(bus.Write(Cpu, 70, Run), stage == "lost" ? ExchangeStatus.Timeout :
                   ExchangeStatus.IoError, null, sent);
            Check(link.Sends == (sent ? 1 : 0) && link.Exits == 1, "unexpected resend");
            link.Fail = null;
            Expect(bus.Read(Cpu, Run), ExchangeStatus.Read, (byte)(sent ? 70 : 55));
        }
    }

    static void Cancel()
    {
        using (var cancel = new CancellationTokenSource())
        {
            var link = new ReplayLink();
            var bus = new FanExchange(link, 3);
            Expect(bus.Write(Cpu, 0, Run), ExchangeStatus.Sent, null, true);
            Expect(bus.Read(Cpu, Run), ExchangeStatus.Read, 0);
            link.OnStatus = delegate { if (link.Polls == 10) cancel.Cancel(); };
            Expect(bus.Write(Gpu, 45, cancel.Token), ExchangeStatus.Cancelled);
            Expect(bus.Write(Gpu, 45, cancel.Token), ExchangeStatus.Cancelled);
            Check(link.Sends == 1 && link.Enters == 3 && link.Exits == 3, "late target submitted");
            link.OnStatus = null;
            // A separate recovery request must not silently clear a partial transaction.
            link.CanResync = false;
            Expect(bus.Write(Cpu, 255, Run), ExchangeStatus.Unresolved);
            link.CanResync = true;
            Expect(bus.Write(Cpu, 255, Run), ExchangeStatus.Sent, null, true);
            link.Fail = "lost";
            Expect(bus.Write(Gpu, 255, Run), ExchangeStatus.Timeout, null, true);
            Check(link.Sends == 3 && !link.Locked, "interrupted release");
        }
    }

    static void Invalid()
    {
        var link = new ReplayLink();
        var bus = new FanExchange(link, 3);
        int rejected = 0;
        try { bus.Write(Cpu, 101, Run); } catch (ArgumentOutOfRangeException) { rejected++; }
        try { bus.Read((FanChannel)99, Run); } catch (ArgumentOutOfRangeException) { rejected++; }
        try { new FanExchange(link, 0); } catch (ArgumentOutOfRangeException) { rejected++; }
        Check(rejected == 3 && link.Enters == 0, "invalid operation");
    }

    static void Main(string[] args)
    {
        switch (args[0])
        {
            case "session": Session(); break;
            case "receive-timing": ReceiveTiming(); break;
            case "zero": Zero(); break;
            case "stale": Stale(); break;
            case "faults": Faults(); break;
            case "lost": LostReply(); break;
            case "cancel": Cancel(); break;
            case "invalid": Invalid(); break;
            default: throw new ArgumentException();
        }
    }
}
