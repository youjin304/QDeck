using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using Microsoft.Win32;

namespace QDeck.Fans
{
    internal static class PawnIoHost
    {
        static bool Supported()
        {
            using (var key = Registry.LocalMachine.OpenSubKey(@"HARDWARE\DESCRIPTION\System\BIOS"))
            {
                if (key == null) return false;
                var vendor = Convert.ToString(key.GetValue("SystemManufacturer")).Trim().ToUpperInvariant();
                var model = Convert.ToString(key.GetValue("SystemProductName")).Trim().ToUpperInvariant();
                var board = Convert.ToString(key.GetValue("BaseBoardProduct")).Trim().ToUpperInvariant();
                var bios = Convert.ToString(key.GetValue("BIOSVersion")).Trim().ToUpperInvariant();
                return (model == "911X" && board == "NLXB" && bios == "TP122" &&
                        (vendor == "THUNDEROBOT" || vendor == "雷神")) ||
                       (model == "QNLXS" && bios == "SP122");
            }
        }

        static int Main(string[] args)
        {
            if (args.Length != 1 || !Console.IsInputRedirected || !Console.IsOutputRedirected) return 2;
            try
            {
                var blob = PawnIoModule.VerifiedModule();
                if (args[0] == "--check-module") { Console.WriteLine("verified"); return 0; }
                if (args[0] != "--diagnostic" || !Supported()) { Console.WriteLine("unsupported"); return 2; }
                using (var gate = new Mutex(false, @"Global\Access_EC"))
                using (var module = new PawnIoModule(blob))
                {
                    var session = new PawnIoSession(new PawnIoFanLink(module, gate), () =>
                        System.Windows.Forms.SystemInformation.PowerStatus.PowerLineStatus ==
                            System.Windows.Forms.PowerLineStatus.Online);
                    return session.ServeDiagnostic(Console.In, Console.Out);
                }
            }
            catch (DllNotFoundException) { Console.WriteLine("library"); }
            catch (ExternalException e) { Console.WriteLine("driver " + e.ErrorCode.ToString("X8")); }
            catch (Exception e) { Console.WriteLine("error " + e.GetType().Name); }
            return 3;
        }
    }
}
