using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;

namespace QDeck.Fans
{
    // Official PawnIOLib, fixed x64 Program Files location. No DLL search via
    // the current directory, PATH, or a user-selected provider.
    internal sealed class PawnIoModule : IPawnIoModule, IDisposable
    {
        const string ModuleHash = "C38FD116E7AFF4D1FDB0A494E296BE0A6708E5A22FC72F14587442FB7F8F7906";

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern IntPtr LoadLibraryEx(string path, IntPtr reserved, uint flags);
        [DllImport("kernel32.dll", CharSet = CharSet.Ansi, ExactSpelling = true)]
        static extern IntPtr GetProcAddress(IntPtr library, string name);
        [DllImport("kernel32.dll")]
        static extern bool FreeLibrary(IntPtr library);

        [UnmanagedFunctionPointer(CallingConvention.StdCall)]
        delegate int Open(out IntPtr session);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)]
        delegate int Load(IntPtr session, [In] byte[] module, UIntPtr size);
        [UnmanagedFunctionPointer(CallingConvention.StdCall, CharSet = CharSet.Ansi)]
        delegate int Call(IntPtr session, [MarshalAs(UnmanagedType.LPStr)] string function,
                          [In] ulong[] input, UIntPtr count, [Out] ulong[] output,
                          UIntPtr capacity, out UIntPtr returned);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)]
        delegate int Close(IntPtr session);

        IntPtr library, handle;
        readonly Call call;
        readonly Close close;

        internal static byte[] VerifiedModule()
        {
            string path = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "LpcACPIEC.bin");
            if (new FileInfo(path).Length != 2612) throw new InvalidDataException();
            var module = File.ReadAllBytes(path);
            using (var hash = SHA256.Create())
                if (BitConverter.ToString(hash.ComputeHash(module)).Replace("-", "") != ModuleHash)
                    throw new InvalidDataException();
            return module;
        }

        T Export<T>(string name) where T : class
        {
            var ptr = GetProcAddress(library, name);
            if (ptr == IntPtr.Zero) throw new EntryPointNotFoundException(name);
            return (T)(object)Marshal.GetDelegateForFunctionPointer(ptr, typeof(T));
        }

        internal PawnIoModule(byte[] module)
        {
            string root = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
            if (!Path.IsPathRooted(root)) throw new DllNotFoundException();
            string path = Path.Combine(root, "PawnIO", "PawnIOLib.dll");
            // LOAD_LIBRARY_SEARCH_SYSTEM32 for dependencies of this absolute path.
            library = LoadLibraryEx(path, IntPtr.Zero, 0x800);
            if (library == IntPtr.Zero) throw new DllNotFoundException();
            try
            {
                var open = Export<Open>("pawnio_open");
                var load = Export<Load>("pawnio_load");
                close = Export<Close>("pawnio_close");
                call = Export<Call>("pawnio_execute");
                IntPtr opened;
                int hr = open(out opened);
                if (hr != 0 || opened == IntPtr.Zero || opened == new IntPtr(-1))
                    throw new ExternalException("open", hr);
                handle = opened;
                hr = load(handle, module, new UIntPtr((uint)module.Length));
                if (hr != 0) throw new ExternalException("load", hr);
            }
            catch { Dispose(); throw; }
        }

        public int Execute(string name, ulong[] input, ulong[] output, out UIntPtr returned)
        {
            if (handle == IntPtr.Zero) throw new IOException();
            return call(handle, name, input, new UIntPtr((uint)input.Length), output,
                        new UIntPtr((uint)output.Length), out returned);
        }

        public void Dispose()
        {
            if (handle != IntPtr.Zero) { close(handle); handle = IntPtr.Zero; }
            if (library != IntPtr.Zero) { FreeLibrary(library); library = IntPtr.Zero; }
        }
    }
}
