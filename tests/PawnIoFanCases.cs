using System;
using System.Threading;
using QDeck.Fans;

static class PawnIoFanCases
{
    static readonly CancellationToken Run = CancellationToken.None;
    const FanChannel Cpu = FanChannel.Cpu, Gpu = FanChannel.Gpu;

    static void Check(bool ok, string reason)
    {
        if (!ok) throw new Exception(reason);
    }

    static void Expect(ExchangeResult result, ExchangeStatus status, bool submitted = false, byte? data = null)
    {
        Check(result.Status == status && result.MayHaveWritten == submitted && result.Value == data,
              "Expected " + status + ", received " + result.Status + " / " + result.MayHaveWritten + " / " + result.Value);
    }

    static FanExchange Session(PawnIoReplay ports, Mutex gate)
    {
        return new FanExchange(new PawnIoFanLink(ports, gate), 3);
    }

    // Checking from the calling thread would allow recursive mutex acquisition.
    static bool Available(Mutex gate)
    {
        bool acquired = false;
        var observer = new Thread(delegate()
        {
            acquired = gate.WaitOne(0);
            if (acquired) gate.ReleaseMutex();
        });
        observer.Start();
        observer.Join();
        return acquired;
    }

    static void Sequence(Mutex gate)
    {
        var ports = new PawnIoReplay { BusyPolls = 2 };
        ports.OnExecute = delegate { Check(!Available(gate), "unlocked port operation"); };
        var session = Session(ports, gate);
        Expect(session.Write(Cpu, 0, Run), ExchangeStatus.Sent, true);
        Check(ports.Calls == 9 && ports.Duty[0] == 0 && ports.Duty[1] == 255, "write order");
        Expect(session.Write(Gpu, 100, Run), ExchangeStatus.Sent, true);
        Expect(session.Read(Cpu, Run), ExchangeStatus.Read, false, 0);
        Expect(session.Read(Gpu, Run), ExchangeStatus.Read, false, 100);
        Expect(session.Write(Gpu, 255, Run), ExchangeStatus.Sent, true);
        Expect(session.Read(Gpu, Run), ExchangeStatus.Read, false, 255);
        Check(ports.Calls == 41 && ports.Sends == 3 && ports.Receives == 3, "unexpected transfer count");
    }

    static void InvalidReads(Mutex gate)
    {
        foreach (string fault in new[] { "failed", "disconnect", "empty", "extra", "wide", "untouched" })
        {
            var ports = new PawnIoReplay { Fault = fault, FaultAt = 6 };
            ports.Duty[0] = 0;
            var session = Session(ports, gate);
            Expect(session.Read(Cpu, Run), ExchangeStatus.IoError);
            Expect(session.Read(Gpu, Run), ExchangeStatus.Unresolved);
            Check(ports.Calls == 6 && Available(gate), fault);
        }
        var invalid = new PawnIoReplay();
        invalid.Duty[1] = 101;
        Expect(Session(invalid, gate).Read(Gpu, Run), ExchangeStatus.InvalidData);
    }

    static void WriteFailures(Mutex gate)
    {
        // status / command / status / address / status / value / final status
        for (int stage = 1; stage <= 7; ++stage)
        {
            var ports = new PawnIoReplay { FaultAt = stage, Fault = "failed" };
            var session = Session(ports, gate);
            Expect(session.Write(Cpu, 44, Run), ExchangeStatus.IoError, stage >= 6);
            Check(ports.Sends == (stage >= 6 ? 1 : 0) && ports.Calls == stage && Available(gate), "phase " + stage);
            if (stage == 1)
                Expect(session.Read(Gpu, Run), ExchangeStatus.Read, false, 255);
            else
            {
                Expect(session.Write(Gpu, 255, Run), ExchangeStatus.Unresolved);
                Check(ports.Calls == stage, "retried an incomplete command");
            }
        }
        var wrongCount = new PawnIoReplay { FaultAt = 6, Fault = "extra" };
        Expect(Session(wrongCount, gate).Write(Cpu, 55, Run), ExchangeStatus.IoError, true);
    }

    static void Completion(Mutex gate)
    {
        foreach (string fault in new[] { "timeout", "busy", "stale" })
        {
            var ports = new PawnIoReplay { FaultAt = 7, Fault = fault };
            var session = Session(ports, gate);
            Expect(session.Write(Cpu, 60, Run),
                   fault == "stale" ? ExchangeStatus.UnexpectedOutput : ExchangeStatus.Timeout, true);
            Expect(session.Read(Gpu, Run), ExchangeStatus.Unresolved);
            Check(ports.Calls == (fault == "busy" ? 9 : 7) && ports.Sends == 1 && ports.Duty[0] == 60, fault);
        }
    }

    static void SystemEvents(Mutex gate)
    {
        foreach (byte flags in new byte[] { 0x10, 0x20, 0x40, 0x71 })
        {
            var ports = new PawnIoReplay { StatusFlags = flags };
            var session = Session(ports, gate);
            Expect(session.Read(Cpu, Run), ExchangeStatus.Busy);
            Expect(session.Write(Gpu, 45, Run), ExchangeStatus.Busy);
            Check(ports.Calls == 2 && ports.Receives == 0 && ports.Sends == 0 && Available(gate),
                  "polled or touched data while system was pending");
            ports.StatusFlags = 0;
            Expect(session.Read(Gpu, Run), ExchangeStatus.Read, false, 255);
        }

        // A notification in the middle of a transaction must not strand a half-command.
        var during = new PawnIoReplay();
        during.OnExecute = delegate { if (during.Calls == 3) during.StatusFlags = 0x20; };
        var bus = Session(during, gate);
        Expect(bus.Write(Cpu, 50, Run), ExchangeStatus.Sent, true);
        Expect(bus.Read(Gpu, Run), ExchangeStatus.Busy);
        Check(during.Calls == 8 && during.Sends == 1, "ignored pending event at command boundary");
    }

    static void MissingStatus(Mutex gate)
    {
        var ports = new PawnIoReplay { FaultAt = 7, Fault = "empty" };
        var session = Session(ports, gate);
        ports.OnExecute = delegate
        {
            if (ports.Calls == 8)
            {
                Check(!Available(gate), "released before status completion");
                ports.BusyPolls = 1; // Last permitted poll will be clear.
            }
        };
        Expect(session.Write(Cpu, 45, Run), ExchangeStatus.StatusReadFailed, true);
        Check(ports.Calls == 9 && ports.Sends == 1 && ports.Receives == 0 && Available(gate),
              "resent target or exceeded budget");
        Expect(session.Write(Cpu, 255, Run), ExchangeStatus.Sent, true);
        Expect(session.Write(Gpu, 255, Run), ExchangeStatus.Sent, true);
        Expect(session.Read(Cpu, Run), ExchangeStatus.Read, false, 255);
        Expect(session.Read(Gpu, Run), ExchangeStatus.Read, false, 255);
        Check(ports.Sends == 3, "target repeated");

        var last = new PawnIoReplay { FaultAt = 7, Fault = "empty" };
        var limited = new FanExchange(new PawnIoFanLink(last, gate), 1);
        Expect(limited.Write(Cpu, 45, Run), ExchangeStatus.IoError, true);
        Expect(limited.Read(Gpu, Run), ExchangeStatus.Unresolved);
        Check(last.Calls == 7, "extended the original poll limit");
    }

    static void MissingThenFault(Mutex gate)
    {
        foreach (string fault in new[] { "empty", "failed", "disconnect", "wide", "extra",
                                         "busy", "timeout", "stale", "pending" })
        {
            var ports = new PawnIoReplay { FaultAt = 7, Fault = "empty" };
            ports.OnExecute = delegate
            {
                if (ports.Calls != 8) return;
                if (fault == "pending") ports.StatusFlags = 0x40;
                else { ports.FaultAt = 8; ports.Fault = fault; }
            };
            var session = Session(ports, gate);
            var expected = fault == "stale" ? ExchangeStatus.UnexpectedOutput :
                           fault == "timeout" ? ExchangeStatus.Timeout : ExchangeStatus.IoError;
            Expect(session.Write(Cpu, 45, Run), expected, true);
            Expect(session.Read(Cpu, Run), ExchangeStatus.Unresolved);
            Expect(session.Write(Gpu, 255, Run), ExchangeStatus.Unresolved);
            Check(ports.Calls == (fault == "busy" ? 9 : 8) && ports.Sends == 1 && Available(gate), fault);
        }
        foreach (int stage in new[] { 1, 3, 5 })
        {
            var ports = new PawnIoReplay { FaultAt = stage, Fault = "empty" };
            var session = Session(ports, gate);
            Expect(session.Write(Cpu, 45, Run), ExchangeStatus.IoError);
            Check(ports.Calls == stage && ports.Sends == 0, "retried a pre-submit failure");
            if (stage > 1) Expect(session.Read(Gpu, Run), ExchangeStatus.Unresolved);
        }
    }

    static void CancelReceive(Mutex gate)
    {
        foreach (int stage in new[] { 4, 5, 6 })
        using (var stop = new CancellationTokenSource())
        {
            var ports = new PawnIoReplay();
            ports.Duty[0] = 51;
            ports.OnExecute = delegate { if (ports.Calls == stage) stop.Cancel(); };
            var session = Session(ports, gate);
            Expect(session.Read(Cpu, stop.Token), ExchangeStatus.Cancelled);
            Check(ports.Receives == 1 && ports.Calls == 6 && Available(gate), "unfinished cancelled read");
            Expect(session.Read(Gpu, Run), ExchangeStatus.Read, false, 255);
        }
        using (var stop = new CancellationTokenSource())
        {
            var ports = new PawnIoReplay { DelayOutput = true };
            ports.OnExecute = delegate { if (ports.Calls == 4) stop.Cancel(); };
            var session = Session(ports, gate);
            Expect(session.Read(Cpu, stop.Token), ExchangeStatus.Timeout);
            ports.DelayOutput = false;
            Expect(session.Read(Gpu, Run), ExchangeStatus.Unresolved);
            Check(ports.Receives == 0 && ports.Calls == 7, "unverified reply consumed");
        }
    }

    static void Delayed(Mutex gate)
    {
        var ports = new PawnIoReplay { Stale = true };
        var session = Session(ports, gate);
        Expect(session.Read(Cpu, Run), ExchangeStatus.UnexpectedOutput);
        Check(ports.Calls == 1, "drained stray data");
        ports.Stale = false;
        ports.DelayOutput = true;
        Expect(session.Read(Cpu, Run), ExchangeStatus.Timeout);
        ports.DelayOutput = false;
        Expect(session.Read(Gpu, Run), ExchangeStatus.Unresolved);
        Check(ports.Receives == 0 && ports.Calls == 8, "consumed late data");
    }

    static void Gate(Mutex gate)
    {
        var ports = new PawnIoReplay();
        var link = new PawnIoFanLink(ports, gate);
        var session = new FanExchange(link, 3);
        Check(!link.TryStart(true) && link.TryEnter(), "unowned operation or failed acquisition");
        try { Check(!link.TrySend(101) && !link.TrySelect((FanChannel)2), "invalid input"); }
        finally { link.Exit(); }

        using (var owned = new ManualResetEvent(false))
        using (var stop = new ManualResetEvent(false))
        {
            var other = new Thread(delegate()
            {
                gate.WaitOne();
                owned.Set();
                stop.WaitOne(); // intentionally abandon an unnamed test mutex
            });
            other.Start();
            owned.WaitOne();
            try { Expect(session.Write(Cpu, 10, Run), ExchangeStatus.Busy); }
            finally { stop.Set(); other.Join(); }
        }
        Expect(session.Read(Gpu, Run), ExchangeStatus.Unresolved);
        Expect(session.Write(Cpu, 255, Run), ExchangeStatus.Unresolved);
        Check(ports.Calls == 0, "touched an unowned or abandoned link");
    }

    static void Cancel(Mutex gate)
    {
        using (var stop = new CancellationTokenSource())
        {
            var ports = new PawnIoReplay();
            var session = Session(ports, gate);
            ports.OnExecute = delegate { if (ports.Calls == 5) stop.Cancel(); };
            Expect(session.Write(Gpu, 55, stop.Token), ExchangeStatus.Cancelled);
            Expect(session.Read(Cpu, Run), ExchangeStatus.Unresolved);
            Check(ports.Sends == 0 && ports.Calls == 5, "sent after cancellation");
        }
    }

    static void Main(string[] args)
    {
        using (var gate = new Mutex())
        {
            switch (args[0])
            {
                case "sequence": Sequence(gate); break;
                case "reads": InvalidReads(gate); break;
                case "writes": WriteFailures(gate); break;
                case "completion": Completion(gate); break;
                case "system": SystemEvents(gate); break;
                case "missing": MissingStatus(gate); break;
                case "second": MissingThenFault(gate); break;
                case "cancel-read": CancelReceive(gate); break;
                case "late": Delayed(gate); break;
                case "gate": Gate(gate); break;
                case "cancel": Cancel(gate); break;
                default: throw new ArgumentException();
            }
            Check(Available(gate), "mutex leak");
        }
    }
}
