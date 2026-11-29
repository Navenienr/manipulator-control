/* Один слот общего отхода. Старт и конец совпадают у всех звеньев этой руки. */
#ifndef ARM_RETREAT_H
#define ARM_RETREAT_H

typedef struct JointRetreat {
    unsigned long generation;
    long long t_h_us;
    long long t_end_us;
    float a[6];
    int armed;
} JointRetreat;

#endif
