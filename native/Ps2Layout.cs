using System.Runtime.InteropServices;

namespace QDeck.Sampling
{
    // Descriptor-only contract shared by the metadata tool and isolated replay.
    // No device calls. Layout follows HIDP_CAPS and HIDP_VALUE_CAPS (hidpi.h).
    internal static class Ps2Layout
    {
        internal const int FeatureCapacity=17;

        [StructLayout(LayoutKind.Explicit,Size=64)]
        internal struct Caps
        {
            [FieldOffset(0)] internal ushort Usage;
            [FieldOffset(2)] internal ushort Page;
            [FieldOffset(4)] internal ushort Input;
            [FieldOffset(6)] internal ushort Output;
            [FieldOffset(8)] internal ushort FeatureBytes;
            [FieldOffset(58)] internal ushort Buttons;
            [FieldOffset(60)] internal ushort Values;
            [FieldOffset(62)] internal ushort Indices;
        }
        [StructLayout(LayoutKind.Explicit,Size=72)]
        internal struct Value
        {
            [FieldOffset(0)] internal ushort Page;
            [FieldOffset(2)] internal byte Id;
            [FieldOffset(3)] internal byte Alias;
            [FieldOffset(12)] internal byte Range;
            [FieldOffset(18)] internal ushort Width;
            [FieldOffset(20)] internal ushort Count;
            [FieldOffset(68)] internal ushort First;
            [FieldOffset(70)] internal ushort Last;
        }

        private static bool Report(Value field,int id,int page,int first,int last)
        {
            // ReportCount is one per usage in these ranges. The inclusive
            // data-index span, not ReportCount alone, gives the payload size.
            return field.Id==id && field.Page==page && field.Alias==0 && field.Range==1 &&
                   field.Width==8 && field.Count==1 && field.First==first && field.Last==last;
        }

        internal static bool Matches(Caps caps,Value[] values)
        {
            if (caps.Page!=0x78 || caps.Usage!=1 || caps.Input!=0 || caps.Output!=0 ||
                caps.FeatureBytes!=FeatureCapacity || caps.Buttons!=0 || caps.Values!=2 ||
                caps.Indices!=26 || values==null || values.Length!=2) return false;
            int reply=values[0].Id==9 ? 0 : 1;
            return Report(values[reply],9,0x79,0,9) && Report(values[1-reply],10,0x7a,10,25);
        }
    }
}
