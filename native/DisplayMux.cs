using System;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using Windows.Devices.Display.Core;
using Windows.Devices.Enumeration;
using Windows.Foundation;

internal static class DisplayMux
{
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();

    private static TResult Wait<TResult>(IAsyncOperation<TResult> operation)
    {
        using (var done = new ManualResetEventSlim())
        {
            operation.Completed = (sender, status) => done.Set();
            done.Wait();
            return operation.GetResults();
        }
    }

    private static string TargetKey(DisplayTarget target)
    {
        if (target == null || target.IsStale)
            return null;
        return target.Adapter.DeviceInterfacePath + "/" + target.AdapterRelativeId;
    }

    private static string PciId(DisplayTarget target)
    {
        var adapter = target.Adapter;
        return string.Format("{0:X4}:{1:X4}", adapter.PciVendorId, adapter.PciDeviceId);
    }

    private static bool InvalidTarget(DisplayTarget target)
    {
        if (target == null || target.IsStale)
            return true;
        var adapter = target.Adapter;
        return adapter.IsIndirectDisplayDevice || string.IsNullOrEmpty(adapter.DeviceInterfacePath)
            || adapter.PciVendorId == 0 || adapter.PciVendorId > ushort.MaxValue
            || adapter.PciDeviceId > ushort.MaxValue;
    }

    private static string Snapshot(string id, string[] keys, string[] pci, int current, string preferred)
    {
        var input = Json.Serialize(new { id, keys, pci, current, preferred });
        using (var hash = SHA256.Create())
            return Convert.ToBase64String(hash.ComputeHash(Encoding.UTF8.GetBytes(input)));
    }

    private sealed class State
    {
        public string status;
        public int current;
        public string preferred;
        public string[] targets;
        public string token;
    }

    private static State Inspect(DisplayMuxDevice device, out DisplayTarget[] targets)
    {
        targets = null;
        if (device == null || !device.IsActive)
            return new State { status = "unavailable" };
        targets = device.GetAvailableMuxTargets().ToArray();
        if (targets.Length != 2 || targets.Any(InvalidTarget))
            return new State { status = "ambiguous" };
        Array.Sort(targets, (left, right) => string.CompareOrdinal(TargetKey(left), TargetKey(right)));
        var keys = targets.Select(TargetKey).ToArray();
        var pci = targets.Select(PciId).ToArray();
        if (keys.Any(string.IsNullOrEmpty) || pci[0] == pci[1] ||
            string.Equals(targets[0].Adapter.DeviceInterfacePath, targets[1].Adapter.DeviceInterfacePath,
                          StringComparison.OrdinalIgnoreCase))
            return new State { status = "ambiguous" };

        int current = Array.IndexOf(keys, TargetKey(device.CurrentTarget));
        string preferred = device.IsAutomaticTargetSwitchingEnabled
            ? "auto" : Array.IndexOf(keys, TargetKey(device.PreferredTarget)).ToString();
        if (current < 0 || preferred == "-1")
            return new State { status = "ambiguous" };

        return new State {
            status = "ready", current = current, preferred = preferred, targets = pci,
            token = Snapshot(device.Id, keys, pci, current, preferred)
        };
    }

    private static object ProcessDevice(DisplayMuxDevice device, string destination, string confirmation)
    {
        DisplayTarget[] targets;
        State state = Inspect(device, out targets);
        if (state.status != "ready" || destination.Length == 0)
            return state;
        if (state.token != confirmation || !device.IsActive || targets.Any(InvalidTarget))
            return new { status = "changed" };
        if (destination != state.preferred)
        {
            var change = destination == "auto" ? device.SetAutomaticTargetSwitching()
                : device.SetPreferredTarget(targets[destination == "0" ? 0 : 1]);
            using (var done = new ManualResetEventSlim())
            {
                change.Completed = (sender, status) => done.Set();
                done.Wait();
                change.GetResults();
            }
        }
        state = Inspect(device, out targets);
        state.token = "";
        return state;
    }

    private static object Run(string destination, string confirmation)
    {
        var devices = Wait(DeviceInformation.FindAllAsync(DisplayMuxDevice.GetDeviceSelector(), null));
        if (devices.Count != 1)
            return new { status = devices.Count == 0 ? "unavailable" : "ambiguous" };
        using (var device = Wait(DisplayMuxDevice.FromIdAsync(devices[0].Id)))
            return ProcessDevice(device, destination, confirmation);
    }

    [MTAThread]
    private static void Main(string[] args)
    {
        try
        {
            if (args.Length == 0)
                Console.WriteLine(Json.Serialize(Run("", "")));
            else if (args.Length == 3 && args[0] == "--apply" &&
                     (args[1] == "auto" || args[1] == "0" || args[1] == "1") && args[2].Length > 0)
                Console.WriteLine(Json.Serialize(Run(args[1], args[2])));
            else
                Console.WriteLine(Json.Serialize(new { status = "changed" }));
        }
        catch (TypeLoadException)
        {
            Console.WriteLine(Json.Serialize(new { status = "unsupported" }));
        }
        catch (COMException error)
        {
            Console.WriteLine(Json.Serialize(new { status = error.ErrorCode == unchecked((int)0x80040154)
                ? "unsupported" : "failed" }));
        }
        catch (Exception)
        {
            Console.WriteLine(Json.Serialize(new { status = "failed" }));
        }
    }
}
