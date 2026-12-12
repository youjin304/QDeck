using System;

namespace QDeck.Sampling
{
    // Only reachable by explicit user action. Even queries 514/515 can affect CMOS.
    internal interface IDisplayIo
    {
        bool Busy();
        bool RestartPending();
        byte[] Query(int code);
        bool EncryptionOff();
        bool PrepareDrivers(bool disable);
        bool ChangeDrivers(bool disable);
        bool UndoDrivers();
        void SetPending(bool pending);
        void Submit(int target);
    }

    internal sealed class DisplaySwitch
    {
        const int Hybrid = 1, Discrete = 2, Integrated = 3;
        readonly IDisplayIo io;
        string ticket, snapshot;
        DateTime expires;

        internal DisplaySwitch(IDisplayIo device) { io = device; }

        static int Word(byte[] frame, int offset)
        {
            if (frame == null || frame.Length != 32) throw new FormatException();
            return BitConverter.ToInt32(frame, offset);
        }

        static bool Mode(int value) { return value >= Hybrid && value <= Integrated; }

        static int Number(string name)
        {
            switch (name) {
                case "hybrid": return Hybrid;
                case "discrete": return Discrete;
                case "uma": return Integrated;
                default: return 0;
            }
        }

        // display <sku> <protocol> [<target> <single use ticket>]
        internal string Execute(string[] args)
        {
            string previous = ticket;
            ticket = null;
            int sku, protocol;
            bool apply = args.Length == 5;
            if ((!apply && args.Length != 3) || !int.TryParse(args[1], out sku) ||
                !int.TryParse(args[2], out protocol) || sku < 0x30 || sku > 0x3F ||
                protocol <= 0 || protocol >= 64000) return "invalid";
            int target = apply ? Number(args[3]) : 0;
            if (apply && (target == 0 || previous == null || previous != args[4] ||
                          DateTime.UtcNow >= expires)) return "changed";
            try {
                if (io.Busy()) return "busy";
                if (io.RestartPending()) return "pending";
                byte[] id = io.Query(513);
                if (Word(id, 4) != sku || BitConverter.ToUInt16(id, 0) != protocol) return "identity";
                int dds = Word(io.Query(514), 20);
                if (dds == 2) return "dynamic";
                if (dds != 1) return "unknown";
                byte[] status = io.Query(515);
                int current = Word(status, 4), hdmi = Word(status, 8), boot = Word(status, 12);
                if (!Mode(current) || !Mode(boot) || (hdmi != 0 && hdmi != 1)) return "unknown";
                bool modern = sku >= 0x34;
                if ((modern || current == Discrete || boot == Discrete) && current != boot)
                    return "pending";
                string key = string.Join("-", sku, protocol, current, hdmi, boot);
                if (!apply) {
                    snapshot = key;
                    ticket = Guid.NewGuid().ToString("N");
                    expires = DateTime.UtcNow.AddMinutes(2);
                    return string.Join(" ", "ready", ticket, current, boot, hdmi);
                }
                if (snapshot != key) return "changed";
                if (target == current) return "same";
                if (target == Integrated && hdmi == 1) return "hdmi";
                if (!modern && boot == Discrete && target == Integrated) return "hybrid_first";
                bool restart = modern || target == Discrete || boot == Discrete;
                if (restart && !io.EncryptionOff()) return "encrypted";
                bool drivers = !modern && (current == Integrated || target == Integrated);
                if (drivers && !io.PrepareDrivers(target == Integrated)) return "driver";
                if (io.Busy()) return "busy";
                return Commit(target, drivers, restart);
            }
            catch (Exception) { return "failed"; }
        }

        string Commit(int target, bool drivers, bool restart)
        {
            bool marked = false, started = false;
            try {
                if (restart) {
                    io.SetPending(true);
                    marked = true;
                }
                if (drivers && !io.ChangeDrivers(target == Integrated))
                    throw new InvalidOperationException();
                if (io.Busy()) throw new InvalidOperationException();
                started = true;
                io.Submit(target);
                // A reboot-dependent CMOS selection cannot be confirmed in this boot.
                if (restart) return "restart";
                if (Word(io.Query(515), 4) == target) return "verified";
            }
            catch (Exception) {
                if (!started && marked) {
                    try { io.SetPending(false); } catch (Exception) { /* keep blocked */ }
                }
            }
            // Once a write may have reached firmware, never issue a second write.
            // Favour an enabled GPU if firmware acknowledgement was lost.
            if (drivers && (!started || target == Integrated)) {
                try { if (!io.UndoDrivers()) return "recovery"; }
                catch (Exception) { return "recovery"; }
            }
            return started ? "uncertain" : "aborted";
        }
    }
}
