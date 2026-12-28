using System;
using System.Runtime.InteropServices;

namespace QDeck.Sampling
{
    internal static class PeripheralShortcuts
    {
        [DllImport("user32.dll")]
        private static extern short GetAsyncKeyState(int key);

        internal static string Prepare(string action, int key, Func<string> scan)
        {
            return Resolve(action, key, vk => (GetAsyncKeyState(vk) & 0x8000) != 0, scan);
        }

        // Never sleep on the sampling thread. A held shortcut must not leak
        // modifiers into the touchpad gesture.
        internal static string Resolve(string action, int key, Func<int, bool> down, Func<string> scan)
        {
            if (key < 1 || key > 254) return "unavailable";
            if (down(key) || down(0x10) || down(0x11) || down(0x12) || down(0x5B) || down(0x5C))
                return "wait";
            switch (action)
            {
                case "toggle_touchpad": return "touchpad";
                case "identify_keyboard":
                case "toggle_internal_keyboard":
                    string snapshot = scan();
                    if (action == "identify_keyboard") return "verify " + snapshot;
                    // All manual backends still require a new foreground F8.
                    string[] fields = snapshot.Split(' ');
                    bool ready = fields.Length >= 4 && fields[0] == "1" && (fields[2] == "qdeck" || fields[2] == "filter" || fields[2] == "oem");
                    return (ready ? "arm " : "unavailable ") + snapshot;
                default: return "unavailable";
            }
        }
    }
}
