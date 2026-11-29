/* Маяк раз в секунду по Ethernet. control_port равен 0, пока канала движения нет. */
#ifndef ARM_BEACON_H
#define ARM_BEACON_H

#define ARM_BEACON_PORT 37020

typedef struct ArmBeacon {
    char device_id[32];
    char mac[18];
    char ipv4[16];
    unsigned short control_port;
} ArmBeacon;

#endif
