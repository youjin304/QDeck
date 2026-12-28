using System;
using QDeck.Sampling;
using Caps=QDeck.Sampling.Ps2Layout.Caps;
using Value=QDeck.Sampling.Ps2Layout.Value;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

// Standalone inventory only. No report transfers, protocol requests or keyboard input.
// Never accept a device path from the command line.
internal static class Ps2DescriptorCheck
{
    const int Success=0x110000, Feature=2;
    const uint PresentByService=0x102;
    const string Service="Ps2Kb2Hid";
    [DllImport("cfgmgr32.dll",CharSet=CharSet.Unicode)]
    static extern int CM_Get_Device_ID_List_SizeW(out uint size,string filter,uint flags);
    [DllImport("cfgmgr32.dll",CharSet=CharSet.Unicode)]
    static extern int CM_Get_Device_ID_ListW(string filter,[Out] char[] list,uint size,uint flags);
    [DllImport("cfgmgr32.dll",CharSet=CharSet.Unicode)]
    static extern int CM_Locate_DevNodeW(out uint node,string id,uint flags);
    [DllImport("cfgmgr32.dll")] static extern int CM_Get_Child(out uint child,uint parent,uint flags);
    [DllImport("cfgmgr32.dll")] static extern int CM_Get_Sibling(out uint sibling,uint node,uint flags);
    [DllImport("cfgmgr32.dll")] static extern int CM_Get_DevNode_Status(out uint status,out uint problem,uint node,uint flags);
    [DllImport("cfgmgr32.dll",CharSet=CharSet.Unicode)]
    static extern int CM_Get_Device_IDW(uint node,StringBuilder buffer,uint size,uint flags);
    [DllImport("cfgmgr32.dll",CharSet=CharSet.Unicode)]
    static extern int CM_Get_Device_Interface_ListW(ref Guid id,string instance,[Out] char[] list,uint size,uint flags);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern SafeFileHandle CreateFileW(string path,uint access,uint share,IntPtr security,uint disposition,uint flags,IntPtr template);
    [DllImport("hid.dll")] static extern void HidD_GetHidGuid(out Guid id);
    [DllImport("hid.dll")] static extern byte HidD_GetPreparsedData(SafeFileHandle handle,out IntPtr data);
    [DllImport("hid.dll")] static extern byte HidD_FreePreparsedData(IntPtr data);
    [DllImport("hid.dll")] static extern int HidP_GetCaps(IntPtr data,out Caps caps);
    [DllImport("hid.dll")] static extern int HidP_GetValueCaps(int type,[Out] Value[] values,ref ushort length,IntPtr data);
    [DllImport("hid.dll")] static extern int HidP_InitializeReportForID(int type,byte id,IntPtr data,[Out] byte[] buffer,uint size);

    static void Require(bool condition,string reason)
    {
        if (!condition) throw new InvalidOperationException(reason);
    }

    static string Single(char[] list)
    {
        var entries=new string(list).Split(new[]{'\0'},StringSplitOptions.RemoveEmptyEntries);
        Require(entries.Length==1,"Missing or ambiguous device/interface");
        return entries[0];
    }

    static bool Started(uint node)
    {
        uint status,problem;
        return CM_Get_DevNode_Status(out status,out problem,node,0)==0 &&
               (status & 0x408)==8 && problem==0;
    }

    internal static string FindControl()
    {
        uint size,parent,node;
        Require(CM_Get_Device_ID_List_SizeW(out size,Service,PresentByService)==0 &&
                size>1 && size<=32768,"Service inventory unavailable");
        var list=new char[size];
        Require(CM_Get_Device_ID_ListW(Service,list,size,PresentByService)==0,"Inventory changed");
        string id=Single(list).ToUpperInvariant();
        Require(id.StartsWith(@"ACPI\",StringComparison.Ordinal),"Expected ACPI parent");
        Require(CM_Locate_DevNodeW(out parent,id,0)==0 && Started(parent),"Parent unavailable");
        int result=CM_Get_Child(out node,parent,0), seen=0;
        string control=null, keyboard=null;
        while (result==0) {
            var name=new StringBuilder(256);
            Require(++seen<=128 && CM_Get_Device_IDW(node,name,256,0)==0,"Child inventory unavailable");
            string instance=name.ToString().ToUpperInvariant();
            var parts=instance.Split('\\');
            if (parts.Length==3 && parts[0]=="HID") {
                if (parts[1].EndsWith("&COL05",StringComparison.Ordinal)) {
                    Require(control==null && Started(node),"Missing or ambiguous control");
                    control=instance;
                }
                if (parts[1].EndsWith("&COL02",StringComparison.Ordinal)) {
                    Require(keyboard==null && Started(node),"Missing or ambiguous keyboard");
                    keyboard=parts[1];
                }
            }
            uint next;
            result=CM_Get_Sibling(out next,node,0);
            node=next;
        }
        Require(result==0x0D && control!=null && keyboard!=null &&
                control.Split('\\')[1]==keyboard.Substring(0,keyboard.Length-6)+"&COL05",
                "No unique sibling pair");
        Guid hid;
        HidD_GetHidGuid(out hid);
        var paths=new char[1024];
        Require(CM_Get_Device_Interface_ListW(ref hid,control,paths,(uint)paths.Length,0)==0,"Missing HID interface");
        return Single(paths);
    }

    static void Trace(string text,params object[] values)
    {
#if !QDECK_PS2
        Console.WriteLine(text,values);
#endif
    }

    static void Inspect(IntPtr data)
    {
        Caps caps;
        Require(HidP_GetCaps(data,out caps)==Success,"No HID capabilities");
        Trace("COL05 page={0:X4} usage={1:X4} input={2} output={3} feature={4} buttons={5} values={6} indices={7}",
            caps.Page,caps.Usage,caps.Input,caps.Output,caps.FeatureBytes,caps.Buttons,caps.Values,caps.Indices);
        Require(caps.Page==0x78 && caps.Usage==1 && caps.Values>0 && caps.Values<=128,"Unexpected capability type");
        ushort length=caps.Values;
        var values=new Value[length];
        Require(HidP_GetValueCaps(Feature,values,ref length,data)==Success && length==values.Length,"No value capabilities");
        foreach (var v in values)
            Trace("id={0} page={1:X4} bits={2} count={3} range={4} index={5}..{6} alias={7}",
                v.Id,v.Page,v.Width,v.Count,v.Range,v.First,v.Range==0?v.First:v.Last,v.Alias);
        Require(Ps2Layout.Matches(caps,values),"Unreviewed feature layout");
        // Local HID parser only. This function takes no device handle, and
        // the temporary buffers are never submitted to a device.
        foreach (var v in values) {
            foreach (uint size in new uint[]{11,12,caps.FeatureBytes}) {
                var scratch=new byte[size];
                int status=HidP_InitializeReportForID(Feature,v.Id,data,scratch,size);
                Trace("local parser id={0} capacity={1} status={2:X8}",v.Id,size,status);
                if (size==caps.FeatureBytes)
                    Require(status==Success && scratch[0]==v.Id,"Cannot initialize expected feature ID");
            }
        }
    }

    internal static SafeFileHandle OpenVerified(string expectedPath)
    {
        string path=FindControl();
        Require(expectedPath==null || String.Equals(path,expectedPath,StringComparison.OrdinalIgnoreCase),
                "Different control interface");
        var file=CreateFileW(path,0,3,IntPtr.Zero,3,0,IntPtr.Zero);
        try {
            Require(!file.IsInvalid,"Cannot open metadata handle");
            IntPtr data;
            Require(HidD_GetPreparsedData(file,out data)!=0,"No preparsed data");
            try { Inspect(data); } finally { HidD_FreePreparsedData(data); }
            Require(String.Equals(path,FindControl(),StringComparison.OrdinalIgnoreCase),"Inventory changed");
            return file;
        } catch { file.Dispose(); throw; }
    }

    internal static void WithVerifiedControl(Action<SafeFileHandle> inspect,string expectedPath=null)
    {
        string path=expectedPath ?? FindControl();
        using(var file=OpenVerified(path)) {
            if (inspect!=null) {
                inspect(file);
                Require(String.Equals(path,FindControl(),StringComparison.OrdinalIgnoreCase),"Inventory changed");
            }
        }
    }

    #if !QDECK_PS2
    static int Main(string[] args)
    {
        if (args.Length!=1 || args[0]!="--descriptor" || !Console.IsOutputRedirected) return 2;
        try {
            WithVerifiedControl(null);
            Trace("Descriptor match only. No feature exchange performed.");
            return 0;
        } catch (Exception error) { Console.Error.WriteLine(error.Message); return 1; }
    }
    #endif
}
