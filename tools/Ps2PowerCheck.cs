using System;
using System.IO;
using System.Security.Cryptography;

// Offline only. Extract the operands of the reviewed stores from a local PE
// file. Never load the image or call any driver entry point. This checks a
// model of the direct writes, not Windows, the lower stack, or actual hardware.
internal static class Ps2PowerCheck
{
    const string Reviewed="81ED0F6749E8B0E502082FBDA82EF10D803422AECEDC2361DC6CA5B3BE4BFA33";
    static byte[] image;

    static void Require(bool ok)
    {
        if (!ok) throw new InvalidDataException("Unexpected image or replay result");
    }

    // The hash pins the section layout (.text, PAGE, INIT).
    static int Offset(int rva)
    {
        if (rva>=0x1000 && rva<0x4000) return rva-0x1000+0x400;
        if (rva>=0x7000 && rva<0x7800) return rva-0x7000+0x4200;
        if (rva>=0x8000 && rva<0x8200) return rva-0x8000+0x4a00;
        throw new InvalidDataException();
    }

    static byte B(int rva) { return image[Offset(rva)]; }
    static int D(int rva) { return BitConverter.ToInt32(image,Offset(rva)); }
    static int Relative(int operand) { return operand+4+D(operand); }

    // Check the reviewed x64 entry points and the literal displacements in
    // this image. This cannot rule out aliases, indirect writes or a reset
    // performed elsewhere in the stack.
    static void CheckReleasePaths()
    {
        // IRP_MJ_CREATE and IRP_MJ_CLOSE share a completion-only handler.
        Require(Relative(0x8019)==0x72c0 && D(0x8020)==0x80 && B(0x802e)==0x70);
        Require(B(0x72d4)==0xfd && B(0x72d5)==0x74 && 0x72d7+B(0x72d6)==0x72de &&
                B(0x72e1)==0x38 && B(0x72e4)==0x30 && Relative(0x72ec)==0x4038 &&
                B(0x72f7)==0xc3);
        Require(Relative(0x806a)==0x73a0 && B(0x8071)==0x68 &&
                B(0x73a0)==0xc2 && B(0x73a1)==0 && B(0x73a2)==0);

        // Trace WRITE_REPORT to IOCTL_KEYBOARD_SET_INDICATORS, separate
        // from the Feature command dispatcher. No IOCTL is issued here.
        Require(Relative(0x8040)==0x24f0 && D(0x8047)==0xe8);
        int output=D(0x258f)+B(0x259b)+B(0x25a0)+B(0x25a5);
        Require(output==0xb000f && 0x25a8+B(0x25a7)==0x25c4 && Relative(0x25ce)==0x1be0);
        Require(B(0x1c08)==2 && D(0x1c14)==4 && D(0x1c4a)==0xb0008 &&
                Relative(0x1c4f)==0x70e4);
        int set=D(0x263a)+B(0x2642)+D(0x2646);
        Require(set==0xb0191 && set+B(0x264e)==0xb0192 &&
                Relative(0x2672)==0x10fc && Relative(0x2662)==0x1094 &&
                B(0x1121)==10 && Relative(0x1144)==0x1308);

        // All literal offsets of the two fields in the pinned .text section.
        // Two stores, two getters and four accesses in input processing.
        int[] known={0x149f,0x14cb,0x14e3,0x14fe,0x18e6,0x18ef,0x1935,0x193d};
        int found=0;
        for (int rva=0x1000;rva<=0x3ffc;rva++) {
            int displacement=D(rva);
            if (displacement!=0x5be && displacement!=0x5bf) continue;
            Require(found<known.Length && known[found++]==rva);
        }
        Require(found==known.Length && B(0x14c9)==0x88 && B(0x14fc)==0x88);
        // The remaining fill call in .text targets a stack-local buffer.
        Require(D(0x275c)==0x244c8d48 && B(0x2760)==0x60 && Relative(0x2766)==0x3240);
        Console.WriteLine("PASS static paths: create/close, unload, LEDs, Feature, 8 literal field references.");
    }

    // Follow only the fixed minor-function comparisons at the PnP entry.
    static int Pnp(int minor)
    {
        int pc=0x2eb4, value=minor;
        bool equal=false;
        while (pc<0x2ef0) {
            switch (B(pc)) {
                case 0x85: equal=value==0; pc+=2; break;
                case 0x83:
                    if (B(pc+1)==0xe9) { value-=B(pc+2); equal=value==0; }
                    else { Require(B(pc+1)==0xf9); equal=value==B(pc+2); }
                    pc+=3;
                    break;
                case 0x0f:
                    Require(B(pc+1)==0x84);
                    pc=equal ? Relative(pc+2) : pc+6;
                    break;
                case 0x74: pc+=2+(equal ? (sbyte)B(pc+1) : 0); break;
                case 0xe9: pc=Relative(pc+1); break;
                default: throw new InvalidDataException();
            }
        }
        return pc;
    }

    static int Main(string[] args)
    {
        if (args.Length!=1) return 2;
        image=File.ReadAllBytes(args[0]);
        using (var sha=SHA256.Create()) {
            if (BitConverter.ToString(sha.ComputeHash(image)).Replace("-","")!=Reviewed) {
                Console.Error.WriteLine("Unsupported sample. No replay.");
                return 2;
            }
        }
        CheckReleasePaths();
        Require(Relative(0x8027)==0x71d0 && Relative(0x804e)==0x2e40 &&
                Relative(0x805c)==0x7500);
        for (int minor=0;minor<256;minor++) {
            int expected=minor==0 || minor==3 ? 0x2fb0 :
                minor==1 || minor==4 || minor==0x17 ? 0x2f5b :
                minor==2 ? 0x2f58 : minor==9 ? 0x2efb : minor==0x14 ? 0x2ef0 : 0x2f77;
            Require(Pnp(minor)==expected);
        }
        // AddDevice clears the extension. The PnP helper instead clears the
        // next IRP stack location, even though both call the same fill routine.
        int size=D(0x71e5);
        Require(size==D(0x809d) && size==0x810 && Relative(0x71f1)==0x3240 &&
                Relative(0x703f)==0x3240 && D(0x7028)==0x48);
        int gate=D(0x14fe), classes=D(0x14cb);
        int keys=B(0x752d), count=B(0x7538), modifiers=B(0x7550), consumer=B(0x7545);
        Require(gate==0x5be && classes==0x5bf && keys==0x4d && count==6 &&
                modifiers==0x4c && consumer==0x54);
        byte[] ext=new byte[size];
        for (int pair=0;pair<65536;pair++) {
            ext[gate]=(byte)pair;
            ext[classes]=(byte)(pair>>8);
            for (int i=modifiers;i<consumer+2;i++) ext[i]=0xff;
            Array.Clear(ext,keys,count);
            ext[modifiers]=0;
            Array.Clear(ext,consumer,2);
            Require(ext[modifiers]==0 && ext[keys+count-1]==0 && ext[consumer]==0);
            ext[0]=1;
            ext[0]&=B(0x2f71);
            Require(ext[0]==0 && BitConverter.ToUInt16(ext,gate)==pair);
            ext[0]|=B(0x2fde);
            Require(ext[0]==1 && BitConverter.ToUInt16(ext,gate)==pair);
            Array.Clear(ext,0,size);
            Require(BitConverter.ToUInt16(ext,gate)==0);
        }
        Console.WriteLine("PASS 256 PnP routes, 65536 flag pairs: power and stop/start retain, AddDevice clears.");
        return 0;
    }
}
