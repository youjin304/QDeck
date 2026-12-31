using System;
using System.Collections.Concurrent;
using System.IO;
using System.Threading;

namespace QDeck.Fans
{
    // This host accepts only paired fan policy, never arbitrary module calls.
    internal sealed class PawnIoSession
    {
        readonly FanExchange exchange;
        readonly Func<bool> onAc;
        bool cpuAuto, pairAuto, releasing, faulted;
        internal bool OwesRelease { get; private set; }

        internal PawnIoSession(IFanLink link, Func<bool> onAc)
        {
            exchange = new FanExchange(link, 32, delegate { Thread.Sleep(1); });
            this.onAc = onAc;
        }

        internal ExchangeResult Request(FanChannel channel, byte? target, CancellationToken stop)
        {
            if (!target.HasValue)
            {
                var result = exchange.Read(channel, stop, preflight: !OwesRelease);
                bool automatic = result.Status == ExchangeStatus.Read && result.Value == 255;
                pairAuto = cpuAuto && channel == FanChannel.Gpu && automatic;
                cpuAuto = channel == FanChannel.Cpu && automatic;
                if (pairAuto && releasing)
                {
                    releasing = OwesRelease = pairAuto = false;
                }
                if (OwesRelease && result.Status != ExchangeStatus.Read) faulted = true;
                return result;
            }

            bool restore = target.Value == 255;
            bool allowed = restore ? OwesRelease :
                !faulted && !releasing && target.Value >= 30 && (OwesRelease || pairAuto) && onAc();
            cpuAuto = pairAuto = false;
            if (!allowed) return new ExchangeResult(ExchangeStatus.Unavailable);
            if (restore) releasing = true;
            var sent = exchange.Write(channel, target.Value, stop);
            if (sent.MayHaveWritten) OwesRelease = true;
            if (sent.Status != ExchangeStatus.Sent) faulted = true;
            return sent;
        }

        // A dead parent cannot confirm release. Try once only if we may have
        // actually changed a duty. An interrupted link still blocks all I/O.
        internal bool ParentLost()
        {
            if (!OwesRelease) return true;
            Request(FanChannel.Cpu, 255, CancellationToken.None);
            Request(FanChannel.Gpu, 255, CancellationToken.None);
            Request(FanChannel.Cpu, null, CancellationToken.None);
            Request(FanChannel.Gpu, null, CancellationToken.None);
            return !OwesRelease;
        }

        // Production entry. It cannot reach Request(), arm a pair or perform a release.
        // A failed read also consumes the only permit. No automatic retries.
        internal int ServeDiagnostic(TextReader input, TextWriter output)
        {
            bool used = false;
            var protocol = new FanProtocol(delegate(FanChannel channel, byte? target, CancellationToken stop)
            {
                if (used || target.HasValue || channel != FanChannel.Cpu || OwesRelease)
                    return new ExchangeResult(ExchangeStatus.Unavailable);
                used = true;
                return exchange.Read(channel, stop, preflight: true);
            });
            output.WriteLine("ready diagnostic-1");
            string line;
            while ((line = input.ReadLine()) != null)
            {
                if (line.Length > 48) return 3;
                output.WriteLine(protocol.Execute(line, CancellationToken.None));
            }
            return 0;
        }

        // Offline replay only while a failed read can strand manual targets.
        internal int Serve(TextReader input, TextWriter output, int timeoutMs)
        {
            var protocol = new FanProtocol(Request);
            var queue = new BlockingCollection<string>(1);
            var reader = new Thread(delegate()
            {
                try
                {
                    string line;
                    while ((line = input.ReadLine()) != null) queue.Add(line);
                }
                catch (IOException) { }
                finally { queue.CompleteAdding(); }
            });
            reader.IsBackground = true;
            reader.Start();
            int result = 0;
            try
            {
                output.WriteLine("ready 1");
                string line;
                while (queue.TryTake(out line, OwesRelease ? timeoutMs : Timeout.Infinite))
                {
                    if (line == "pulse") continue;
                    if (line.Length > 48) throw new FormatException();
                    output.WriteLine(protocol.Execute(line, CancellationToken.None));
                }
                if (OwesRelease) result = 4;
            }
            finally
            {
                if (OwesRelease && !ParentLost()) result = 5;
            }
            return result;
        }
    }

}
