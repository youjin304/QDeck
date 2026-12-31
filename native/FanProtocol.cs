using System;
using System.Globalization;
using System.Threading;

namespace QDeck.Fans
{
    // A session owns exactly one exchange. No address or raw port is accepted.
    internal sealed class FanProtocol
    {
        internal delegate ExchangeResult Request(FanChannel channel, byte? target, CancellationToken stop);
        readonly Request request;
        long previous;

        internal FanProtocol(FanExchange exchange)
        {
            request = (channel, target, stop) => target.HasValue ?
                exchange.Write(channel, target.Value, stop) : exchange.Read(channel, stop);
        }

        internal FanProtocol(Request handler) { request = handler; }

        internal string Execute(string line, CancellationToken stop)
        {
            string[] fields = line.Split(' ');
            long id;
            if (fields.Length != 3 ||
                !long.TryParse(fields[0], NumberStyles.None, CultureInfo.InvariantCulture, out id) ||
                id != previous + 1 || fields[0] != id.ToString(CultureInfo.InvariantCulture))
                throw new FormatException("Invalid sequence");

            FanChannel channel;
            if (fields[1] == "cpu") channel = FanChannel.Cpu;
            else if (fields[1] == "gpu") channel = FanChannel.Gpu;
            else throw new FormatException("Invalid fan");

            bool reading = fields[2] == "-";
            byte target = 0;
            if (!reading && (!byte.TryParse(fields[2], NumberStyles.None, CultureInfo.InvariantCulture, out target)
                || (target > 100 && target != 255) || fields[2] != target.ToString(CultureInfo.InvariantCulture)))
                throw new FormatException("Invalid target");

            previous = id;
            var reply = request(channel, reading ? (byte?)null : target, stop);
            string value = reply.Value.HasValue ? reply.Value.Value.ToString(CultureInfo.InvariantCulture) : "-";
            string status = reply.Status.ToString();
            if (reply.Status == ExchangeStatus.Timeout && reply.TimeoutDetail != null)
                status += (reading ? ":" : ":Write:") + reply.TimeoutDetail;
            return fields[0] + " " + fields[1] + " " + status + " " + value +
                (reply.MayHaveWritten ? " 1" : " 0");
        }
    }
}
