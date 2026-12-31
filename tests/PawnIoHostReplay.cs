using System;
using System.Threading;
using QDeck.Fans;

// The real session and wire protocol with a private mutex and memory-only ports.
// This executable cannot load the native module or access the system-wide lock.
static class PawnIoHostReplay
{
    static int Main(string[] args)
    {
        using (var gate = new Mutex())
        {
            var ports = new PawnIoReplay();
            if (args[0] == "manual") ports.Duty[1] = 50;
            if (args[0] == "lost") ports.LoseWrite = true;
            var session = new PawnIoSession(new PawnIoFanLink(ports, gate), () => args[0] != "battery");
            int result = args[0] == "--diagnostic" ? session.ServeDiagnostic(Console.In, Console.Out)
                : session.Serve(Console.In, Console.Out, args[0] == "timeout" ? 500 : 10000);
            Console.Error.WriteLine("{0} {1} {2} {3}", ports.Calls, ports.Sends, ports.Duty[0], ports.Duty[1]);
            return result;
        }
    }
}
