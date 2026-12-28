using System;
using System.IO;
using System.Security.Cryptography;

// Static compatibility check. All inputs are data files. File offsets below
// are specific to these three reviewed x64 images. No DLL/driver is loaded.
internal static class Ps2FeatureCheck
{
    static byte[] Sample(string path,string expected)
    {
        var bytes=File.ReadAllBytes(path);
        using (var sha=SHA256.Create())
            if (BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-","")!=expected)
                throw new InvalidDataException("Unreviewed image: "+Path.GetFileName(path));
        return bytes;
    }

    static void Require(bool ok)
    {
        if (!ok) throw new InvalidDataException("Unexpected HID layout or branch");
    }

    // Only short HID items occur in this descriptor. Count data bits per
    // feature report, excluding the report ID until the final conversion.
    static int[] Features(byte[] image)
    {
        const int start=0x3c00;
        int end=start+BitConverter.ToInt32(image,start+0x12c);
        int id=0,width=0,count=0;
        var bits=new int[256];
        for (int i=start;i<end;) {
            int item=image[i++];
            int length=item&3;
            if (length==3) length=4;
            Require(item!=0xfe && i+length<=end);
            int value=0;
            for (int j=0;j<length;j++) value|=image[i++]<<(j*8);
            switch (item&0xfc) {
                case 0x84: id=value; break;
                case 0x74: width=value; break;
                case 0x94: count=value; break;
                case 0xb0: bits[id]+=width*count; break;
            }
        }
        for (int i=0;i<bits.Length;i++)
            if (bits[i]>0) bits[i]=1+(bits[i]+7)/8;
        return bits;
    }

    static int AboveOrEqual(byte[] bytes,int pc)
    {
        Require(bytes[pc]==0x0f && bytes[pc+1]==0x83);
        return pc+6+BitConverter.ToInt32(bytes,pc+2);
    }

    static int Main(string[] args)
    {
        if (args.Length!=3) return 2;
        try {
            var mini=Sample(args[0],"81ED0F6749E8B0E502082FBDA82EF10D803422AECEDC2361DC6CA5B3BE4BFA33");
            var cls=Sample(args[1],"9BDCFAB6B7443C52B3035F29D6BD865D8883AADE7F8058456B287A9F741AA15F");
            var api=Sample(args[2],"E8043B16F4D7FD2B815FFD1638D2DEF7BE4C0E0E324FE2DCEE3B262BDCE0D2AC");
            var sizes=Features(mini);
            // Miniport .text uses raw offset RVA-0xc00. GET accepts at least
            // its own minimum. The completion count is a separate constant.
            int getId=mini[0x10b4-0xc00], setId=mini[0x1121-0xc00];
            int readMin=mini[0x10ba-0xc00], writeMin=mini[0x1127-0xc00];
            int completed=BitConverter.ToInt32(mini,0x10f6-0xc00);
            int capacity=Math.Max(sizes[getId],sizes[setId]);
            Require(getId==9 && setId==10 && sizes[9]==11 && sizes[10]==17);
            Require(readMin==12 && writeMin==17 && completed==12);
            // GET skips the length replacement used by SET; the caller's
            // output capacity remains in ESI until HID_XFER_PACKET is built.
            int get=AboveOrEqual(cls,0xa408), set=AboveOrEqual(cls,0x9f54);
            Require(get==0xa057 && set==0xa055 && cls[set]==0x8b && cls[set+1]==0xf0);
            Require(cls[0xa421]==0x89 && cls[0xa422]==0x70 && cls[0xa423]==8);
            Require(api[0x3812]==0x0f && api[0x3813]==0x95 && api[0x3814]==0xc0);
            for (int n=0;n<=64;n++) {
                int passedGet=n<sizes[getId] ? 0 : n;
                int passedSet=n<sizes[setId] ? 0 : sizes[setId];
                Require((passedGet>=readMin)==(n>=12));
                Require((passedSet>=writeMin)==(n>=17));
            }
            Console.WriteLine("PASS model: collection {0}, GET minimum {1}, completion {2}, SET {3}.",
                              capacity,readMin,completed,writeMin);
            Console.WriteLine("HidD_GetFeature returns Boolean only. Actual I/O is unverified.");
            return 0;
        } catch (IOException e) { Console.Error.WriteLine(e.Message); return 2; }
        catch (InvalidDataException e) { Console.Error.WriteLine(e.Message); return 2; }
    }
}
