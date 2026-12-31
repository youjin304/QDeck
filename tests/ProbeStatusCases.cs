// Exercise only the bundled LPC logic. No ECWindows plugin, driver or real port I/O.
using System;
using StagWare.Hardware.LPC;

sealed class FakeController : EmbeddedControllerBase
{
    readonly bool busy;
    public bool OutputMissing { get; set; }
    public int DataReads { get; private set; }
    public int StatusReads { get; private set; }
    public int PortWrites { get; private set; }

    public FakeController(bool busy) { this.busy = busy; }

    protected override byte ReadPort(int port)
    {
        if (port == 0x62)
        {
            DataReads++;
            // 55 is a plausible but stale duty, never advertised as ready.
            return (byte)(OutputMissing ? 55 : 0);
        }
        if (port != 0x66) throw new InvalidOperationException();
        StatusReads++;
        return (byte)(busy ? 2 : OutputMissing ? 0 : 1);
    }

    protected override void WritePort(int port, byte value) { PortWrites++; }

    // Keep the success flag the public byte/void API discards.
    public bool ReadOnce(out byte value) { return TryReadByte(0x2C, out value); }
    public bool WriteOnce() { return TryWriteByte(0x2C, 55); }

    static void Main(string[] args)
    {
        if (args.Length == 1 && args[0] == "session")
        {
            var reused = new FakeController(false) { OutputMissing = true };
            var reset = new FakeController(false) { OutputMissing = true };
            for (int i = 1; i <= 25; i++)
            {
                byte value;
                int before = reused.StatusReads;
                bool ok = reused.ReadOnce(out value);
                var fresh = new FakeController(false) { OutputMissing = true };
                byte ignored;
                bool freshOk = fresh.ReadOnce(out ignored);
                reset.OutputMissing = i != 20;  // A real ready signal breaks the streak.
                bool resetOk = reset.ReadOnce(out ignored);
                Console.WriteLine("{0} {1} {2} {3} {4} {5} {6}", i, ok, value,
                    reused.StatusReads - before, reused.DataReads, freshOk, resetOk);
            }
            return;
        }
        foreach (bool busy in new[] { false, true })
        {
            var reader = new FakeController(busy);
            byte legacy = reader.ReadByte(0x2C);
            var writer = new FakeController(busy);
            writer.WriteByte(0x2C, 55);
            var single = new FakeController(busy);
            byte value;
            bool read = single.ReadOnce(out value);
            bool write = single.WriteOnce();
            Console.WriteLine("{0} {1} {2} {3} {4} {5} {6}",
                busy, legacy, reader.StatusReads, writer.PortWrites, read, value, write);
        }
    }
}
