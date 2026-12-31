using System;
using System.IO;
using System.Threading;

namespace QDeck.Fans
{
    internal enum FanChannel { Cpu, Gpu }

    [Flags]
    internal enum LinkStatus
    {
        Clear = 0, InputBusy = 1, OutputReady = 2, SystemPending = 4,
        Missing = 8, Error = 16
    }

    internal enum ExchangeStatus
    {
        Unavailable, Read, Sent, Busy, Cancelled, Timeout, IoError,
        Unresolved, UnexpectedOutput, InvalidData, StatusReadFailed
    }

    internal struct ExchangeResult
    {
        internal readonly ExchangeStatus Status;
        // No byte on failure. A verified zero and automatic mode (255) are both data.
        internal readonly byte? Value;
        // The final write may have reached the device even when the call failed.
        internal readonly bool MayHaveWritten;
        internal readonly string TimeoutDetail;

        internal ExchangeResult(ExchangeStatus status, byte? value = null, bool mayHaveWritten = false,
                                string timeoutDetail = null)
        {
            Status = status;
            Value = value;
            MayHaveWritten = mayHaveWritten;
            TimeoutDetail = timeoutDetail;
        }
    }

    // A single owner per link. The host and replay each own one session.
    // All calls must be bounded. An unsuccessful call cannot supply valid out values.
    internal interface IFanLink
    {
        // On abandonment release the acquired mutex before propagating the exception.
        bool TryEnter();
        void Exit();
        // Refuse further commands unless the previous incomplete transfer is resolved.
        bool TryResynchronize();
        LinkStatus ReadStatus();
        bool TryStart(bool writing);
        bool TrySelect(FanChannel channel);
        bool TryReceive(out byte value);
        bool TrySend(byte value);
    }

    // One transaction, no automatic resends. Ownership, policy and paired release
    // stay with the controller. Poll limits are replay bounds, not milliseconds.
    internal sealed class FanExchange
    {
        readonly IFanLink link;
        readonly int pollLimit;
        readonly bool yieldWhilePolling;
        bool interrupted;

        internal FanExchange(IFanLink link, int pollLimit, bool yieldWhilePolling = false)
        {
            if (link == null) throw new ArgumentNullException("link");
            if (pollLimit < 1) throw new ArgumentOutOfRangeException("pollLimit");
            this.link = link;
            this.pollLimit = pollLimit;
            this.yieldWhilePolling = yieldWhilePolling;
        }

        internal ExchangeResult Read(FanChannel channel, CancellationToken stop)
        {
            return Transfer(channel, null, stop);
        }

        internal ExchangeResult Write(FanChannel channel, byte value, CancellationToken stop)
        {
            if (value > 100 && value != 255) throw new ArgumentOutOfRangeException("value");
            return Transfer(channel, value, stop);
        }

        // Null means that the current phase can proceed. Never consume an old
        // output byte while waiting to start another command.
        enum Phase { Start, Input, Receive, Target, Finish }

        ExchangeResult PollTimeout(Phase phase, LinkStatus status)
        {
            // Reuse the final poll. Only Finish runs after submitting the target.
            string detail = string.Format(System.Globalization.CultureInfo.InvariantCulture,
                "{0}:{1}:{2}", phase, pollLimit, (int)status);
            return new ExchangeResult(ExchangeStatus.Timeout,
                mayHaveWritten: phase == Phase.Finish, timeoutDetail: detail);
        }

        ExchangeResult? Wait(Phase phase, CancellationToken stop)
        {
            LinkStatus status = LinkStatus.Clear;
            for (int i = 0; i < pollLimit; ++i)
            {
                if (stop.IsCancellationRequested) return new ExchangeResult(ExchangeStatus.Cancelled);
                if (yieldWhilePolling && i > 0) Thread.Sleep(1);
                status = link.ReadStatus();
                if ((status & (LinkStatus.Error | LinkStatus.Missing)) != 0) return new ExchangeResult(ExchangeStatus.IoError);
                if (stop.IsCancellationRequested) return new ExchangeResult(ExchangeStatus.Cancelled);
                // Yield before issuing any command. Do not query or clear OS events.
                if (phase == Phase.Start && (status & LinkStatus.SystemPending) != 0)
                    return new ExchangeResult(ExchangeStatus.Busy);
                bool ready = (status & LinkStatus.OutputReady) != 0;
                if (phase != Phase.Receive && ready) return new ExchangeResult(ExchangeStatus.UnexpectedOutput);
                if ((status & LinkStatus.InputBusy) == 0 && (phase != Phase.Receive || ready)) return null;
            }
            return PollTimeout(phase, status);
        }

        static ExchangeResult Submitted(ExchangeStatus status)
        {
            return new ExchangeResult(status, mayHaveWritten: true);
        }

        // Only after the data-port write returned success. A single empty
        // status response can be checked within the original polling budget,
        // without dropping the lease or sending another command or data byte.
        ExchangeResult FinishWrite()
        {
            bool missing = false;
            LinkStatus status = LinkStatus.Clear;
            for (int i = 0; i < pollLimit; ++i)
            {
                if (yieldWhilePolling && i > 0) Thread.Sleep(1);
                status = link.ReadStatus();
                if (status == LinkStatus.Missing && !missing)
                {
                    missing = true;
                    continue;
                }
                if ((status & (LinkStatus.Error | LinkStatus.Missing)) != 0) return Submitted(ExchangeStatus.IoError);
                if ((status & LinkStatus.OutputReady) != 0) return Submitted(ExchangeStatus.UnexpectedOutput);
                if (missing && (status & LinkStatus.SystemPending) != 0) return Submitted(ExchangeStatus.IoError);
                if ((status & LinkStatus.InputBusy) != 0) continue;
                interrupted = false;
                // A later valid status permits recovery, never normalizes a fault.
                return Submitted(missing ? ExchangeStatus.StatusReadFailed : ExchangeStatus.Sent);
            }
            return missing ? Submitted(ExchangeStatus.IoError) : PollTimeout(Phase.Finish, status);
        }

        ExchangeResult Transfer(FanChannel channel, byte? target, CancellationToken stop)
        {
            if (channel != FanChannel.Cpu && channel != FanChannel.Gpu)
                throw new ArgumentOutOfRangeException("channel");
            if (stop.IsCancellationRequested) return new ExchangeResult(ExchangeStatus.Cancelled);

            bool entered = false, submitted = false;
            try
            {
                try { entered = link.TryEnter(); }
                catch (AbandonedMutexException)
                {
                    interrupted = true;
                    return new ExchangeResult(ExchangeStatus.Unresolved);
                }
                if (!entered) return new ExchangeResult(ExchangeStatus.Busy);
                if (stop.IsCancellationRequested) return new ExchangeResult(ExchangeStatus.Cancelled);
                if (interrupted && !link.TryResynchronize())
                    return new ExchangeResult(ExchangeStatus.Unresolved);

                var error = Wait(Phase.Start, stop);
                if (error.HasValue) return error.Value;

                // A partial command on either channel affects the same shared link.
                interrupted = true;
                if (!link.TryStart(target.HasValue)) return new ExchangeResult(ExchangeStatus.IoError);
                error = Wait(Phase.Input, stop);
                if (error.HasValue) return error.Value;
                if (!link.TrySelect(channel)) return new ExchangeResult(ExchangeStatus.IoError);
                // After selecting a read address, only the response remains.
                // Finish that bounded receive and discard it if the caller cancelled.
                error = target.HasValue ? Wait(Phase.Target, stop) : Wait(Phase.Receive, CancellationToken.None);
                if (error.HasValue) return error.Value;

                if (target.HasValue)
                {
                    submitted = true;
                    if (!link.TrySend(target.Value))
                        return Submitted(ExchangeStatus.IoError);
                    return FinishWrite();
                }

                byte value;
                if (!link.TryReceive(out value)) return new ExchangeResult(ExchangeStatus.IoError);
                interrupted = false;
                if (stop.IsCancellationRequested) return new ExchangeResult(ExchangeStatus.Cancelled);
                if (value > 100 && value != 255) return new ExchangeResult(ExchangeStatus.InvalidData);
                return new ExchangeResult(ExchangeStatus.Read, value);
            }
            catch (IOException)
            {
                return new ExchangeResult(ExchangeStatus.IoError, mayHaveWritten: submitted);
            }
            catch (TimeoutException)
            {
                return new ExchangeResult(ExchangeStatus.Timeout, mayHaveWritten: submitted, timeoutDetail: "Exception");
            }
            finally
            {
                if (entered) link.Exit();
            }
        }
    }
}
