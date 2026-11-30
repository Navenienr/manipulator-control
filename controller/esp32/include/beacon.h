/* Маяк раз в секунду. Кадр совпадает с robot_pc.link.beacon. */
#ifndef ARM_BEACON_H
#define ARM_BEACON_H

#include <stdint.h>

#define ARM_BEACON_PORT 37020
#define ARM_BEACON_VERSION 1
#define ARM_BEACON_SIZE 74

typedef struct ArmBeaconPacket {
    char magic[4]; /* ARMB */
    uint8_t version;
    uint8_t flags;
    uint16_t control_port; /* big-endian на проводе, 0 пока нет канала движения */
    char device_id[32];
    char mac[18];
    char ipv4[16];
} ArmBeaconPacket;

#endif
