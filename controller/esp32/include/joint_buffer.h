/* Кольцо рабочих полиномов одного звена. Сервоцикл привода здесь не живёт. */
#ifndef ARM_JOINT_BUFFER_H
#define ARM_JOINT_BUFFER_H

#define ARM_JOINT_RING_CAPACITY 8

typedef struct JointPolynomial {
    long long t0_us;
    long long t1_us;
    float a[6];
    unsigned long seq;
} JointPolynomial;

typedef struct JointBuffer {
    JointPolynomial ring[ARM_JOINT_RING_CAPACITY];
    unsigned int count;
} JointBuffer;

#endif
