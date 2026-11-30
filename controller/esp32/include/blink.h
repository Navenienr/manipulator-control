/* Кадр «помигать» по Wi-Fi. Совпадает с robot_pc.link.blink. Не команда движения. */
#ifndef ARM_BLINK_H
#define ARM_BLINK_H

#include <stdint.h>

#define ARM_BLINK_PORT 37021
#define ARM_BLINK_VERSION 1
#define ARM_BLINK_COMMAND 1

typedef struct ArmBlinkPacket {
    char magic[4]; /* ARMC */
    uint8_t version;
    uint8_t command;
} ArmBlinkPacket;

#endif
