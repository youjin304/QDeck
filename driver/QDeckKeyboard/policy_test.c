#include "lease.h"
#define CHECK(x) do { if (!(x)) return __LINE__; } while(0)
__declspec(dllexport) int RunTests(void)
{
    QD_LEASE s={0};
    int a=0,b=0;
    QD_TIME t;
    CHECK(!QdLive(&s,0));
    CHECK(!QdOpen(&s,0,1));
    CHECK(!QdOpen(&s,&a,~0ULL-1));
    CHECK(QdOpen(&s,&a,10));
    CHECK(!QdLive(&s,11));
    CHECK(!QdOpen(&s,&b,12));
    CHECK(!QdPulse(&s,&b,13,1));
    CHECK(QdPulse(&s,&a,14,1));
    CHECK(!QdPulse(&s,&b,15,0));
    QdClose(&s,&b);
    CHECK(QdLive(&s,14+QD_TTL-1));
    CHECK(!QdLive(&s,14+QD_TTL));
    CHECK(!QdPulse(&s,&a,15+QD_TTL,0));
    CHECK(!QdPulse(&s,&a,16+QD_TTL,1));
    CHECK(QdOpen(&s,&a,1));
    CHECK(!QdPulse(&s,&a,2,0));
    CHECK(QdOpen(&s,&a,1));
    CHECK(!QdPulse(&s,&a,1+QD_TTL,1));
    CHECK(QdOpen(&s,&a,1));
    CHECK(QdPulse(&s,&a,2,1));
    CHECK(!QdPulse(&s,&a,3,1));
    CHECK(!QdLive(&s,4));
    CHECK(QdOpen(&s,&a,1));
    CHECK(QdPulse(&s,&a,2,1));
    QdClose(&s,&a);
    CHECK(!QdLive(&s,3));
    CHECK(QdOpen(&s,&b,10));
    CHECK(QdPulse(&s,&b,11,1));
    QdClose(&s,&a);
    CHECK(QdLive(&s,12));
    QdRelease(&s); /* D0 exit / surprise removal */
    CHECK(!QdPulse(&s,&b,13,0));
    CHECK(!QdLive(&s,14));
    CHECK(QdOpen(&s,&a,10));
    CHECK(QdPulse(&s,&a,11,1));
    CHECK(!QdLive(&s,9));
    // Renew just before the original timer fires, then stop all user activity.
    CHECK(QdOpen(&s,&a,100));
    CHECK(QdPulse(&s,&a,100,1));
    CHECK(QdPulse(&s,&a,200,0));
    CHECK(QdWatchdog(&s,100+QD_TTL)==100);
    CHECK(QdWatchdog(&s,199+QD_TTL)==1);
    CHECK(!QdWatchdog(&s,200+QD_TTL) && !s.owner && !s.armed);
    CHECK(!QdPulse(&s,&a,201+QD_TTL,0));
    // Stale cleanup and stale timer must not clear a later live session.
    CHECK(QdOpen(&s,&b,202+QD_TTL));
    CHECK(QdPulse(&s,&b,203+QD_TTL,1));
    QdClose(&s,&a);
    CHECK(QdWatchdog(&s,204+QD_TTL)==QD_TTL-1);
    CHECK(!QdWatchdog(&s,204+2*QD_TTL));
    CHECK(!QdWatchdog(&s,205+2*QD_TTL));
    CHECK(QdOpen(&s,&a,0));
    CHECK(QdPulse(&s,&a,0,1));
    for (t=2500000; t<864000000000ULL; t+=2500000) {
        CHECK(QdPulse(&s,&a,t,0));
        CHECK(QdLive(&s,t));
    }
    CHECK(QdLive(&s,t)); /* 24 hours with no interruption */
    CHECK(!QdPulse(&s,&a,t+QD_TTL,0));
    CHECK(!QdLive(&s,t+QD_TTL));
    return 0;
}
