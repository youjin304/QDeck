using System;
using System.Runtime.InteropServices;
using System.Threading;

namespace QDeck.Sampling
{
    // Lightweight icon while the full desktop window has never been opened.
    // No control commands are handled here. Hand off to Qt on first interaction.
    internal sealed class StartupTray : IDisposable
    {
        private const int Callback = 0x8001;
        private const int Finish = 0x8002;
        private readonly Thread thread;
        private readonly ManualResetEvent ready = new ManualResetEvent(false);
        private readonly string path;
        private readonly Action<string> callback;
        private readonly IntPtr borrowedIcon;
        private IntPtr hwnd, previous;
        private WindowProcedure handler;
        private IconData icon;
        private uint restart;
        private bool visible;

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct IconData
        {
            public int Size;
            public IntPtr Window;
            public int Id, Flags, Message;
            public IntPtr Handle;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Tip;
            public int State, StateMask;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string Info;
            public int Timeout;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)] public string Title;
            public int InfoFlags;
            public Guid Guid;
            public IntPtr Balloon;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct Message
        {
            public IntPtr Window;
            public uint Code;
            public IntPtr WParam, LParam;
            public uint Time;
            public int X, Y, Private;
        }

        private delegate IntPtr WindowProcedure(IntPtr window, uint message, IntPtr w, IntPtr l);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern IntPtr CreateWindowExW(int exStyle, string cls, string title, uint style,
            int x, int y, int width, int height, IntPtr parent, IntPtr menu, IntPtr instance, IntPtr param);
        [DllImport("user32.dll")] private static extern IntPtr SetWindowLongPtrW(IntPtr h, int index, IntPtr proc);
        [DllImport("user32.dll")] private static extern IntPtr CallWindowProcW(IntPtr proc, IntPtr h, uint msg, IntPtr w, IntPtr l);
        [DllImport("user32.dll")] private static extern int GetMessageW(out Message msg, IntPtr h, int min, int max);
        [DllImport("user32.dll")] private static extern IntPtr DispatchMessageW(ref Message msg);
        [DllImport("user32.dll")] private static extern bool PostMessageW(IntPtr h, int msg, IntPtr w, IntPtr l);
        [DllImport("user32.dll")] private static extern void PostQuitMessage(int code);
        [DllImport("user32.dll")] private static extern bool DestroyWindow(IntPtr h);
        [DllImport("user32.dll")] private static extern bool DestroyIcon(IntPtr icon);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern IntPtr LoadImageW(IntPtr instance, string path, int type, int x, int y, int flags);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern uint RegisterWindowMessageW(string name);
        [DllImport("shell32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool Shell_NotifyIconW(int operation, ref IconData data);

        public StartupTray(string iconPath, Action<string> onAction = null, IntPtr iconHandle = default(IntPtr))
        {
            path = iconPath;
            callback = onAction;
            borrowedIcon = iconHandle;
            thread = new Thread(Run) { IsBackground = true, Name = "startup-tray" };
            thread.Start();
            ready.WaitOne();
        }

        public bool Visible { get { return visible; } }
        public string Error { get; private set; }

        private IntPtr OnMessage(IntPtr window, uint message, IntPtr w, IntPtr l)
        {
            if (message == Finish)
            {
                PostQuitMessage(0);
                return IntPtr.Zero;
            }
            if (message == Callback)
            {
                int mouse = (int)l;
                if (mouse == 0x202 || mouse == 0x205)
                    Signal(mouse == 0x202 ? "show" : "menu");
                return IntPtr.Zero;
            }
            if (message == restart && restart != 0 && !Shell_NotifyIconW(0, ref icon))
                Signal("show");
            return CallWindowProcW(previous, window, message, w, l);
        }

        private void Signal(string action)
        {
            if (callback != null)
            {
                callback(action);
                return;
            }
            try { Console.WriteLine("tray " + action); }
            catch (System.IO.IOException) { PostQuitMessage(0); }
        }

        private void Run()
        {
            try
            {
                hwnd = CreateWindowExW(0, "STATIC", "QDeck.Tray", 0x80000000, 0, 0, 0, 0,
                    IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero);
                Error = "window";
                if (hwnd == IntPtr.Zero)
                    return;
                handler = OnMessage;
                previous = SetWindowLongPtrW(hwnd, -4, Marshal.GetFunctionPointerForDelegate(handler));
                Error = "handler";
                if (previous == IntPtr.Zero)
                    return;
                restart = RegisterWindowMessageW("TaskbarCreated");
                icon.Size = Marshal.SizeOf(typeof(IconData));
                icon.Window = hwnd;
                icon.Id = 1;
                icon.Message = Callback;
                icon.Flags = 7;
                icon.Tip = "QDeck";
                icon.Handle = borrowedIcon != IntPtr.Zero ? borrowedIcon : LoadImageW(IntPtr.Zero, path, 1, 32, 32, 0x10);
                Error = "icon";
                if (icon.Handle == IntPtr.Zero)
                    return;
                if (!Shell_NotifyIconW(0, ref icon))
                {
                    Error = "shell-" + Marshal.GetLastWin32Error();
                    return;
                }
                visible = true;
                ready.Set();
                Message msg;
                while (GetMessageW(out msg, IntPtr.Zero, 0, 0) > 0)
                    DispatchMessageW(ref msg);
            }
            finally
            {
                if (visible)
                    Shell_NotifyIconW(2, ref icon);
                if (icon.Handle != IntPtr.Zero && borrowedIcon == IntPtr.Zero)
                    DestroyIcon(icon.Handle);
                if (hwnd != IntPtr.Zero)
                {
                    if (previous != IntPtr.Zero)
                        SetWindowLongPtrW(hwnd, -4, previous);
                    DestroyWindow(hwnd);
                }
                ready.Set();
            }
        }

        public void Dispose()
        {
            if (visible)
                PostMessageW(hwnd, Finish, IntPtr.Zero, IntPtr.Zero);
            thread.Join();
            ready.Dispose();
        }
    }
}
