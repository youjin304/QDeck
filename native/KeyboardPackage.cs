using System;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Runtime.InteropServices;
using System.Security.Cryptography;

namespace QDeck.Sampling
{
    internal static class KeyboardPackage
    {
        internal const string Url="https://github.com/oblitum/Interception/releases/download/v1.0.1/Interception.zip";
        const string ZipHash="AD038963D6413055765128B0B931F6E765147C9916DBA79E65D872B261F9AF10";
        const string ExeHash="E137863A79DA797F08E7A137280FF2A123809044A888FD75CE9C973198915ABE";
        internal static byte[] Read(Stream input,int size)
        {
            byte[] data=new byte[size];
            int used=0;
            while(used<size) {
                int count=input.Read(data,used,size-used);
                if(count<=0) throw new InvalidDataException();
                used+=count;
            }
            if(input.ReadByte()!=-1) throw new InvalidDataException();
            return data;
        }

        static void Check(byte[] data,string expected)
        {
            using(var h=SHA256.Create())
                if(BitConverter.ToString(h.ComputeHash(data)).Replace("-","")!=expected)
                    throw new InvalidDataException("SHA-256 mismatch");
        }

        internal static byte[] Extract(Stream source)
        {
            var zip=Read(source,389119);
            Check(zip,ZipHash);
            using(var archive=new ZipArchive(new MemoryStream(zip),ZipArchiveMode.Read))
            using(var entry=archive.GetEntry("Interception/command line installer/install-interception.exe").Open()) {
                byte[] installer=Read(entry,470528);
                Check(installer,ExeHash);
                // DRIVER/KBDNT61A64 resource in this exact pinned PE. Never execute the installer.
                byte[] sys=new byte[18536];
                Buffer.BlockCopy(installer,196176,sys,0,sys.Length);
                Check(sys,BoardFilter.DriverHash);
                return sys;
            }
        }

        internal static byte[] Acquire(string local)
        {
            if(local!=null) using(var file=File.OpenRead(local)) return Extract(file);
            ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
            var request=(HttpWebRequest)WebRequest.Create(Url);
            request.UserAgent="QDeck/5.37.1";
            request.Timeout=30000;
            request.ReadWriteTimeout=20000;
            request.MaximumAutomaticRedirections=4;
            using(var response=(HttpWebResponse)request.GetResponse()) {
                if(response.ResponseUri.Scheme!="https" || response.StatusCode!=HttpStatusCode.OK)
                    throw new InvalidDataException();
                using(var stream=response.GetResponseStream()) return Extract(stream);
            }
        }

        // Authenticode trust is an additional check, never a substitute for kernel code integrity.
        [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
        struct FileInfoW { public uint size; public string path; public IntPtr handle,subject; }
        [StructLayout(LayoutKind.Sequential)]
        struct TrustData {
            public uint size;
            public IntPtr policy,client;
            public uint ui,revoke,choice;
            public IntPtr file;
            public uint action;
            public IntPtr state,url;
            public uint flags,context;
            public IntPtr settings;
        }
        [DllImport("wintrust.dll",ExactSpelling=true)]
        static extern int WinVerifyTrust(IntPtr window,ref Guid action,ref TrustData data);

        internal static bool Trusted(string path)
        {
            using(var locked=File.OpenRead(path)) {
                if(!BoardFilter.ReviewedFile(path,BoardFilter.DriverHash)) return false;
                var file=new FileInfoW {size=(uint)Marshal.SizeOf(typeof(FileInfoW)),path=path};
                var data=new TrustData {size=(uint)Marshal.SizeOf(typeof(TrustData)),ui=2,choice=1,
                    file=Marshal.AllocHGlobal((int)file.size),action=1,flags=0x80};
                var guid=new Guid("00AAC56B-CD44-11D0-8CC2-00C04FC295EE");
                Marshal.StructureToPtr(file,data.file,false);
                try { return WinVerifyTrust(new IntPtr(-1),ref guid,ref data)==0; }
                finally {
                    data.action=2;
                    WinVerifyTrust(new IntPtr(-1),ref guid,ref data);
                    Marshal.DestroyStructure(data.file,typeof(FileInfoW));
                    Marshal.FreeHGlobal(data.file);
                }
            }
        }
    }
}
