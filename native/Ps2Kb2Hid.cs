using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;

namespace QDeck.Sampling
{
    // Offline adapter only. No HID transport or command-line activation in QDeck.
    // Bind the reviewed report layout to one internal parent, never a brand or model.
    internal sealed class Ps2Binding
    {
        internal const string ReviewedImage="81ED0F6749E8B0E502082FBDA82EF10D803422AECEDC2361DC6CA5B3BE4BFA33";
        internal string Service, Image, Parent, ControlId;
        internal int ControlCount;
        internal Ps2Layout.Caps ControlCaps;
        internal Ps2Layout.Value[] ControlValues;
        internal bool ControlEnabled;
        internal Func<string,string> Role;

        internal string Target(List<KeyboardNode> nodes)
        {
            if (Service!="Ps2Kb2Hid" || Image!=ReviewedImage || !ControlEnabled ||
                ControlCount!=1 || !Ps2Layout.Matches(ControlCaps,ControlValues) || Role==null ||
                String.IsNullOrEmpty(Parent) || !Parent.StartsWith(@"ACPI\",StringComparison.Ordinal) ||
                String.IsNullOrEmpty(ControlId) || nodes==null) return null;
            var inside=nodes.Where(n=>n.Internal).ToArray();
            if (Keyboards.InspectPs2Stack(nodes)!=Keyboards.Ps2Stack.NoInterceptionDetected ||
                nodes.Any(n=>String.IsNullOrEmpty(n.Id)) ||
                nodes.Select(n=>n.Id).Distinct(StringComparer.OrdinalIgnoreCase).Count()!=nodes.Count)
                return null;
            KeyboardNode typing=null;
            foreach (var n in inside) {
                if (!n.Enabled || n.Group!=Parent || !n.Id.StartsWith(@"HID\",StringComparison.Ordinal))
                    return null;
                string role=Role(n.Id);
                if (role=="special") continue;
                if (role!="typing" || typing!=null) return null;
                typing=n;
            }
            if (typing==null) return null;
            var parts=typing.Id.Split('\\');
            var control=ControlId.Split('\\');
            if (parts.Length!=3 || parts[2].Length==0 || !parts[1].EndsWith("&COL02",StringComparison.Ordinal) ||
                control.Length!=3 || control[0]!="HID" || control[2].Length==0 ||
                control[1]!=parts[1].Substring(0,parts[1].Length-6)+"&COL05") return null;
            return Keyboards.Identity(inside.Concat(new[]{
                new KeyboardNode {Id=ControlId, Group=Parent, HardwareId=Image}
            }));
        }

        internal static bool Linked(List<KeyboardNode> nodes,string source,string selected)
        {
            return !String.IsNullOrEmpty(source) && !String.IsNullOrEmpty(selected) &&
                   nodes.Any(n=>n.Id==source && !n.Internal && !String.IsNullOrEmpty(n.Group)) &&
                   Keyboards.Accepts(nodes,source,selected);
        }
    }

    // Both peers run this check independently. No renewal after a gap, device
    // removal or sleep. A new connection requires a new session and fresh input.
    internal sealed class Ps2Watch
    {
        private long first=-1, second=-1, input=-1, last=-1;
        private bool ended;

        // The UI can also observe both background peers without ever arming.
        // Check the previous samples too: two new timestamps must not hide a pause.
        internal bool PeersAlive(long now,long a,long b)
        {
            if (ended) return false;
            ended=now<last || a<first || b<second ||
                !KeyboardTiming.Fresh(now,a) || !KeyboardTiming.Fresh(now,b) ||
                (last>=0 && (!KeyboardTiming.Fresh(now,first) || !KeyboardTiming.Fresh(now,second)));
            last=now; first=a; second=b;
            return !ended;
        }

        internal bool Check(long now,long uiBeat,long peerBeat,long externalInput,bool sameConnection)
        {
            if (!PeersAlive(now,uiBeat,peerBeat)) return false;
            ended=!sameConnection || externalInput<input || externalInput>now ||
                (input<0 && !KeyboardTiming.Fresh(now,externalInput));
            input=externalInput;
            return !ended;
        }
    }

    // Abstract states, not wire values. Only an initially empty selection is eligible.
    // A read must include both the enable flag and the exact class selection.
    internal enum Ps2State { Unknown, Clear, TypingSelected, TypingBlocked, Other }
    internal interface IPs2Recovery
    {
        string Target { get; }
        // This token denotes the lifetime of the extension, not a PnP ID.
        Guid Lifetime { get; }
        Ps2State Observe();
        Ps2State ReadForRecovery(string target,Guid lifetime);
        void Disable();
        void ClearSelection();
    }

    internal interface IPs2State : IPs2Recovery
    {
        Ps2State Read();
        void SelectTyping();
        void Enable();
    }

    internal enum Ps2Result { Refused, Active, Restored, Unconfirmed, Pending, ObservedClear, Ready }

    internal sealed class Ps2Session
    {
        private readonly IPs2State device;
        private readonly string target, journal;
        private readonly Guid lifetime;
        private readonly Ps2Recovery recovery;
        private bool attempted;
        private volatile bool interrupted;

        internal Ps2Session(IPs2State device,string target,string journal,Guid session)
        {
            if (device==null) throw new ArgumentNullException("device");
            this.device=device;
            this.target=target;
            this.journal=journal;
            lifetime=device.Lifetime;
            recovery=new Ps2Recovery(()=>device,target,journal,session,lifetime);
        }

        // A power/PnP callback must never wait for an I/O operation.
        internal void InterruptForTransition() { interrupted=true; }

        private bool SameLifetime()
        {
            return lifetime!=Guid.Empty && device.Lifetime==lifetime;
        }

        internal Ps2Result Start(Func<bool> healthy,Func<int,bool> waitForRetry=null)
        {
            // A busy session is not a reason to queue another enable.
            return recovery.Finish(recovery.Serialized(()=>Arm(healthy),false),waitForRetry);
        }

        private Ps2Result Arm(Func<bool> healthy)
        {
            if (attempted) return Ps2Result.Refused;
            attempted=true;
            try {
                if (!healthy() || interrupted || !SameLifetime() || device.Target!=target ||
                    device.Observe()!=Ps2State.Clear || !SameLifetime())
                    return Ps2Result.Refused;
                byte[] data=Encoding.ASCII.GetBytes(recovery.Record);
                using (var file=new FileStream(journal,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                    file.Write(data,0,data.Length);
                    file.Flush(true);
                }
            } catch (Exception) { return Ps2Result.Unconfirmed; }

            // A matching mask appearing between preflight and the first write
            // belongs to someone else. Never use Undo to clear it.
            try {
                var before=device.Read();
                if (!recovery.Owns(device)) return Ps2Result.Unconfirmed;
                if (before!=Ps2State.Clear || !healthy() || interrupted || !SameLifetime()) {
                    File.Delete(journal);
                    return before==Ps2State.Clear ? Ps2Result.Restored : Ps2Result.Refused;
                }
            } catch (Exception) { return Ps2Result.Unconfirmed; }
            try {
                device.SelectTyping();
                if (device.Read()==Ps2State.TypingSelected && recovery.Owns(device) && healthy() &&
                    !interrupted && SameLifetime()) {
                    device.Enable();
                    if (device.Observe()==Ps2State.TypingBlocked && recovery.Owns(device) && healthy() &&
                        !interrupted && SameLifetime())
                        return Ps2Result.Active;
                }
            } catch (Exception) { /* A failed operation may already have changed state. */ }
            return recovery.Undo(device,3);
        }

        internal Ps2Result Restore(Func<int,bool> waitForRetry=null)
        {
            interrupted=true;
            return recovery.Restore(waitForRetry);
        }

        private static bool Delay(int ms) { Thread.Sleep(ms); return true; }

        // All peers know the journal path before enabling the mask.
        // A peer that stopped while holding the mutex must not be reported as
        // restored. Never continue a previous session after a restart.
        internal Ps2Result Monitor(string ready,Func<bool> healthy,Func<int,bool> waitForRetry=null)
        {
            // Readiness is a one-session acknowledgement, never a substitute
            // for the independent peer's live heartbeat or device checks.
            if (ready!=recovery.Record || lifetime==Guid.Empty) return Ps2Result.Refused;
            if (waitForRetry==null) waitForRetry=Delay;
            try {
                var result=Start(healthy,waitForRetry);
                if (result!=Ps2Result.Active) return result;
                // A responsive UI and a live peer do not prove that the
                // controller can still communicate. Only the writer polls it.
                var poll=Stopwatch.StartNew();
                while (!interrupted && healthy()) {
                    if (poll.ElapsedMilliseconds>=250) {
                        var state=recovery.Serialized(()=>recovery.Owns(device) && SameLifetime() &&
                            device.Observe()==Ps2State.TypingBlocked && SameLifetime() && recovery.Owns(device)
                            ? Ps2Result.Active : Ps2Result.Unconfirmed,false);
                        if (state!=Ps2Result.Active) break;
                        poll.Restart();
                    }
                    Thread.Sleep(25);
                }
            } catch (Exception) { /* Lost supervision. */ }
            return Restore(waitForRetry);
        }
    }

    // The supervisor has no selection or enable method. Pin the original
    // intent once, including across reconnects and a long wait for the writer.
    internal sealed class Ps2Recovery
    {
        private readonly Func<IPs2Recovery> connect;
        private readonly string target, journal;
        private readonly Guid lifetime;
        internal readonly string Record;
        private IPs2Recovery standby;
        private bool attemptedStandby, tryFresh;

        // The offline factory owns its endpoints for the duration of this peer.
        internal Ps2Recovery(Func<IPs2Recovery> connect,string target,string journal,Guid session,Guid lifetime)
        {
            if (connect==null || String.IsNullOrEmpty(target) || target.Length!=64 ||
                !target.All(Uri.IsHexDigit) || session==Guid.Empty) throw new ArgumentException();
            this.connect=connect;
            this.target=target;
            this.journal=journal;
            this.lifetime=lifetime;
            Record="ps2-v2 "+session.ToString("N")+" "+target+" "+lifetime.ToString("N");
        }

        internal bool Owns(IPs2Recovery device)
        {
            return device.Target==target && File.ReadAllText(journal,Encoding.ASCII)==Record;
        }

        private bool Matches(IPs2Recovery device)
        {
            return device!=null && lifetime!=Guid.Empty &&
                device.Target==target && device.Lifetime==lifetime;
        }

        // Only the independent rescue process calls this, before publishing
        // its first heartbeat. Keep the verified endpoint for a later outage.
        internal string Prepare()
        {
            if (attemptedStandby) return null;
            attemptedStandby=true;
            try {
                var result=Serialized(()=>{
                    if (lifetime==Guid.Empty || File.Exists(journal)) return Ps2Result.Refused;
                    var candidate=connect();
                    if (!Matches(candidate) || candidate.Observe()!=Ps2State.Clear ||
                        !Matches(candidate) || File.Exists(journal)) return Ps2Result.Refused;
                    standby=candidate;
                    return Ps2Result.Ready;
                },false);
                return result==Ps2Result.Ready ? Record : null;
            } catch (Exception) { return null; }
        }

        internal Ps2Result Serialized(Func<Ps2Result> action,bool restoring)
        {
            using (var gate=new Mutex(false,@"Local\QDeck.Ps2Offline."+target)) {
                try {
                    if (!gate.WaitOne(restoring ? 4000 : 0))
                        return restoring ? Ps2Result.Pending : Ps2Result.Unconfirmed;
                }
                catch (AbandonedMutexException) { /* Peer died inside a transition. */ }
                try { return action(); }
                finally { gate.ReleaseMutex(); }
            }
        }

        private Ps2Result Pass(int attempts)
        {
            return Serialized(()=>{
                IPs2Recovery device=null;
                try {
                    // If the prepared endpoint timed out, alternate with fresh
                    // opens. A failed open must not discard a usable standby.
                    if (standby!=null && !Matches(standby)) standby=null;
                    if (standby!=null && !tryFresh) {
                        device=standby;
                        tryFresh=true;
                    } else {
                        tryFresh=false;
                        device=connect();
                    }
                }
                catch (IOException) { return Ps2Result.Pending; }
                catch (TimeoutException) { return Ps2Result.Pending; }
                catch (UnauthorizedAccessException) {
                    // A denied new open does not establish whether a previously
                    // opened endpoint is still available. Never retry via a
                    // retired endpoint.
                    return standby!=null ? Ps2Result.Pending : Ps2Result.Unconfirmed;
                }
                catch (Exception) { return Ps2Result.Unconfirmed; }
                if (device==null) return Ps2Result.Pending;
                return Undo(device,attempts);
            },true);
        }

        internal Ps2Result Restore(Func<int,bool> waitForRetry=null)
        {
            return Finish(Pass(3),waitForRetry);
        }

        // Never hold the mutex during backoff. A busy writer is not proof
        // of recovery or permission to race.
        internal Ps2Result Finish(Ps2Result result,Func<int,bool> waitForRetry)
        {
            int delay=250;
            while (result==Ps2Result.Pending) {
                if (waitForRetry==null || !waitForRetry(delay)) return Ps2Result.Unconfirmed;
                result=Pass(1);
                delay=Math.Min(delay*2,2000);
            }
            return result;
        }

        internal Ps2Result Monitor(Func<bool> healthy,Func<int,bool> waitForRetry)
        {
            try {
                while ((!attemptedStandby || Matches(standby)) && healthy()) Thread.Sleep(25);
            } catch (Exception) { /* Lost supervision. */ }
            return Restore(waitForRetry);
        }

        // Recovery-only startup. Never choose a device from a path in the record.
        internal static Ps2Result Recover(Func<IPs2Recovery> connect,string target,string journal,
                                          Func<int,bool> waitForRetry=null)
        {
            try {
                var fields=File.ReadAllText(journal,Encoding.ASCII).Split(' ');
                Guid session, original;
                if (fields.Length!=4 || fields[0]!="ps2-v2" || fields[2]!=target ||
                    !Guid.TryParseExact(fields[1],"N",out session) ||
                    !Guid.TryParseExact(fields[3],"N",out original) || original==Guid.Empty)
                    return Ps2Result.Unconfirmed;
                return new Ps2Recovery(connect,target,journal,session,original).Restore(waitForRetry);
            } catch (Exception) { return Ps2Result.Unconfirmed; }
        }

        internal Ps2Result Undo(IPs2Recovery device,int attempts)
        {
            // Retry after a lost reply, including a failure after the actual write.
            for (int i=0;i<attempts;i++) {
                try {
                    // Give a temporarily unreadable reply slot time to recover.
                    // Always re-check ownership and read from scratch before writing.
                    if (i>0) Thread.Sleep(i==1 ? 40 : 120);
                    if (!Owns(device)) return Ps2Result.Unconfirmed;
                    if (device==standby && !Matches(device)) {
                        standby=null;
                        return Ps2Result.Pending;
                    }
                    Guid observed=device.Lifetime;
                    bool original=observed!=Guid.Empty && observed==lifetime;
                    var state=original ? device.ReadForRecovery(target,lifetime) : device.Observe();
                    if (device.Lifetime!=observed) continue;
                    if (observed==Guid.Empty) {
                        // No extension identity: a clear sample is useful to
                        // report, but cannot retire the old recovery record.
                        if (!Owns(device)) return Ps2Result.Unconfirmed;
                        if (state==Ps2State.Clear) return Ps2Result.ObservedClear;
                        if (state==Ps2State.Other) return Ps2Result.Unconfirmed;
                        continue;
                    }
                    // A new extension may already be clear. An identical mask
                    // on it is not ours, even if the instance ID was reused.
                    if (state==Ps2State.TypingBlocked) {
                        if (!Owns(device) || observed!=lifetime || device.Lifetime!=observed) return Ps2Result.Unconfirmed;
                        device.Disable();
                        if (!Owns(device)) return Ps2Result.Unconfirmed;
                        state=device.ReadForRecovery(target,lifetime);
                    }
                    if (state==Ps2State.TypingSelected) {
                        if (!Owns(device) || observed!=lifetime || device.Lifetime!=observed) return Ps2Result.Unconfirmed;
                        device.ClearSelection();
                        if (!Owns(device)) return Ps2Result.Unconfirmed;
                        state=device.Observe();
                    }
                    if (state==Ps2State.Other) return Ps2Result.Unconfirmed;
                    if (state==Ps2State.Clear && Owns(device) && device.Lifetime==observed) {
                        File.Delete(journal);
                        return Ps2Result.Restored;
                    }
                } catch (FileNotFoundException) {
                    // Another peer may already have completed and removed the record.
                    try {
                        if (File.Exists(journal) || device.Target!=target) return Ps2Result.Unconfirmed;
                        Guid observed=device.Lifetime;
                        // A dead channel cannot verify another peer's success.
                        // With no intent left it has no authority to retry.
                        if (observed==Guid.Empty) return Ps2Result.Unconfirmed;
                        var state=device.Observe();
                        if (state==Ps2State.Clear && observed==device.Lifetime &&
                            device.Target==target && !File.Exists(journal))
                            return Ps2Result.Restored;
                    } catch (Exception) { }
                    return Ps2Result.Unconfirmed;
                } catch (IOException) { }
                catch (InvalidDataException) { }
                catch (TimeoutException) { }
                catch (Exception) { return Ps2Result.Unconfirmed; }
            }
            return Ps2Result.Pending;
        }
    }
}
