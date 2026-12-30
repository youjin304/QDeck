using System;
using System.IO;
using System.Threading;
using QDeck.Fans;

// Independent port-level model. Commands, addresses and duty bytes are
// separate transfers. Nothing here opens a device or a global mutex.
sealed class PawnIoReplay : IPawnIoModule
{
    enum Phase { Idle, Address, Receive, Send }
    Phase phase;
    bool writing;
    int selected;
    public readonly byte[] Duty = { 255, 255 };
    public int Calls, Sends, Receives, BusyPolls;
    public bool Stale, DelayOutput, LoseWrite, IgnoreWrite;
    public int FaultAt;
    public byte StatusFlags = 0x08; // CMD reflects the previous write, not a pending event.
    public string Fault;
    public Action OnExecute;

    public int Execute(string name, ulong[] input, ulong[] output, out UIntPtr returned)
    {
        ++Calls;
        if (OnExecute != null) OnExecute();
        if (name == "ioctl_pio_read" && input.Length == 1 && output.Length == 1)
        {
            returned = new UIntPtr(1u);
            if (input[0] == 0x66)
            {
                // Unrelated flags must not be interpreted as IBF/OBF.
                bool ready = Stale || (phase == Phase.Receive && !DelayOutput);
                bool busy = BusyPolls > 0;
                if (busy) --BusyPolls;
                output[0] = (ulong)(StatusFlags | (ready ? 1 : 0) | (busy ? 2 : 0));
            }
            else if (input[0] == 0x62 && phase == Phase.Receive && !DelayOutput)
            {
                ++Receives;
                phase = Phase.Idle;
                if (FaultAt != Calls || Fault != "untouched") output[0] = Duty[selected];
            }
            else throw new InvalidOperationException("Unexpected port read");
        }
        else if (name == "ioctl_pio_write" && input.Length == 2 && output.Length == 0)
        {
            returned = UIntPtr.Zero;
            if (input[0] == 0x66 && phase == Phase.Idle && (input[1] == 0x80 || input[1] == 0x81))
            {
                writing = input[1] == 0x81;
                phase = Phase.Address;
            }
            else if (input[0] == 0x62 && phase == Phase.Address && (input[1] == 44 || input[1] == 45))
            {
                selected = (int)input[1] - 44;
                phase = writing ? Phase.Send : Phase.Receive;
            }
            else if (input[0] == 0x62 && phase == Phase.Send && (input[1] <= 100 || input[1] == 255))
            {
                phase = Phase.Idle;
                ++Sends;
                if (!IgnoreWrite) Duty[selected] = (byte)input[1];
                if (LoseWrite) return unchecked((int)0x80004005);
            }
            else throw new InvalidOperationException("Unexpected port write");
        }
        else throw new InvalidOperationException("Wrong module function or cell counts");

        if (Calls == FaultAt)
        {
            switch (Fault)
            {
                case "failed": return unchecked((int)0x80070005);
                case "disconnect": throw new IOException();
                case "timeout": throw new TimeoutException();
                case "empty": returned = UIntPtr.Zero; break;
                case "extra": returned = new UIntPtr(2u); break;
                case "wide": output[0] = 256; break;
                case "busy": output[0] = 2; BusyPolls = 10; break;
                case "stale": output[0] = 1; break;
                case "untouched": break;
                default: throw new ArgumentException("Unknown fault");
            }
        }
        return 0;
    }
}
