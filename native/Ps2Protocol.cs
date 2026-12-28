using System;
using System.IO;

namespace QDeck.Sampling
{
    // Buffer capacity and completed byte count are independent. In particular,
    // a Boolean success with an unknown byte count is not a complete report.
    internal struct Ps2Transfer
    {
        internal const int Capacity=Ps2Layout.FeatureCapacity;
        internal readonly byte[] Buffer;
        internal readonly int Transferred;
        internal readonly bool Success;

        internal Ps2Transfer(byte[] buffer,int transferred,bool success)
        {
            Buffer=buffer;
            Transferred=transferred;
            Success=success;
        }
    }

    // Offline replay of the reviewed image only. No HID handles, discovery or
    // live transport. A successful exchange alone does not confirm a transition.
    internal sealed class Ps2Protocol : IPs2State
    {
        private const int QueryVersion=0x1000, ReadRules=0x1101, ReadForward=0x1301;
        private const int SetGate=0x1400, ReadGate=0x1401, SetClasses=0x1402, ReadClasses=0x1403;
        private readonly Func<byte[],Ps2Transfer> replay;
        private readonly Func<string> target;
        private readonly Func<Guid> lifetime;
        private Guid verified;
        private bool recoveryOnly;
        private string verifiedTarget;
        private Ps2State verifiedState;
        private int tag=BitConverter.ToUInt16(Guid.NewGuid().ToByteArray(),0);
        private int frameLength;
        private volatile bool invalidated;

        internal Ps2Protocol(Func<string> target,Func<Guid> lifetime,Func<byte[],Ps2Transfer> replay)
        {
            this.target=target;
            this.lifetime=lifetime;
            this.replay=replay;
        }

        public string Target { get { return target(); } }
        public Guid Lifetime { get { return invalidated ? Guid.Empty : lifetime(); } }

        // Simulated handle removal or loss of notification coverage. Never
        // revive this endpoint on a later arrival at the same device path.
        internal void Invalidate() { invalidated=true; }

        private static int Word(byte[] bytes,int offset)
        {
            return bytes[offset] | bytes[offset+1]<<8;
        }

        private int Exchange(int operation,int value=0)
        {
            // The request ID is echoed, not a driver-issued ownership token.
            tag=tag%65535+1;
            byte[] request=new byte[Ps2Transfer.Capacity];
            request[0]=10;
            request[1]=(byte)tag;
            request[2]=(byte)(tag>>8);
            request[3]=(byte)operation;
            request[4]=(byte)(operation>>8);
            request[5]=(byte)(operation==SetGate ? 4 : operation==SetClasses ? 1 : 0);
            request[7]=(byte)value;
            if (invalidated) throw new IOException("Retired endpoint");
            var transfer=replay(request);
            if (invalidated) throw new IOException("Endpoint changed during transfer");
            var reply=transfer.Buffer;
            int count=transfer.Transferred;
            // Only these operations in the pinned image have a proven width.
            // ID 9 declares 11 bytes. The handler copies 12, including byte 11
            // (the high byte of a four-byte result). Never pad a general DWORD.
            int size;
            switch (operation) {
                case QueryVersion: size=2; break;
                case ReadClasses: size=1; break;
                case ReadRules: case ReadForward: case ReadGate:
                case SetGate: case SetClasses: size=4; break;
                default: throw new InvalidDataException();
            }
            if (!transfer.Success || reply==null || reply.Length!=Ps2Transfer.Capacity ||
                (count!=11 && count!=12) || (frameLength!=0 && count!=frameLength) ||
                reply[0]!=9 || reply[1]!=1 ||
                Word(reply,2)!=tag || Word(reply,4)!=operation || Word(reply,6)!=size)
                throw new InvalidDataException("Unconfirmed Ps2Kb2Hid reply");
            frameLength=count;
            // Short payloads leave bytes from the previous response in the slot.
            if (size==1) return reply[8];
            if (size==2) return Word(reply,8);
            // The three getters zero-extend one byte. Setters return 0 or 1.
            // Check every available high byte, even on the longer path.
            for (int i=9;i<count;i++)
                if (reply[i]!=0) throw new InvalidDataException("Unexpected result width");
            return reply[8];
        }

        private Ps2State Snapshot()
        {
            if (Exchange(ReadRules)!=0 || Exchange(ReadForward)!=0) return Ps2State.Other;
            int gate=Exchange(ReadGate), classes=Exchange(ReadClasses);
            if (gate==0 && classes==0) return Ps2State.Clear;
            if (gate==0 && classes==1) return Ps2State.TypingSelected;
            if (gate==1 && classes==1) return Ps2State.TypingBlocked;
            return Ps2State.Other;
        }

        public Ps2State Read()
        {
            return Inspect(Access.Arm,null,Guid.Empty);
        }

        public Ps2State ReadForRecovery(string expectedTarget,Guid expectedLifetime)
        {
            return Inspect(Access.Recovery,expectedTarget,expectedLifetime);
        }

        // A status check on a reused path must neither preserve an old
        // transition precondition nor issue a new one for the replacement.
        public Ps2State Observe()
        {
            return Inspect(Access.Observe,null,Guid.Empty);
        }

        private enum Access { Observe, Arm, Recovery }

        private Ps2State Inspect(Access access,string expectedTarget,Guid expectedLifetime)
        {
            verified=Guid.Empty;
            try {
                // Negotiate again after a failure, never partway through a
                // double read or between a precondition and its acknowledgement.
                frameLength=0;
                string original=Target;
                Guid current=Lifetime;
                if (access==Access.Recovery && (current!=expectedLifetime || original!=expectedTarget))
                    return Ps2State.Unknown;
                if ((access!=Access.Observe && current==Guid.Empty) || String.IsNullOrEmpty(original) ||
                    Exchange(QueryVersion)!=0x0102)
                    return Ps2State.Unknown;
                // The two fields are separate queries, not an atomic snapshot.
                var before=Snapshot();
                if (before!=Snapshot() || original!=Target || current!=Lifetime) return Ps2State.Unknown;
                if ((access==Access.Arm && (before==Ps2State.Clear || before==Ps2State.TypingSelected)) ||
                    (access==Access.Recovery && (before==Ps2State.TypingBlocked || before==Ps2State.TypingSelected))) {
                    recoveryOnly=access==Access.Recovery;
                    verified=current;
                    verifiedTarget=original;
                    verifiedState=before;
                }
                return before;
            } catch (InvalidDataException) { return Ps2State.Unknown; }
            catch (IOException) { return Ps2State.Unknown; }
            catch (TimeoutException) { return Ps2State.Unknown; }
        }

        private void Change(Ps2State required,int operation,int value)
        {
            Guid previous=verified;
            verified=Guid.Empty;
            if (previous==Guid.Empty || previous!=Lifetime || verifiedTarget!=Target ||
                verifiedState!=required || recoveryOnly!=(value==0))
                throw new InvalidOperationException("Device or transition no longer verified");
            if (Exchange(operation,value)!=1)
                throw new InvalidDataException("Ps2Kb2Hid rejected transition");
        }

        public void SelectTyping() { Change(Ps2State.Clear,SetClasses,1); }
        public void Enable() { Change(Ps2State.TypingSelected,SetGate,1); }
        public void Disable() { Change(Ps2State.TypingBlocked,SetGate,0); }
        public void ClearSelection() { Change(Ps2State.TypingSelected,SetClasses,0); }
    }
}
