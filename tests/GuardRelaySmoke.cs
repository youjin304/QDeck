using System;
using System.IO;
using QDeck.Sampling;

// Exercise the real relay under abrupt termination without touching a driver.
class GuardRelaySmoke
{
    static int Main(string[] args)
    {
        if (args[0]=="--auto") return GuardSupervisor.Run(args,Int32.Parse(args[1]));
        if (args[0]!="--auto-worker" || Console.ReadLine()!="123") return 2;
        File.WriteAllText("ready","1");
        Console.WriteLine("standby");
        if (!Console.In.ReadLineAsync().Wait(5000)) return 3;
        File.WriteAllText("released","1");
        return 0;
    }
}
