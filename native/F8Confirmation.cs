using System;
using System.Runtime.InteropServices;

namespace QDeck.Sampling
{
    // Single-use proof for an explicit session. Only a complete, unmodified F8
    // tap from one raw input device may advance to inventory verification.
    internal sealed class F8Confirmation
    {
        [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
        private string pressed, confirmed;
        private IntPtr source;
        private long since;
        private bool waitForUp;

        private static bool Down(int key) { return (GetAsyncKeyState(key) & 0x8000) != 0; }
        internal static bool F8Down() { return Down(0x77); }
        internal static bool Modified() {
            return Down(0x10) || Down(0x11) || Down(0x12) || Down(0x5b) || Down(0x5c);
        }

        internal void Reset(bool held) {
            pressed=confirmed=null;
            source=IntPtr.Zero;
            waitForUp=held;
        }

        internal void Observe(string id, IntPtr device, bool down, bool allowed, long now) {
            if (!allowed || String.IsNullOrEmpty(id) || device==IntPtr.Zero || waitForUp) {
                Reset(down);
                return;
            }
            if (down) {
                if (pressed!=null) { Reset(true); return; } // repeat or two keyboards
                confirmed=null;
                source=device;
                pressed=id;
                since=now;
                return;
            }
            bool match=source==device && pressed==id && now>=since && now-since<=2000;
            Reset(false);
            if (match) { confirmed=id; since=now; }
        }

        internal string Take(bool allowed, long now) {
            if (!allowed) { Reset(pressed!=null || waitForUp); return null; }
            if (confirmed==null) return null;
            string id=confirmed;
            confirmed=null;
            return now>=since && now-since<750 ? id : null;
        }
    }
}
