// RCOM 2026/2027
//
// Application layer protocol implementation

#include "application_layer.h"
#include "link_layer.h"

#include <stdio.h>
#include <string.h>

// Packet type field values.
#define PKT_DATA  2 // data packet
#define PKT_START 1 // start of file transfer
#define PKT_END   3 // end of file transfer

// TLV types used in control packets.
#define TLV_SIZE 0 // file size, big-endian
#define TLV_NAME 1 // file name, raw bytes

// A data packet is C | L2 | L1 | data, so the header takes 3 octets and the
// fragment must leave room for it inside MAX_PAYLOAD_SIZE.
#define DATA_PACKET_HDR 3
#ifndef EFF_MAX_FRAGMENT
#define EFF_MAX_FRAGMENT (MAX_PAYLOAD_SIZE - DATA_PACKET_HDR)
#endif
#define MAX_FRAGMENT EFF_MAX_FRAGMENT

#define MAX_NAME_LEN 255

// Build a control packet (START or END): C followed by TLV triplets carrying the
// file size (T=0) and the file name (T=1). Returns the packet length, or -1 on error.
static int buildControlPacket(unsigned char *buf, int capacity, unsigned char c,
                              const char *filename, long fileSize)
{
    if (capacity < 1) return -1;

    int pos = 0;
    buf[pos++] = c;

    // File size TLV: 4 octets, big-endian.
    if (pos + 6 > capacity) return -1;
    buf[pos++] = TLV_SIZE;
    buf[pos++] = 4;
    buf[pos++] = (unsigned char)((fileSize >> 24) & 0xFF);
    buf[pos++] = (unsigned char)((fileSize >> 16) & 0xFF);
    buf[pos++] = (unsigned char)((fileSize >> 8) & 0xFF);
    buf[pos++] = (unsigned char)(fileSize & 0xFF);

    // File name TLV: a single length octet caps the name at 255 characters.
    int nameLen = (int)strlen(filename);
    if (nameLen > MAX_NAME_LEN) nameLen = MAX_NAME_LEN;
    if (pos + 2 + nameLen > capacity) return -1;
    buf[pos++] = TLV_NAME;
    buf[pos++] = (unsigned char)nameLen;
    memcpy(buf + pos, filename, (size_t)nameLen);
    pos += nameLen;

    return pos;
}

// Parse a control packet's TLV list. On success stores the packet type, the file
// size (0 if absent) and a NUL-terminated file name ("" if absent), and returns 0.
static int parseControlPacket(const unsigned char *buf, int len, unsigned char *type,
                              long *fileSize, char *name, int nameCapacity)
{
    if (len < 1) return -1;

    *type = buf[0];
    *fileSize = 0;
    name[0] = '\0';

    int pos = 1;
    while (pos < len) {
        if (pos + 2 > len) return -1;

        unsigned char tlvType = buf[pos++];
        unsigned char tlvLen = buf[pos++];
        if (pos + tlvLen > len) return -1;

        if (tlvType == TLV_SIZE) {
            long value = 0;
            for (int i = 0; i < tlvLen; i++)
                value = (value << 8) | buf[pos + i];
            *fileSize = value;
        } else if (tlvType == TLV_NAME) {
            int copy = (tlvLen < nameCapacity - 1) ? tlvLen : nameCapacity - 1;
            memcpy(name, buf + pos, (size_t)copy);
            name[copy] = '\0';
        }

        pos += tlvLen;
    }

    return 0;
}

// Build a data packet: C=2, L2 L1 (big-endian length of the data field), then data.
// Returns the packet length, or -1 if it does not fit in capacity.
static int buildDataPacket(unsigned char *buf, int capacity, const unsigned char *data, int dataLen)
{
    if (dataLen < 0 || capacity < DATA_PACKET_HDR) return -1;
    if (dataLen > capacity - DATA_PACKET_HDR) return -1;

    buf[0] = PKT_DATA;
    buf[1] = (unsigned char)((dataLen >> 8) & 0xFF); // L2
    buf[2] = (unsigned char)(dataLen & 0xFF);        // L1
    memcpy(buf + DATA_PACKET_HDR, data, (size_t)dataLen);

    return DATA_PACKET_HDR + dataLen;
}

// Transmitter: send the START control packet, then the file in data packets, then END.
static int sendFile(const char *filename)
{
    FILE *file = fopen(filename, "rb");
    if (file == NULL) {
        perror("sendFile: fopen");
        return -1;
    }

    if (fseek(file, 0, SEEK_END) != 0) {
        perror("sendFile: fseek");
        fclose(file);
        return -1;
    }

    long fileSize = ftell(file);
    if (fileSize < 0) {
        perror("sendFile: ftell");
        fclose(file);
        return -1;
    }

    if (fseek(file, 0, SEEK_SET) != 0) {
        perror("sendFile: fseek");
        fclose(file);
        return -1;
    }

    // Holds a whole data packet (up to MAX_PAYLOAD_SIZE octets) or a control packet.
    unsigned char packet[MAX_PAYLOAD_SIZE];

    int packetLen = buildControlPacket(packet, sizeof(packet), PKT_START, filename, fileSize);
    if (packetLen < 0 || llSend(packet, packetLen) != packetLen) {
        printf("sendFile: failed to send START packet\n");
        fclose(file);
        return -1;
    }
    printf("sendFile: START sent (name='%s', size=%ld)\n", filename, fileSize);

    unsigned char fragment[MAX_FRAGMENT];
    long sent = 0;

    while (sent < fileSize) {
        long remaining = fileSize - sent;
        size_t toRead = (remaining < MAX_FRAGMENT) ? (size_t)remaining : (size_t)MAX_FRAGMENT;
        size_t readBytes = fread(fragment, 1, toRead, file);

        if (readBytes != toRead) {
            printf("sendFile: read error at offset %ld\n", sent);
            fclose(file);
            return -1;
        }

        int dataLen = buildDataPacket(packet, sizeof(packet), fragment, (int)readBytes);
        if (dataLen < 0 || llSend(packet, dataLen) != dataLen) {
            printf("sendFile: failed to send DATA packet\n");
            fclose(file);
            return -1;
        }

        sent += (long)readBytes;
    }

    packetLen = buildControlPacket(packet, sizeof(packet), PKT_END, filename, fileSize);
    if (packetLen < 0 || llSend(packet, packetLen) != packetLen) {
        printf("sendFile: failed to send END packet\n");
        fclose(file);
        return -1;
    }

    fclose(file);
    printf("sendFile: END sent, file '%s' transferred (%ld bytes)\n", filename, fileSize);
    return 0;
}

// Receiver: process packets until END. Creates the file named in the START packet
// (falling back to fallbackName if no name TLV is present) and writes each fragment.
static int receiveFile(const char *fallbackName)
{
    FILE *file = NULL;
    long expectedSize = -1;
    long received = 0;
    int gotStart = FALSE;

    unsigned char packet[MAX_PAYLOAD_SIZE];

    while (TRUE) {
        int len = llReceive(packet);
        if (len < 0) {
            printf("receiveFile: llReceive failed\n");
            if (file != NULL) fclose(file);
            return -1;
        }
        if (len < 1) continue;

        unsigned char type = packet[0];

        if (type == PKT_START) {
            long size = 0;
            char name[MAX_NAME_LEN + 1];
            unsigned char parsedType = 0;

            if (parseControlPacket(packet, len, &parsedType, &size, name, sizeof(name)) < 0) {
                printf("receiveFile: malformed START packet\n");
                continue;
            }

            // The name given on the command line wins over the one carried in the
            // START packet, so the receiver controls where the file is written;
            // the packet name is the fallback when no name was passed.
            const char *outName = (fallbackName != NULL && fallbackName[0] != '\0')
                                      ? fallbackName
                                      : name;

            if (file != NULL) fclose(file);

            expectedSize = size;
            gotStart = TRUE;

            file = fopen(outName, "wb");
            if (file == NULL) {
                perror("receiveFile: fopen");
                return -1;
            }
            printf("receiveFile: START received (name='%s', size=%ld)\n", outName, size);
        } else if (type == PKT_DATA) {
            if (len < DATA_PACKET_HDR) {
                printf("receiveFile: truncated DATA packet\n");
                continue;
            }

            int k = (packet[1] << 8) | packet[2];
            if (DATA_PACKET_HDR + k > len) {
                printf("receiveFile: inconsistent DATA length\n");
                continue;
            }

            if (file == NULL) {
                printf("receiveFile: DATA before START, discarding\n");
                continue;
            }

            if (k > 0 && fwrite(packet + DATA_PACKET_HDR, 1, (size_t)k, file) != (size_t)k) {
                perror("receiveFile: fwrite");
                fclose(file);
                return -1;
            }
            received += k;
        } else if (type == PKT_END) {
            printf("receiveFile: END received\n");
            break;
        } else {
            printf("receiveFile: unknown packet type %u, ignoring\n", (unsigned int)type);
        }
    }

    if (file != NULL) fclose(file);

    if (!gotStart) {
        printf("receiveFile: no START packet received\n");
        return -1;
    }

    printf("receiveFile: transferred %ld of %ld bytes\n", received, expectedSize);
    if (received != expectedSize) {
        printf("receiveFile: WARNING: size mismatch\n");
        return -1;
    }

    return 0;
}

// Entry point: open the connection, run the transfer and close the connection.
void applicationLayer(const char *serialPort, const char *role, int baudRate,
                      int nTries, int timeout, const char *filename)
{
    LinkLayer llParameters = {
        .baudRate = baudRate,
        .nRetransmissions = nTries,
        .timeout = timeout,
    };
    snprintf(llParameters.serialPort, sizeof(llParameters.serialPort), "%s", serialPort);

    if (strcmp(role, "tx") == 0) {
        if (llOpenTx(llParameters) < 0) {
            printf("applicationLayer: llOpenTx failed\n");
            return;
        }

        int result = sendFile(filename);

        if (llCloseTx() < 0)
            printf("applicationLayer: llCloseTx failed\n");

        printf("applicationLayer: transmitter finished (%s)\n",
               (result == 0) ? "success" : "failure");
    } else if (strcmp(role, "rx") == 0) {
        if (llOpenRx(llParameters) < 0) {
            printf("applicationLayer: llOpenRx failed\n");
            return;
        }

        int result = receiveFile(filename);

        if (llCloseRx() < 0)
            printf("applicationLayer: llCloseRx failed\n");

        printf("applicationLayer: receiver finished (%s)\n",
               (result == 0) ? "success" : "failure");
    } else {
        printf("applicationLayer: invalid role '%s', must be 'tx' or 'rx'\n", role);
    }
}
