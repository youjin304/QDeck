using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.IO;

namespace QDeck.Sampling
{
    // Optional adapter for a separately installed 64-bit Interception runtime.
    // Restrict both the physical topology and the two driver collection IDs.
    internal static class BoardFilter
    {
        internal static bool Matches(List<KeyboardNode> nodes)
        {
            var inside = nodes.Where(n=>n.Internal).ToArray();
            if (inside.Length!=2 || inside.Any(n=>!n.Enabled) || inside.All(n=>n.CanDisable) ||
                inside[0].Group!=inside[1].Group || !inside[0].Group.StartsWith(@"ACPI\CBKB0001\"))
                return false;
            return new[]{"01","02"}.All(col=>inside.Any(n=>n.Id.StartsWith(@"HID\CBKB0001&COL"+col+@"\")))
                && nodes.Any(n=>!n.Internal && n.Enabled);
        }

        internal static int Collection(string ids)
        {
            int result=0;
            foreach (var id in ids.ToUpperInvariant().Split('\0'))
                for (int i=1;i<=2;i++)
                    if (id==@"HID\VEN_CBKB&DEV_0001&COL0"+i || id==@"HID\CBKB0001&COL0"+i)
                    {
                        if (result!=0 && result!=i) return 0;
                        result=i;
                    }
            return result;
        }

        internal static bool Installed()
        {
            return File.Exists(Path.Combine(Environment.SystemDirectory,"interception.dll")) &&
                File.Exists(Path.Combine(Environment.SystemDirectory,"drivers","keyboard.sys"));
        }
    }

    internal sealed class KeyboardFilter : IDisposable
    {
        private const string Api="interception.dll";
        private delegate int Predicate(int device);
        [DefaultDllImportSearchPaths(DllImportSearchPath.System32), DllImport(Api)] private static extern IntPtr interception_create_context();
        [DefaultDllImportSearchPaths(DllImportSearchPath.System32), DllImport(Api)] private static extern void interception_destroy_context(IntPtr context);
        [DefaultDllImportSearchPaths(DllImportSearchPath.System32), DllImport(Api)] private static extern uint interception_get_hardware_id(IntPtr context, int device, [Out] byte[] buffer, uint size);
        [DefaultDllImportSearchPaths(DllImportSearchPath.System32), DllImport(Api)] private static extern ushort interception_get_filter(IntPtr context, int device);
        [DefaultDllImportSearchPaths(DllImportSearchPath.System32), DllImport(Api)] private static extern void interception_set_filter(IntPtr context, Predicate select, ushort filter);
        [DefaultDllImportSearchPaths(DllImportSearchPath.System32), DllImport(Api)] private static extern int interception_wait_with_timeout(IntPtr context, uint timeout);
        [DefaultDllImportSearchPaths(DllImportSearchPath.System32), DllImport(Api)] private static extern int interception_receive(IntPtr context, int device, [Out] byte[] buffer, uint count);

        private IntPtr context;
        private readonly int[] devices=new int[3];
        private readonly byte[] ids=new byte[4096], discard=new byte[32*32];
        private bool enabled;

        private int Identify(int device)
        {
            uint length=interception_get_hardware_id(context,device,ids,(uint)ids.Length);
            if (length==0 || length>=ids.Length || length%2!=0) return 0;
            return BoardFilter.Collection(Encoding.Unicode.GetString(ids,0,(int)length));
        }

        private int Select(int device)
        {
            return device>0 && (device==devices[1] || device==devices[2]) ? 1 : 0;
        }

        internal bool Start()
        {
            if (!BoardFilter.Installed()) return false;
            context=interception_create_context();
            if (context==IntPtr.Zero) return false;
            for (int device=1; device<=10; device++)
            {
                if (interception_get_filter(context,device)!=0) return false;
                int col=Identify(device);
                if (col==0) continue;
                if (devices[col]!=0) return false;
                devices[col]=device;
            }
            if (devices[1]==0 || devices[2]==0) return false;
            enabled=true;
            interception_set_filter(context,Select,0xffff);
            return Valid();
        }

        internal bool Valid()
        {
            for (int i=1;i<=2;i++)
                if (Identify(devices[i])!=i || interception_get_filter(context,devices[i])!=0xffff) return false;
            return true;
        }

        internal bool Drain()
        {
            for (int i=0;i<8;i++)
            {
                int device=interception_wait_with_timeout(context,0);
                if (device==0) break;
                if (Select(device)==0 || Identify(device)==0) return false;
                int count=interception_receive(context,device,discard,32);
                Array.Clear(discard,0,discard.Length);
                if (count<=0) return false;
            }
            return true;
        }

        public void Dispose()
        {
            if (context==IntPtr.Zero) return;
            try
            {
                if (enabled) interception_set_filter(context,Select,0);
            }
            finally
            {
                interception_destroy_context(context);
                context=IntPtr.Zero;
            }
        }
    }
}
