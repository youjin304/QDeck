// Disposable offline heartbeat producer. No driver or input access.
using System;
using System.Threading;
internal static class GuardFixture
{
    static void Main()
    {
        foreach (string message in new[] {"arm", "renew", "stall"}) {
            Console.WriteLine(message);
            Console.Out.Flush();
            Thread.Sleep(50);
        }
        Thread.Sleep(12000);
    }
}
