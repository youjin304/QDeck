// Experimental x64 KMDF upper device filter. No class-wide registration.
#include <ntddk.h>
#include <wdf.h>
#include <ntddkbd.h>
#include <kbdmou.h>
#include <initguid.h>
#include <devpkey.h>
#include "lease.h"

// Keep the raw control PDO's security policy separate from system setup classes.
DEFINE_GUID(QD_CONTROL_CLASS,0x4b0f29eb,0x31ec,0x48e7,0x98,0xd5,0xc5,0x50,0x36,0x2a,0x80,0x31);
DEFINE_GUID(QD_INTERFACE,0xa41db62e,0xb26f,0x4bf4,0x89,0x71,0xb2,0x09,0x79,0x85,0x88,0x63);
#define QD_COMMAND(n) CTL_CODE(FILE_DEVICE_UNKNOWN,n,METHOD_BUFFERED,FILE_WRITE_ACCESS)
#define QD_ARM QD_COMMAND(0x801)
#define QD_RENEW QD_COMMAND(0x802)
#define QD_RELEASE QD_COMMAND(0x803)

typedef struct {
    KSPIN_LOCK lock;
    CONNECT_DATA upper;
    QD_LEASE lease;
    WDFTIMER watchdog;
    BOOLEAN online, connected;
} BOARD;
WDF_DECLARE_CONTEXT_TYPE_WITH_NAME(BOARD, Board)

DRIVER_INITIALIZE DriverEntry;
EVT_WDF_DRIVER_DEVICE_ADD AddBoard;
EVT_WDF_DEVICE_D0_ENTRY Online;
EVT_WDF_DEVICE_D0_EXIT Offline;
EVT_WDF_DEVICE_SURPRISE_REMOVAL Removed;
EVT_WDF_IO_QUEUE_IO_INTERNAL_DEVICE_CONTROL Connect;
EVT_WDF_REQUEST_COMPLETION_ROUTINE Connected;
EVT_WDF_DEVICE_FILE_CREATE Open;
EVT_WDF_FILE_CLEANUP Cleanup;
EVT_WDF_TIMER Expire;
EVT_WDF_IO_QUEUE_IO_DEVICE_CONTROL Command;

static BOOLEAN Eligible(PDEVICE_OBJECT pdo)
{
    DEVPROP_BOOLEAN local = 0;
    ULONG policy = 0, size;
    DEVPROPTYPE type;
    WCHAR parent[256], service[32];
    UNICODE_STRING name, prefix = RTL_CONSTANT_STRING(L"ACPI\\");
    UNICODE_STRING hid = RTL_CONSTANT_STRING(L"kbdhid");
#define READ_PROP(key,buf,kind) (NT_SUCCESS(IoGetDevicePropertyData(pdo, &(key), \
    LOCALE_NEUTRAL, 0, sizeof(buf), &(buf), &size, &type)) && type==(kind))
    if (!READ_PROP(DEVPKEY_Device_InLocalMachineContainer, local, DEVPROP_TYPE_BOOLEAN) ||
        size!=sizeof(local) || local!=DEVPROP_TRUE ||
        !READ_PROP(DEVPKEY_Device_RemovalPolicy, policy, DEVPROP_TYPE_UINT32) ||
        size!=sizeof(policy) || policy!=1u /* CM_REMOVAL_POLICY_EXPECT_NO_REMOVAL */ ||
        !READ_PROP(DEVPKEY_Device_Service, service, DEVPROP_TYPE_STRING) ||
        size<2 || size%2 || service[size/2-1]) return FALSE;
    RtlInitUnicodeString(&name,service);
    if (!RtlEqualUnicodeString(&name,&hid,TRUE)) return FALSE;
    if (!READ_PROP(DEVPKEY_Device_Parent,parent,DEVPROP_TYPE_STRING) ||
        size<2 || size%2 || parent[size/2-1]) return FALSE;
    RtlInitUnicodeString(&name,parent);
    return RtlPrefixUnicodeString(&prefix,&name,TRUE);
#undef READ_PROP
}

static void SetOnline(WDFDEVICE d, BOOLEAN online)
{
    BOARD *b=Board(d);
    KIRQL irql;
    KeAcquireSpinLock(&b->lock,&irql);
    QdRelease(&b->lease);
    b->online=online;
    KeReleaseSpinLock(&b->lock,irql);
}

NTSTATUS Online(WDFDEVICE d,WDF_POWER_DEVICE_STATE old)
{
    UNREFERENCED_PARAMETER(old);
    SetOnline(d,TRUE);
    return STATUS_SUCCESS;
}

NTSTATUS Offline(WDFDEVICE d,WDF_POWER_DEVICE_STATE next)
{
    UNREFERENCED_PARAMETER(next);
    SetOnline(d,FALSE);
    return STATUS_SUCCESS;
}

void Removed(WDFDEVICE d) { SetOnline(d,FALSE); }

void Open(WDFDEVICE child,WDFREQUEST request,WDFFILEOBJECT file)
{
    BOARD *b=Board(WdfPdoGetParent(child));
    KIRQL irql;
    NTSTATUS status=STATUS_DEVICE_NOT_READY;
    KeAcquireSpinLock(&b->lock,&irql);
    if (b->online && b->connected && QdOpen(&b->lease,file,KeQueryInterruptTime()))
        status=STATUS_SUCCESS;
    KeReleaseSpinLock(&b->lock,irql);
    WdfRequestComplete(request,status);
}

void Cleanup(WDFFILEOBJECT file)
{
    BOARD *b=Board(WdfPdoGetParent(WdfFileObjectGetDevice(file)));
    KIRQL irql;
    KeAcquireSpinLock(&b->lock,&irql);
    QdClose(&b->lease,file);
    KeReleaseSpinLock(&b->lock,irql);
}

// No user-mode callbacks or driver I/O. The input path independently checks
// the deadline even if the timer callback is delayed by DPC scheduling.
void Expire(WDFTIMER timer)
{
    BOARD *b=Board((WDFDEVICE)WdfTimerGetParentObject(timer));
    QD_TIME left;
    KIRQL irql;
    KeAcquireSpinLock(&b->lock,&irql);
    left=QdWatchdog(&b->lease,KeQueryInterruptTime());
    if (left) WdfTimerStart(timer,-(LONGLONG)left);
    KeReleaseSpinLock(&b->lock,irql);
}

void Command(WDFQUEUE q,WDFREQUEST request,size_t outSize,size_t inSize,ULONG code)
{
    BOARD *b=Board(WdfPdoGetParent(WdfIoQueueGetDevice(q)));
    WDFFILEOBJECT file=WdfRequestGetFileObject(request);
    NTSTATUS status=STATUS_INVALID_DEVICE_REQUEST;
    KIRQL irql;
    KeAcquireSpinLock(&b->lock,&irql);
    if (file && b->lease.owner==file) {
        if (!outSize && !inSize && (code==QD_ARM || code==QD_RENEW) &&
            b->online && b->connected && QdPulse(&b->lease,file,KeQueryInterruptTime(),code==QD_ARM)) {
            // Renewals only move the deadline. Expire rechecks and reschedules.
            if (code==QD_ARM) WdfTimerStart(b->watchdog,-(LONGLONG)QD_TTL);
            status=STATUS_SUCCESS;
        }
        else {
            QdRelease(&b->lease);
            if (code==QD_RELEASE && !inSize && !outSize) status=STATUS_SUCCESS;
        }
    }
    KeReleaseSpinLock(&b->lock,irql);
    WdfRequestComplete(request,status);
}

#include "input_path.h"

void Connected(WDFREQUEST request,WDFIOTARGET target,PWDF_REQUEST_COMPLETION_PARAMS params,
               WDFCONTEXT context)
{
    BOARD *b=Board(WdfIoTargetGetDevice(target));
    KIRQL irql;
    KeAcquireSpinLock(&b->lock,&irql);
    b->connected=NT_SUCCESS(params->IoStatus.Status);
    if (!b->connected) {
        *(PCONNECT_DATA)context=b->upper;
        RtlZeroMemory(&b->upper,sizeof(b->upper));
        QdRelease(&b->lease);
    }
    KeReleaseSpinLock(&b->lock,irql);
    WdfRequestCompleteWithInformation(request,params->IoStatus.Status,params->IoStatus.Information);
}

void Connect(WDFQUEUE q,WDFREQUEST request,size_t outSize,size_t inSize,ULONG code)
{
    WDFDEVICE d=WdfIoQueueGetDevice(q);
    BOARD *b=Board(d);
    WDF_REQUEST_SEND_OPTIONS send;
    PCONNECT_DATA info=NULL;
    NTSTATUS status;
    KIRQL irql;
    UNREFERENCED_PARAMETER(outSize);
    UNREFERENCED_PARAMETER(inSize);
    WDF_REQUEST_SEND_OPTIONS_INIT(&send,WDF_REQUEST_SEND_OPTION_SEND_AND_FORGET);
    if (code==IOCTL_INTERNAL_KEYBOARD_CONNECT) {
        status=WdfRequestRetrieveInputBuffer(request,sizeof(*info),(PVOID*)&info,NULL);
        if (!NT_SUCCESS(status)) { WdfRequestComplete(request,status); return; }
        KeAcquireSpinLock(&b->lock,&irql);
        if (b->upper.ClassService || !info->ClassService || !info->ClassDeviceObject) {
            KeReleaseSpinLock(&b->lock,irql);
            WdfRequestComplete(request,STATUS_SHARING_VIOLATION);
            return;
        }
        b->upper=*info;
        info->ClassDeviceObject=WdfDeviceWdmGetDeviceObject(d);
        info->ClassService=(PVOID)Input;
        KeReleaseSpinLock(&b->lock,irql);
        WdfRequestFormatRequestUsingCurrentType(request);
        WdfRequestSetCompletionRoutine(request,Connected,info);
    } else if (code==IOCTL_INTERNAL_KEYBOARD_DISCONNECT) {
        KeAcquireSpinLock(&b->lock,&irql);
        b->connected=FALSE;
        QdRelease(&b->lease);
        KeReleaseSpinLock(&b->lock,irql);
    }
    if (!WdfRequestSend(request,WdfDeviceGetIoTarget(d),info ? NULL : &send)) {
        status=WdfRequestGetStatus(request);
        if (info) {
            KeAcquireSpinLock(&b->lock,&irql);
            *info=b->upper;
            RtlZeroMemory(&b->upper,sizeof(b->upper));
            KeReleaseSpinLock(&b->lock,irql);
        }
        WdfRequestComplete(request,status);
    }
}

static NTSTATUS Sideband(WDFDEVICE d)
{
    DECLARE_CONST_UNICODE_STRING(id,L"QDeck\\KeyboardLease");
    DECLARE_CONST_UNICODE_STRING(instance,L"0");
    DECLARE_CONST_UNICODE_STRING(acl,L"D:P(A;;GA;;;SY)(A;;GA;;;BA)");
    PWDFDEVICE_INIT init=WdfPdoInitAllocate(d);
    WDF_FILEOBJECT_CONFIG files;
    WDF_IO_QUEUE_CONFIG q;
    WDFDEVICE child=NULL;
    NTSTATUS status;
    if (!init) return STATUS_INSUFFICIENT_RESOURCES;
#define TRY(op) do { status=(op); if (!NT_SUCCESS(status)) goto fail; } while(0)
    TRY(WdfPdoInitAssignRawDevice(init,&QD_CONTROL_CLASS));
    TRY(WdfPdoInitAssignDeviceID(init,&id));
    TRY(WdfPdoInitAssignInstanceID(init,&instance));
    WdfDeviceInitSetDeviceType(init,FILE_DEVICE_UNKNOWN);
    WdfDeviceInitSetCharacteristics(init,FILE_AUTOGENERATED_DEVICE_NAME | FILE_DEVICE_SECURE_OPEN,TRUE);
    WdfDeviceInitSetExclusive(init,TRUE);
    TRY(WdfDeviceInitAssignSDDLString(init,&acl));
    WDF_FILEOBJECT_CONFIG_INIT(&files,Open,WDF_NO_EVENT_CALLBACK,Cleanup);
    WdfDeviceInitSetFileObjectConfig(init,&files,WDF_NO_OBJECT_ATTRIBUTES);
    TRY(WdfDeviceCreate(&init,WDF_NO_OBJECT_ATTRIBUTES,&child));
    WDF_IO_QUEUE_CONFIG_INIT_DEFAULT_QUEUE(&q,WdfIoQueueDispatchSequential);
    q.EvtIoDeviceControl=Command;
    q.PowerManaged=WdfFalse;
    TRY(WdfIoQueueCreate(child,&q,WDF_NO_OBJECT_ATTRIBUTES,WDF_NO_HANDLE));
    TRY(WdfDeviceCreateDeviceInterface(child,&QD_INTERFACE,NULL));
    TRY(WdfFdoAddStaticChild(d,child));
    return STATUS_SUCCESS;
fail:
    if (init) WdfDeviceInitFree(init);
    if (child) WdfObjectDelete(child);
    return status;
#undef TRY
}

NTSTATUS AddBoard(WDFDRIVER driver,PWDFDEVICE_INIT init)
{
    WDFDEVICE d;
    WDF_OBJECT_ATTRIBUTES attrs;
    WDF_PNPPOWER_EVENT_CALLBACKS power;
    WDF_TIMER_CONFIG timer;
    WDF_IO_QUEUE_CONFIG q;
    NTSTATUS status;
    UNREFERENCED_PARAMETER(driver);
    WdfFdoInitSetFilter(init);
    WDF_PNPPOWER_EVENT_CALLBACKS_INIT(&power);
    power.EvtDeviceD0Entry=Online;
    power.EvtDeviceD0Exit=Offline;
    power.EvtDeviceSurpriseRemoval=Removed;
    WdfDeviceInitSetPnpPowerEventCallbacks(init,&power);
    WDF_OBJECT_ATTRIBUTES_INIT_CONTEXT_TYPE(&attrs,BOARD);
    status=WdfDeviceCreate(&init,&attrs,&d);
    if (!NT_SUCCESS(status)) return status;
    KeInitializeSpinLock(&Board(d)->lock);
    if (!Eligible(WdfDeviceWdmGetPhysicalDevice(d))) return STATUS_SUCCESS;
    // No timer means no filtering or sideband interface.
    WDF_TIMER_CONFIG_INIT(&timer,Expire);
    timer.AutomaticSerialization=FALSE;
    WDF_OBJECT_ATTRIBUTES_INIT(&attrs);
    attrs.ParentObject=d;
    if (!NT_SUCCESS(WdfTimerCreate(&timer,&attrs,&Board(d)->watchdog))) return STATUS_SUCCESS;
    // On any setup failure leave the standard keyboard path alone.
    WDF_IO_QUEUE_CONFIG_INIT_DEFAULT_QUEUE(&q,WdfIoQueueDispatchParallel);
    q.EvtIoInternalDeviceControl=Connect;
    q.PowerManaged=WdfFalse;
    if (NT_SUCCESS(WdfIoQueueCreate(d,&q,WDF_NO_OBJECT_ATTRIBUTES,WDF_NO_HANDLE)))
        (void)Sideband(d);
    return STATUS_SUCCESS;
}

NTSTATUS DriverEntry(PDRIVER_OBJECT driver,PUNICODE_STRING path)
{
    WDF_DRIVER_CONFIG config;
    WDF_DRIVER_CONFIG_INIT(&config,AddBoard);
    return WdfDriverCreate(driver,path,WDF_NO_OBJECT_ATTRIBUTES,&config,WDF_NO_HANDLE);
}
