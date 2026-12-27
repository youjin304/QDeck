// Offline analysis of P005B0. Reads a firmware file, never sends device commands.
// Replay only the selected 8051 blocks. Hardware registers are byte arrays.
// Controller data starts after special transfers. Queue tests assume a pending
// byte and stop before translation or emission. No scan matrix is simulated.
using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;

internal static class KeyboardControllerCheck
{
    private static byte[] code;
    private static void Require(bool ok) {
        if (!ok) throw new InvalidDataException("Unexpected firmware or state");
    }

    private static int Entry(int command) {
        // Keil switch table in the controller command dispatcher.
        for (int p=0x5285; p<0x5318; p+=3) {
            if (code[p+2]!=command) continue;
            int jump=code[p]*256+code[p+1];
            Require(code[jump]==2);
            return code[jump+1]*256+code[jump+2];
        }
        throw new InvalidDataException("No table entry");
    }

    private sealed class State {
        internal byte[] ram=new byte[256], xram=new byte[65536];
        internal bool Inhibited { get { return (ram[0x20] & 16)!=0; } }

        private bool Bit(int index, int a) {
            if (index==4) return Inhibited;
            Require(index==0xe1 || index==0xe2);
            return (a & (1<<(index-0xe0)))!=0;
        }

        internal void Run(int pc) {
            var returns=new Stack<int>();
            Func<int> next=()=>code[pc++];
            Func<int> word=()=>next()*256+next();
            int a=0, dp=0, r0=0;
            bool carry=false;
            for(int i=0;i<128;i++) {
                if(returns.Count==0 && (pc==0x9798 || pc==0x90f3 || pc==0x8c8d)) return;
                int arg, delta;
                switch(next()) {
                    case 0x02: pc=word(); break;
                    case 0x12:
                        arg=word();
                        if(arg==0x4fd0 && pc==0x4ceb && returns.Count==0) return;
                        Require(arg==0x4dad || arg==0x97ca || arg==0x3a77 || arg==0x4131 || arg==0x4106);
                        returns.Push(pc); pc=arg; break;
                    case 0x14: a=(a-1)&255; break;
                    case 0x20: case 0x30:
                        bool set=code[pc-1]==0x20;
                        arg=next(); delta=(sbyte)next();
                        if(Bit(arg,a)==set) pc+=delta;
                        break;
                    case 0x22:
                        if(returns.Count==0) return;
                        pc=returns.Pop(); break;
                    case 0x04: a=(a+1)&255; break;
                    case 0x2d: case 0x34:
                        arg=code[pc-1]==0x2d ? ram[5] : next()+(carry ? 1 : 0);
                        a+=arg; carry=a>255; a&=255; break;
                    case 0x40: delta=(sbyte)next(); if(carry) pc+=delta; break;
                    case 0x44: a|=next(); break;
                    case 0x4f: a|=ram[7]; break;
                    case 0x54: a&=next(); break;
                    case 0x60: case 0x70:
                        bool zero=code[pc-1]==0x60;
                        delta=(sbyte)next(); if((a==0)==zero) pc+=delta; break;
                    case 0x64: a^=next(); break;
                    case 0x6f: a^=ram[7]; break;
                    case 0x74: a=next(); break;
                    case 0x78: r0=next(); break;
                    case 0x7e: ram[6]=(byte)next(); break;
                    case 0x7f: ram[7]=(byte)next(); break;
                    case 0x80: delta=(sbyte)next(); pc+=delta; break;
                    case 0x90: dp=word(); break;
                    case 0x94:
                        a-=next()+(carry ? 1 : 0); carry=a<0; a&=255; break;
                    case 0xae: ram[6]=ram[next()]; break;
                    case 0xaf: ram[7]=ram[next()]; break;
                    case 0xb4: arg=next(); delta=(sbyte)next(); carry=a<arg; if(a!=arg) pc+=delta; break;
                    case 0xc2: Require(next()==4); ram[0x20]&=0xef; break;
                    case 0xc3: carry=false; break;
                    case 0xc4: a=((a<<4)|(a>>4))&255; break;
                    case 0xcf: arg=ram[7]; ram[7]=(byte)a; a=arg; break;
                    case 0xd2: Require(next()==4); ram[0x20]|=0x10; break;
                    case 0xe0: a=xram[dp]; break;
                    case 0xe4: a=0; break;
                    case 0xe5: a=ram[next()]; break;
                    case 0xe6: a=ram[r0]; break;
                    case 0xed: a=ram[5]; break;
                    case 0xee: a=ram[6]; break;
                    case 0xef: a=ram[7]; break;
                    case 0xf0: xram[dp]=(byte)a; break;
                    case 0xf5:
                        arg=next();
                        if(arg==0x82) dp=(dp&0xff00)|a;
                        else if(arg==0x83) dp=(dp&255)|(a<<8);
                        else ram[arg]=(byte)a;
                        break;
                    case 0xf6: ram[r0]=(byte)a; break;
                    case 0xfd: ram[5]=(byte)a; break;
                    case 0xfe: ram[6]=(byte)a; break;
                    case 0xff: ram[7]=(byte)a; break;
                    default: throw new InvalidDataException("Unexpected instruction at "+(pc-1).ToString("X"));
                }
            }
            throw new InvalidDataException("Step limit");
        }
    }

    static void CheckRecovery(int inhibit, int resume) {
        // The inhibit handler does not initialize or replenish the counters.
        // Test both qualifying and disqualifying states and an exhausted window.
        foreach(int mode in new[]{0,0x10})
        foreach(int gate in new[]{0,4}) {
            var s=new State();
            s.xram[0x100]=(byte)mode;
            s.xram[0x343]=(byte)gate;
            s.Run(0xcad2);
            Require(s.xram[0x83d]==30 && s.xram[0x83e]==180 && s.xram[0x83f]==6);
            bool eligible=mode==0x10 && gate==4;
            for(int i=0;i<29;i++) s.Run(0x9754);
            Require(s.xram[0x83d]==(eligible?1:30));
            for(int i=0;i<7;i++) {
                s.Run(inhibit);
                s.Run(0x9754);
                Require(s.Inhibited==(!eligible || i==6));
                Require(s.xram[0x83f]==(eligible?Math.Max(0,5-i):6));
            }
            s.xram[0x83d]=s.xram[0x83e]=0;
            s.xram[0x83f]=6;
            s.Run(inhibit);
            for(int i=0;i<256;i++) s.Run(0x9754);
            Require(s.Inhibited && s.xram[0x83f]==6);
            s.Run(resume);
            Require(!s.Inhibited);
        }
        Console.WriteLine("PASS conditional recovery and exhausted counters");
    }

    static void CheckQueue(int inhibit, int resume) {
        foreach(int gate in new[]{0,4})
        foreach(int path in new[]{resume,0x4cc5})
        for(int head=0;head<16;head++) {
            var s=new State();
            s.xram[0x343]=(byte)gate;
            // One synthetic entry, including wraparound. No real keyboard input.
            byte pending=(byte)((((head+1)&15)<<4)|head);
            s.ram[0x4a]=pending;
            s.xram[head]=0x42;
            s.Run(inhibit);
            s.Run(0x8c6d);
            Require(s.ram[0x4a]==pending && s.xram[0x69c]==0);
            s.Run(path);
            for(int i=0;i<(gate==4?150:0);i++) {
                s.Run(0x8c6d);
                Require(s.ram[0x4a]==pending && s.xram[0x69c]==0);
                s.Run(0x90ea);
            }
            s.Run(0x8c6d);
            Require(s.xram[0x69c]==1 && s.ram[7]==0x42);
            Require(s.ram[0x4a]==(((head+1)&15)*17));
            s.xram[0x69c]=0;
            s.Run(0x8c6d);
            Require(s.xram[0x69c]==0);
        }
        Console.WriteLine("PASS 64 queue cases: pending byte retained and later dequeued");
    }

    static void Main(string[] args) {
        var image=File.ReadAllBytes(args[0]);
        int start=image.Length==0x1001000 ? 0x1000 : 0x600000;
        Require(image.Length==0x1001000 || image.Length==0x1000000);
        code=new byte[0x40000];
        Buffer.BlockCopy(image,start,code,0,code.Length);
        using(var sha=SHA256.Create())
            Require(BitConverter.ToString(sha.ComputeHash(code)).Replace("-","").ToLowerInvariant()
                =="0af38875d592c88ea5002c49cd93ebed858bc4369e70965228134d3d9a5dae2e");
        int inhibit=Entry(0xad), resume=Entry(0xae);
        Require(inhibit==0x4d9d && resume==0x4dad);
        int count=0;
        foreach(int gate in new[]{0,4})
        foreach(int path in new[]{resume,0x4cc5})
        for(int b=0;b<256;b++) {
            State s=new State();
            s.ram[0xb2]=(byte)b;
            s.ram[0x32]=(byte)b;
            s.xram[0x343]=(byte)gate;
            s.Run(inhibit);
            Require((s.ram[0x20]&16)!=0 && s.ram[0xb2]==(b|1));
            s.Run(path);
            Require((s.ram[0x20]&16)==0 && s.ram[0xb2]==(b&254));
            Require(s.xram[0x125]==(gate==4 ? 150 : 0));
            if(path!=resume) Require(s.ram[7]==b);
            count++;
        }
        Console.WriteLine("PASS {0} offline controller transitions",count);
        CheckRecovery(inhibit,resume);
        CheckQueue(inhibit,resume);
    }
}
