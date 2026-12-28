using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Threading;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

// Standalone, explicit diagnostic. Not linked into QDeck or the descriptor tool.
// The OEM receives the query on a SET_FEATURE transport with a zero payload.
// No arbitrary command, path, report or setting can be supplied by the caller.
internal static class Ps2Query
{
    internal const int IdleMilliseconds=300000;
    const string Image="81ED0F6749E8B0E502082FBDA82EF10D803422AECEDC2361DC6CA5B3BE4BFA33";
    const string LockName=@"Global\QDeck.Keyboard.Operation.5371";

    [DllImport("hid.dll",SetLastError=true)]
    static extern byte HidD_SetFeature(SafeFileHandle handle,[In] byte[] buffer,int size);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool DeviceIoControl(SafeFileHandle handle,uint code,IntPtr input,int inputBytes,
        [In,Out] byte[] output,int capacity,out int transferred,IntPtr overlapped);

    internal static void VerifyImage()
    {
        const string key=@"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\Ps2Kb2Hid";
        var path=Registry.GetValue(key,"ImagePath",null) as string;
        if (!String.Equals(path,@"\SystemRoot\System32\drivers\aPs2Kb2Hid.sys",StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Unexpected driver path");
        using (var f=File.OpenRead(Path.Combine(Environment.SystemDirectory,@"drivers\aPs2Kb2Hid.sys")))
        using (var hash=SHA256.Create())
            if (BitConverter.ToString(hash.ComputeHash(f)).Replace("-","")!=Image)
                throw new InvalidOperationException("Unreviewed driver image");
    }

    static string Inspect(SafeFileHandle handle)
    {
        var plan=new Ps2QueryPlan((request,reply)=>{
            if (!Ps2QueryPlan.Allowed(request)) throw new InvalidOperationException("Not a fixed query");
            if (HidD_SetFeature(handle,request,request.Length)==0)
                throw new Win32Exception(Marshal.GetLastWin32Error(),"Query submission failed");
            // IOCTL_HID_GET_FEATURE from hidclass.h. Preserve the completion count.
            int count;
            if (!DeviceIoControl(handle,0xB0192,IntPtr.Zero,0,reply,reply.Length,out count,IntPtr.Zero))
                throw new Win32Exception(Marshal.GetLastWin32Error(),"Query readback failed");
            return count;
        });
        return plan.Query(v=>Console.WriteLine("version=0x{0:X4} bytes=12",v));
    }

    // Each complete query owns the same mutex as QDeck. The two-process
    // diagnostic retains an idle handle while its peer owns the mutex.
    static string Exclusive(Func<string> query)
    {
        using (var gate=new Mutex(false,LockName)) {
            if (!gate.WaitOne(0)) throw new InvalidOperationException("Keyboard operation in progress");
            try {
                VerifyImage();
                return query();
            } finally { gate.ReleaseMutex(); }
        }
    }

    internal static string QueryHeld(SafeFileHandle handle,string expectedPath)
    {
        return Exclusive(()=>{
            if (handle.IsClosed || handle.IsInvalid ||
                !String.Equals(Ps2DescriptorCheck.FindControl(),expectedPath,StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("Control unavailable");
            string state=Inspect(handle);
            if (!String.Equals(Ps2DescriptorCheck.FindControl(),expectedPath,StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("Inventory changed");
            return state;
        });
    }

    static int Main(string[] args)
    {
        if (args.Length!=1 || args[0]!="--query" || !Console.IsOutputRedirected) return 2;
        try {
            Console.WriteLine(Exclusive(()=>{
                string state=null;
                Ps2DescriptorCheck.WithVerifiedControl(handle=>state=Inspect(handle));
                return state;
            }));
            return 0;
        } catch (Win32Exception error) {
            Console.Error.WriteLine("{0} (Win32 {1})",error.Message,error.NativeErrorCode);
            return 1;
        } catch (Exception error) {
            Console.Error.WriteLine(error.Message);
            return 1;
        }
    }
}
