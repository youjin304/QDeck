using System;
using System.Threading;

namespace QDeck.Fans
{
    // Managed contract of PawnIOLib's pawnio_execute. Array lengths and returned
    // count are numbers of ULONG64 cells. Used by the signed module and the offline emulator.
    internal interface IPawnIoModule
    {
        int Execute(string name, ulong[] input, ulong[] output, out UIntPtr returned);
    }

    // One synchronous owner, one LpcACPIEC module and one FanExchange per session.
    // No driver discovery, native binding, module loading or automatic reconnect.
    internal sealed class PawnIoFanLink : IFanLink
    {
        const byte StatusCommand = 0x66, Data = 0x62;
        const byte InputFull = 2, OutputFull = 1;
        const byte Burst = 0x10, SciEvent = 0x20, SmiEvent = 0x40;
        const byte ReadEc = 0x80, WriteEc = 0x81;
        const byte CpuDuty = 0x2C, GpuDuty = 0x2D;

        readonly IPawnIoModule module;
        // Borrowed. The host supplies Global\Access_EC, tests use an unnamed mutex.
        readonly Mutex gate;
        Thread owner;
        readonly ulong[] read = new ulong[1], write = new ulong[2];
        readonly ulong[] result = new ulong[1], empty = new ulong[0];

        internal PawnIoFanLink(IPawnIoModule module, Mutex gate)
        {
            if (module == null) throw new ArgumentNullException("module");
            if (gate == null) throw new ArgumentNullException("gate");
            this.module = module;
            this.gate = gate;
        }

        public bool TryEnter()
        {
            if (owner == Thread.CurrentThread) throw new InvalidOperationException("Recursive EC request");
            try
            {
                if (!gate.WaitOne(0)) return false;
            }
            catch (AbandonedMutexException)
            {
                // WaitOne transferred ownership. Release it before propagating
                // the interruption to the session, which must block both fans.
                gate.ReleaseMutex();
                throw;
            }
            owner = Thread.CurrentThread;
            return true;
        }

        public void Exit()
        {
            if (owner != Thread.CurrentThread) throw new InvalidOperationException("Unowned EC mutex");
            owner = null;
            gate.ReleaseMutex();
        }

        public bool TryResynchronize()
        {
            // No transaction identifier or proven reset in LpcACPIEC. An idle
            // status byte alone cannot exclude a late reply from the other fan.
            return false;
        }

        enum PortRead { Failed, Missing, Valid }

        PortRead ReadPort(byte port, out byte value)
        {
            value = 0;
            if (owner != Thread.CurrentThread) return PortRead.Failed;
            read[0] = port;
            result[0] = ulong.MaxValue; // reject an untouched or stale buffer
            UIntPtr returned;
            int hr = module.Execute("ioctl_pio_read", read, result, out returned);
            if (hr != 0) return PortRead.Failed;
            if (returned == UIntPtr.Zero) return PortRead.Missing;
            if (returned.ToUInt64() != 1 || result[0] > byte.MaxValue) return PortRead.Failed;
            value = (byte)result[0];
            return PortRead.Valid;
        }

        bool WritePort(byte port, byte value)
        {
            if (owner != Thread.CurrentThread) return false;
            write[0] = port;
            write[1] = value;
            UIntPtr returned;
            int hr = module.Execute("ioctl_pio_write", write, empty, out returned);
            return hr == 0 && returned == UIntPtr.Zero;
        }

        public LinkStatus ReadStatus()
        {
            byte status;
            var readStatus = ReadPort(StatusCommand, out status);
            if (readStatus == PortRead.Missing) return LinkStatus.Missing;
            if (readStatus != PortRead.Valid) return LinkStatus.Error;
            var flags = LinkStatus.Clear;
            if ((status & InputFull) != 0) flags |= LinkStatus.InputBusy;
            if ((status & OutputFull) != 0) flags |= LinkStatus.OutputReady;
            if ((status & (Burst | SciEvent | SmiEvent)) != 0) flags |= LinkStatus.SystemPending;
            return flags;
        }

        public bool TryStart(bool writing) { return WritePort(StatusCommand, writing ? WriteEc : ReadEc); }

        public bool TrySelect(FanChannel channel)
        {
            switch (channel)
            {
                case FanChannel.Cpu: return WritePort(Data, CpuDuty);
                case FanChannel.Gpu: return WritePort(Data, GpuDuty);
                default: return false;
            }
        }

        public bool TryReceive(out byte value) { return ReadPort(Data, out value) == PortRead.Valid; }

        public bool TrySend(byte value)
        {
            return (value <= 100 || value == 255) && WritePort(Data, value);
        }
    }
}
