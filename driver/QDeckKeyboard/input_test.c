// User-mode stand-ins for kernel transport only. No device handles or Windows input APIs.
#include "lease.h"
typedef unsigned long ULONG, *PULONG;
typedef void VOID;
typedef void *PDEVICE_OBJECT;
typedef struct { unsigned short Flags; } PACKET, *PKEYBOARD_INPUT_DATA;
typedef void (*PSERVICE_CALLBACK_ROUTINE)(PDEVICE_OBJECT,PKEYBOARD_INPUT_DATA,
                                           PKEYBOARD_INPUT_DATA,PULONG);
typedef struct { PDEVICE_OBJECT ClassDeviceObject; PSERVICE_CALLBACK_ROUTINE ClassService; } CONNECT_DATA;
typedef struct { int lock; CONNECT_DATA upper; QD_LEASE lease; } BOARD;

#define KEY_BREAK 1
#define Board(p) ((BOARD *)(p))
#define WdfWdmDeviceGetWdfDeviceHandle(p) (p)
#define CHECK(x) do { if (!(x)) return __LINE__; } while(0)

static QD_TIME now;
static int invalid;
static QD_TIME KeQueryInterruptTime(void) { return now; }
static void KeAcquireSpinLockAtDpcLevel(int *lock) { if ((*lock)++ != 0) invalid=1; }
static void KeReleaseSpinLockFromDpcLevel(int *lock) { if (--(*lock) != 0) invalid=1; }
#include "input_path.h"

typedef struct {
    BOARD *board;
    ULONG capacity, calls, accepted, breaks;
    int revoke;
} SINK;

static void Receive(PDEVICE_OBJECT ctx,PKEYBOARD_INPUT_DATA first,
                    PKEYBOARD_INPUT_DATA end,PULONG consumed)
{
    SINK *s=(SINK *)ctx;
    if (s->board->lock || first>=end || *consumed) invalid=1;
    ++s->calls;
    while (first<end && s->accepted<s->capacity) {
        if (first->Flags & KEY_BREAK) ++s->breaks;
        ++first;
        ++s->accepted;
        ++*consumed;
    }
    if (s->revoke) QdRelease(&s->board->lease);
}

__declspec(dllexport) int RunInputTests(void)
{
    BOARD a={0}, b={0};
    SINK sink={&a,20}, other={&b,20};
    static PACKET batch[]={{0},{2},{KEY_BREAK|2},{0},{KEY_BREAK}};
    ULONG used=99;
    int owner=1;
    invalid=0;
    now=100;
    a.upper.ClassService=Receive;
    a.upper.ClassDeviceObject=&sink;
    b.upper.ClassService=Receive;
    b.upper.ClassDeviceObject=&other;

    Input(&a,batch,batch,&used);
    CHECK(used==0 && sink.calls==0);
    Input(&a,batch,batch+5,&used);
    CHECK(used==5 && sink.calls==1 && sink.accepted==5);
    CHECK(QdOpen(&a.lease,&owner,now));
    Input(&a,batch,batch+5,&used);
    CHECK(used==5 && sink.accepted==10);
    CHECK(QdPulse(&a.lease,&owner,now,1));
    Input(&a,batch,batch+5,&used);
    CHECK(used==5 && sink.accepted==12 && sink.breaks==6);
    Input(&b,batch,batch+5,&used);
    CHECK(used==5 && other.accepted==5); // separate device unaffected

    // A full class queue must not swallow a pending release. Retry its suffix.
    sink.capacity=sink.accepted;
    Input(&a,batch,batch+5,&used);
    CHECK(used==2 && sink.accepted==12);
    sink.capacity=20;
    Input(&a,batch+used,batch+5,&used);
    CHECK(used==3 && sink.breaks==8 && sink.accepted==14);

    // Close mid-batch: pass every subsequent event, including makes.
    sink.revoke=1;
    Input(&a,batch,batch+5,&used);
    CHECK(used==5 && sink.accepted==17);
    sink.revoke=0;
    CHECK(QdOpen(&a.lease,&owner,now));
    CHECK(QdPulse(&a.lease,&owner,now,1));
    now+=QD_TTL-1;
    Input(&a,batch,batch+2,&used);
    CHECK(used==2 && sink.accepted==17);
    ++now;
    Input(&a,batch,batch+5,&used);
    CHECK(used==3 && sink.accepted==20); // expired and upstream accepted only 3
    CHECK(!QdPulse(&a.lease,&owner,now,0));
    QdClose(&a.lease,&owner);
    CHECK(!invalid && !a.lock && !b.lock);
    // Every 8-packet make/break sequence, each queue capacity, blocked or open.
    // Model the count the upstream class driver can consume before its first refusal.
    {
        static PACKET sequence[8];
        unsigned mask, cap, i, block;
        for (block=0; block<2; ++block)
        for (mask=0; mask<256; ++mask)
        for (cap=0; cap<=8; ++cap) {
            ULONG expected=0, passed=0, releases=0;
            for (i=0; i<8; ++i) sequence[i].Flags=(mask & (1u<<i)) ? KEY_BREAK : 0;
            while (expected<8) {
                int release=(sequence[expected].Flags & KEY_BREAK)!=0;
                if (!block || release) {
                    if (passed==cap) break;
                    ++passed;
                    if (release) ++releases;
                }
                ++expected;
            }
            sink.capacity=cap;
            sink.accepted=sink.breaks=sink.calls=0;
            if (block) {
                CHECK(QdOpen(&a.lease,&owner,now));
                CHECK(QdPulse(&a.lease,&owner,now,1));
            }
            Input(&a,sequence,sequence+8,&used);
            CHECK(used==expected && sink.accepted==passed && sink.breaks==releases);
            CHECK(!invalid && !a.lock);
            QdClose(&a.lease,&owner);
        }
    }
    return 0;
}

// Process-fault harness: state lives in the test host, never in the disposable
// mock guard. Only synthetic make/break pairs enter the real Input function.
static BOARD boards[2];
static int owners[2];

__declspec(dllexport) int Simulate(unsigned index, unsigned operation, QD_TIME stamp)
{
    BOARD *b;
    int *owner;
    if (index>=2) return -1;
    b=&boards[index];
    owner=&owners[index];
    now=stamp;
    switch (operation) {
    case 0: return QdOpen(&b->lease,owner,now) && QdPulse(&b->lease,owner,now,1);
    case 1: return QdPulse(&b->lease,owner,now,0);
    case 2: QdClose(&b->lease,owner); return b->lease.owner==0;
    case 3: return QdWatchdog(&b->lease,now)!=0;
    case 4: return b->lease.armed;
    case 5: {
        PACKET pair[]={{0},{KEY_BREAK}};
        SINK sink={b,2};
        ULONG used=0;
        b->upper.ClassService=Receive;
        b->upper.ClassDeviceObject=&sink;
        Input(b,pair,pair+2,&used);
        b->upper.ClassDeviceObject=0;
        if (invalid || used!=2 || sink.breaks!=1 || b->lock) return -1;
        return (int)sink.accepted;
    }
    default: return -1;
    }
}
