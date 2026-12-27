using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

namespace QDeck.Sampling
{
    // Read only the Windows HID descriptor. No input reports or feature requests.
    public static class KeyboardUsage
    {
        [StructLayout(LayoutKind.Explicit, Size=64)]
        private struct Caps
        {
            [FieldOffset(0)] public ushort Usage;
            [FieldOffset(2)] public ushort Page;
            [FieldOffset(46)] public ushort InputButtons;
            [FieldOffset(48)] public ushort InputValues;
        }
        [StructLayout(LayoutKind.Explicit, Size=72)]
        private struct Buttons
        {
            [FieldOffset(0)] public ushort Page;
            [FieldOffset(12)] public byte Range;
            [FieldOffset(56)] public ushort First;
            [FieldOffset(58)] public ushort Last;
        }
        [DllImport("cfgmgr32.dll",CharSet=CharSet.Unicode)]
        private static extern int CM_Get_Device_Interface_ListW(ref Guid id,string device,[Out] char[] data,uint chars,uint flags);
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]
        private static extern SafeFileHandle CreateFileW(string path,uint access,uint share,IntPtr security,
            uint disposition,uint flags,IntPtr template);
        [DllImport("hid.dll")] private static extern void HidD_GetHidGuid(out Guid id);
        [DllImport("hid.dll")] private static extern byte HidD_GetPreparsedData(SafeFileHandle file,out IntPtr data);
        [DllImport("hid.dll")] private static extern byte HidD_FreePreparsedData(IntPtr data);
        [DllImport("hid.dll")] private static extern int HidP_GetCaps(IntPtr data,out Caps caps);
        [DllImport("hid.dll")] private static extern int HidP_GetButtonCaps(int type,[Out] Buttons[] buttons,ref ushort count,IntPtr data);

        internal static string Classify(HashSet<int> keys)
        {
            // HID page 7: left Ctrl, left Alt, forward Delete only.
            if (keys.SetEquals(new[]{0xe0,0xe2,0x4c})) return "special";
            for (int i=4;i<=29;i++) if (!keys.Contains(i)) return "unknown";
            return keys.Contains(0x28) && keys.Contains(0x2c) ? "typing" : "unknown";
        }

        public static string Inspect(string instance)
        {
            if (String.IsNullOrEmpty(instance) || !instance.StartsWith(@"HID\",StringComparison.OrdinalIgnoreCase))
                return "unknown";
            Guid hid;
            HidD_GetHidGuid(out hid);
            var buffer=new char[1024];
            if (CM_Get_Device_Interface_ListW(ref hid,instance,buffer,(uint)buffer.Length,0)!=0) return "unknown";
            var paths=new string(buffer).Split(new[]{'\0'},StringSplitOptions.RemoveEmptyEntries);
            if (paths.Length!=1) return "unknown";
            using (var file=CreateFileW(paths[0],0,3,IntPtr.Zero,3,0,IntPtr.Zero)) {
                IntPtr data;
                if (file.IsInvalid || HidD_GetPreparsedData(file,out data)==0) return "unknown";
                try {
                    Caps caps;
                    const int success=0x110000;
                    if (HidP_GetCaps(data,out caps)!=success || caps.Page!=1 || caps.Usage!=6 ||
                        caps.InputValues!=0 || caps.InputButtons==0 || caps.InputButtons>512) return "unknown";
                    ushort count=caps.InputButtons;
                    var buttons=new Buttons[count];
                    if (HidP_GetButtonCaps(0,buttons,ref count,data)!=success || count!=buttons.Length) return "unknown";
                    var keys=new HashSet<int>();
                    foreach (var b in buttons) {
                        int last=b.Range==0 ? b.First : b.Last;
                        if (b.Page!=7 || last<b.First || last>255) return "unknown";
                        for (int i=b.First;i<=last;i++) keys.Add(i);
                    }
                    return Classify(keys);
                } finally { HidD_FreePreparsedData(data); }
            }
        }
    }
}
