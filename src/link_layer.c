// RCOM 2026/2027
//
// Link layer protocol implementation

#define _POSIX_SOURCE 1 // POSIX compliant source

#include "link_layer.h"
#include "serial_port.h"

#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

// Flags and counter used by the retransmission mechanism (alarm)
int alarmEnabled = FALSE;
int alarmCount = 0;

// Link layer state kept between calls. The serial port is opened in llOpenTx()/
// llOpenRx() and stays open until llCloseTx()/llCloseRx(), so the parameters and
// the sequence numbers must persist across llSend()/llReceive().
static LinkLayer currentLinkLayer;
static unsigned char txSeqNum = 0; // Ns: sequence number of the next I frame to send
static unsigned char rxSeqNum = 0; // Ns expected by the receiver for the next I frame

// Transmission statistics, printed by llCloseTx()/llCloseRx().
static unsigned long statIFramesSent = 0;     // I frame transmissions, retransmissions included
static unsigned long statIFramesReceived = 0; // I frames accepted with a valid BCC2 and an expected Ns
static unsigned long statRetransmissions = 0; // I frame retransmissions after the first attempt
static unsigned long statBytesSent = 0;       // payload octets written, retransmissions included
static unsigned long statBytesReceived = 0;   // payload octets delivered to the Rx application

////////////////////////////////////////////////
// ALARM HANDLER
////////////////////////////////////////////////
static void alarmHandler(int signal)
{
    (void)signal;
    alarmEnabled = FALSE;
    alarmCount++;

    printf("alarmHandler: alarm #%d\n", alarmCount);
}

// Install the alarm handler so alarmHandler() runs when the timer expires
static void configureAlarm(void)
{
    struct sigaction act = {0};
    act.sa_handler = &alarmHandler;

    if (sigaction(SIGALRM, &act, NULL) == -1) {
        perror("sigaction");
        exit(1);
    }
}

////////////////////////////////////////////////
// SHARED FRAME MECHANICS
////////////////////////////////////////////////
#define FLAG           0x7E // frame delimiter
#define ESCAPE         0x7D // byte-stuffing escape octet
#define ESCAPED_FLAG   0x5E // FLAG   ^ 0x20
#define ESCAPED_ESCAPE 0x5D // ESCAPE ^ 0x20

#define ADDR_TX 0x03 // address used by frames sent by the Transmitter
#define ADDR_RX 0x01 // address used by frames sent by the Receiver

#define CTRL_SET  0x03
#define CTRL_UA   0x07
#define CTRL_DISC 0x0B
#define CTRL_I0   0x00 // I frame with Ns = 0
#define CTRL_I1   0x80 // I frame with Ns = 1
#define CTRL_RR0  0xAA // RR  with N(r) = 0
#define CTRL_RR1  0xAB // RR  with N(r) = 1
#define CTRL_REJ0 0x54 // REJ with N(r) = 0
#define CTRL_REJ1 0x55 // REJ with N(r) = 1

// Total attempts for a protected exchange, retransmissions included: the value
// coming from the application counts the first transmission as well, so it is
// used as-is. A value below 1 still means one attempt.
static int attemptLimit(int nRetransmissions)
{
    return (nRetransmissions > 0) ? nRetransmissions : 1;
}

// XOR of every octet of a block, used for BCC1 and BCC2
static unsigned char computeBCC(const unsigned char *octets, int length)
{
    unsigned char bcc = 0;
    for (int i = 0; i < length; i++)
        bcc ^= octets[i];
    return bcc;
}

// Append one octet, applying byte stuffing: FLAG -> ESCAPE ESCAPED_FLAG,
// ESCAPE -> ESCAPE ESCAPED_ESCAPE
static int appendStuffed(unsigned char *out, int pos, unsigned char byte)
{
    if (byte == FLAG) {
        out[pos++] = ESCAPE;
        out[pos++] = ESCAPED_FLAG;
    } else if (byte == ESCAPE) {
        out[pos++] = ESCAPE;
        out[pos++] = ESCAPED_ESCAPE;
    } else {
        out[pos++] = byte;
    }
    return pos;
}

// Build a supervision frame: F A C BCC1 F. Returns the number of octets (5).
static int buildSupervisionFrame(unsigned char *frame, unsigned char addr, unsigned char ctrl)
{
    frame[0] = FLAG;
    frame[1] = addr;
    frame[2] = ctrl;
    frame[3] = addr ^ ctrl;
    frame[4] = FLAG;
    return 5;
}

// Build an Information frame: F A C BCC1 <stuffed data+BCC2> F.
// BCC2 is computed over the original data, then stuffed together with the data.
// Returns the frame length, or -1 if it does not fit in frameCapacity.
static int buildInformationFrame(unsigned char *frame, int frameCapacity, unsigned char addr,
                                 unsigned char ctrl, const unsigned char *data, int dataLength)
{
    int pos = 0;
    frame[pos++] = FLAG;
    frame[pos++] = addr;
    frame[pos++] = ctrl;
    frame[pos++] = addr ^ ctrl;

    for (int i = 0; i < dataLength; i++) {
        if (pos + 3 > frameCapacity) return -1; // 2 for the octet plus 1 for the closing flag
        pos = appendStuffed(frame, pos, data[i]);
    }

    if (pos + 3 > frameCapacity) return -1; // 2 for BCC2 plus 1 for the closing flag
    pos = appendStuffed(frame, pos, computeBCC(data, dataLength));

    frame[pos++] = FLAG;
    return pos;
}

// Read one supervision frame (F A C BCC1 F) from the serial port, skipping leading
// flags and ignoring frames with a wrong BCC1.
// The caller must arm the alarm first (alarmEnabled = TRUE): this function returns
// -1 as soon as the alarm expires, and also on a read error.
// On success it returns 0 and stores the A and C octets in *addr and *ctrl.
static int readSupervisionFrame(unsigned char *addr, unsigned char *ctrl)
{
    enum { START, FLAG_RCV, A_RCV, C_RCV, BCC_RCV } state = START;
    unsigned char a = 0, c = 0;

    while (alarmEnabled) {
        unsigned char byte;
        int n = readByteSerialPort(&byte);
        if (n < 0) return -1;
        if (n == 0) continue;

        switch (state) {
            case START:
                if (byte == FLAG) state = FLAG_RCV;
                break;
            case FLAG_RCV: // a further leading flag is tolerated
                if (byte != FLAG) { a = byte; state = A_RCV; }
                break;
            case A_RCV:
                if (byte == FLAG) state = FLAG_RCV;
                else { c = byte; state = C_RCV; }
                break;
            case C_RCV:    // byte is BCC1
                if (byte == FLAG) state = FLAG_RCV;
                else if (byte == (a ^ c)) state = BCC_RCV;
                else state = START;
                break;
            case BCC_RCV:  // byte must be the closing flag
                if (byte == FLAG) {
                    *addr = a;
                    *ctrl = c;
                    return 0;
                }
                state = START;
                break;
        }
    }
    return -1;
}

////////////////////////////////////////////////
// LLOPEN
////////////////////////////////////////////////
int llOpenTx(LinkLayer llParameters)
{
    if (openSerialPort(llParameters.serialPort, llParameters.baudRate) < 0) {
        perror("openSerialPort");
        return -1;
    }

    printf("llOpenTx: serial port %s opened\n", llParameters.serialPort);

    configureAlarm();

    unsigned char setFrame[5];
    buildSupervisionFrame(setFrame, ADDR_TX, CTRL_SET);

    int maxAttempts = attemptLimit(llParameters.nRetransmissions);
    int accepted = FALSE;

    for (int attempt = 1; attempt <= maxAttempts && !accepted; attempt++) {
        if (writeBytesSerialPort(setFrame, 5) != 5) {
            printf("llOpenTx: error writing SET\n");
            closeSerialPort();
            return -1;
        }

        printf("llOpenTx: SET sent (attempt %d/%d)\n", attempt, maxAttempts);

        // Enable the alarm: if no UA arrives within llParameters.timeout seconds,
        // alarmHandler() runs and alarmEnabled becomes FALSE.
        alarmEnabled = TRUE;
        alarm(llParameters.timeout);

        while (alarmEnabled && !accepted) {
            unsigned char a = 0, c = 0;

            if (readSupervisionFrame(&a, &c) < 0)
                break; // timeout or read error, retransmit SET

            if (c == CTRL_UA)
                accepted = TRUE;
            else
                printf("llOpenTx: unexpected reply (A=0x%02X C=0x%02X), ignoring\n",
                       (unsigned int)a, (unsigned int)c);
        }

        alarm(0);

        if (!accepted)
            printf("llOpenTx: no UA received (attempt %d/%d)\n", attempt, maxAttempts);
    }

    if (!accepted) {
        printf("llOpenTx: failed after %d attempts\n", maxAttempts);
        closeSerialPort();
        return -1;
    }

    // Keep the serial port open for llSend()/llReceive(); it is closed in llCloseTx().
    currentLinkLayer = llParameters;
    txSeqNum = 0;
    rxSeqNum = 0;

    printf("llOpenTx: connection established\n");

    return 0;
}

int llOpenRx(LinkLayer llParameters)
{
    if (openSerialPort(llParameters.serialPort, llParameters.baudRate) < 0) {
        perror("openSerialPort");
        return -1;
    }

    printf("llOpenRx: serial port %s opened\n", llParameters.serialPort);

    configureAlarm();

    // The receiver has no peer to retry against, so it waits for SET for as long
    // as it takes. Each alarm period only wakes the loop up to re-arm the timer.
    int accepted = FALSE;

    while (!accepted) {
        alarmEnabled = TRUE;
        alarm(llParameters.timeout);

        while (alarmEnabled && !accepted) {
            unsigned char a = 0, c = 0;

            if (readSupervisionFrame(&a, &c) < 0)
                break; // timeout or read error, keep listening

            if (c == CTRL_SET)
                accepted = TRUE;
            else
                printf("llOpenRx: unexpected frame (A=0x%02X C=0x%02X), ignoring\n",
                       (unsigned int)a, (unsigned int)c);
        }

        alarm(0);
    }

    unsigned char uaFrame[5];
    buildSupervisionFrame(uaFrame, ADDR_RX, CTRL_UA);

    if (writeBytesSerialPort(uaFrame, 5) != 5) {
        printf("llOpenRx: error writing UA\n");
        closeSerialPort();
        return -1;
    }

    printf("llOpenRx: UA sent\n");

    // Keep the serial port open for llReceive(); it is closed in llCloseRx().
    currentLinkLayer = llParameters;
    txSeqNum = 0;
    rxSeqNum = 0;

    printf("llOpenRx: connection established\n");

    return 0;
}

////////////////////////////////////////////////
// LLSEND
////////////////////////////////////////////////
int llSend(const unsigned char *buf, int bufSize)
{
    if (buf == NULL || bufSize < 0 || bufSize > MAX_PAYLOAD_SIZE) {
        printf("llSend: invalid arguments\n");
        return -1;
    }

    // Build the Information frame for the current sequence number.
    unsigned char ctrl = (txSeqNum == 0) ? CTRL_I0 : CTRL_I1;

    // The acknowledgement we expect carries N(r) = Ns ^ 1; a rejection carries N(r) = Ns.
    unsigned char expectedRR = (txSeqNum == 0) ? CTRL_RR1 : CTRL_RR0;
    unsigned char expectedREJ = (txSeqNum == 0) ? CTRL_REJ0 : CTRL_REJ1;

    // Worst case: every data octet and BCC2 is stuffed to 2 octets.
    unsigned char frame[2 * MAX_PAYLOAD_SIZE + 8];
    int frameLen = buildInformationFrame(frame, sizeof(frame), ADDR_TX, ctrl, buf, bufSize);

    if (frameLen < 0) {
        printf("llSend: frame does not fit in the buffer\n");
        return -1;
    }

    int maxAttempts = attemptLimit(currentLinkLayer.nRetransmissions);
    int accepted = FALSE;

    for (int attempt = 1; attempt <= maxAttempts && !accepted; attempt++) {
        if (writeBytesSerialPort(frame, frameLen) != frameLen) {
            printf("llSend: error writing the I frame\n");
            return -1;
        }

        statIFramesSent++;
        statBytesSent += bufSize;
        if (attempt > 1) statRetransmissions++;

        printf("llSend: I(Ns=%d) sent (attempt %d/%d, %d octets)\n",
               (int)txSeqNum, attempt, maxAttempts, frameLen);

        // Wait for RR/REJ. readSupervisionFrame() returns -1 when the alarm expires.
        alarmEnabled = TRUE;
        alarm(currentLinkLayer.timeout);

        while (alarmEnabled && !accepted) {
            unsigned char a = 0, c = 0;

            if (readSupervisionFrame(&a, &c) < 0)
                break; // timeout or read error, retransmit

            if (c == expectedRR) {
                accepted = TRUE;
            } else if (c == expectedREJ) {
                printf("llSend: REJ received, retransmitting I(Ns=%d)\n", (int)txSeqNum);
                break;
            } else {
                printf("llSend: unexpected reply (A=0x%02X C=0x%02X), ignoring\n",
                       (unsigned int)a, (unsigned int)c);
                // Keep reading until a valid reply or the timeout.
            }
        }

        alarm(0);

        if (!accepted)
            printf("llSend: no valid acknowledgement (attempt %d/%d)\n", attempt, maxAttempts);
    }

    if (!accepted) {
        printf("llSend: failed after %d attempts\n", maxAttempts);
        return -1;
    }

    // The next I frame must have the opposite sequence number.
    txSeqNum ^= 1;
    printf("llSend: I(Ns=%d) acknowledged\n", (int)(txSeqNum ^ 1));

    return bufSize;
}

////////////////////////////////////////////////
// LLRECEIVE
////////////////////////////////////////////////
// Read one Information frame (F A C BCC1 <stuffed data+BCC2> F), destuffing the
// data field. Frames with a wrong BCC1 are ignored.
// Unlike readSupervisionFrame(), this function has no alarm and blocks until a
// complete frame arrives; it returns -1 only on a read error. BCC2 is not
// checked here (the data field is opaque at this point), and the caller must
// allow one extra octet in dataCapacity for it.
// Returns 0 on a complete frame, -1 on a read error.
static int readInformationFrame(unsigned char *addr, unsigned char *ctrl,
                                unsigned char *data, int *dataLen, int dataCapacity)
{
    enum { START, FLAG_RCV, A_RCV, C_RCV, DATA } state = START;
    unsigned char a = 0, c = 0;
    int len = 0;
    int escaped = FALSE;

    while (TRUE) {
        unsigned char byte;
        int n = readByteSerialPort(&byte);
        if (n < 0) return -1;
        if (n == 0) continue;

        switch (state) {
            case START:
                if (byte == FLAG) state = FLAG_RCV;
                break;

            case FLAG_RCV: // a further leading flag is tolerated
                if (byte == FLAG) break;
                a = byte;
                state = A_RCV;
                break;

            case A_RCV:
                if (byte == FLAG) { state = FLAG_RCV; break; }
                c = byte;
                state = C_RCV;
                break;

            case C_RCV:    // byte is BCC1
                if (byte == FLAG) { state = FLAG_RCV; break; }
                if (byte != (a ^ c)) { state = START; break; } // wrong BCC1, ignore frame
                len = 0;
                escaped = FALSE;
                state = DATA;
                break;

            case DATA:
                if (escaped) {
                    if (byte == ESCAPED_FLAG) byte = FLAG;
                    else if (byte == ESCAPED_ESCAPE) byte = ESCAPE;
                    escaped = FALSE;
                } else if (byte == FLAG) { // closing flag, frame complete
                    *addr = a;
                    *ctrl = c;
                    *dataLen = len;
                    return 0;
                } else if (byte == ESCAPE) {
                    escaped = TRUE;
                    break;
                }
                if (len < dataCapacity) data[len++] = byte;
                break;
        }
    }
}

int llReceive(unsigned char *packet)
{
    if (packet == NULL) {
        printf("llReceive: invalid argument\n");
        return -1;
    }

    // Destuffed data field: payload (up to MAX_PAYLOAD_SIZE) plus the BCC2 octet.
    unsigned char data[MAX_PAYLOAD_SIZE + 1];

    while (TRUE) {
        unsigned char addr = 0, ctrl = 0;
        int dataLen = 0;

        if (readInformationFrame(&addr, &ctrl, data, &dataLen, sizeof(data)) < 0)
            return -1;

        // A valid I frame must carry at least the BCC2 octet.
        if (dataLen < 1) {
            printf("llReceive: frame without BCC2, discarded\n");
            continue;
        }

        int payloadLen = dataLen - 1;
        unsigned char bcc2 = data[payloadLen];
        unsigned char ns = (ctrl & CTRL_I1) ? 1 : 0;

        // Unexpected Ns: with modulo-2 numbering and one frame in flight this can
        // only be a duplicate, so acknowledge the frame the receiver expects.
        if (ns != rxSeqNum) {
            printf("llReceive: duplicate I(Ns=%d), sending RR(N(r)=%d)\n",
                   (int)ns, (int)rxSeqNum);
            unsigned char frame[5];
            buildSupervisionFrame(frame, ADDR_RX,
                                  (rxSeqNum == 0) ? CTRL_RR0 : CTRL_RR1);
            if (writeBytesSerialPort(frame, 5) != 5)
                printf("llReceive: error sending RR\n");
            continue;
        }

        // BCC1 already checked by readInformationFrame; now check BCC2.
        if (computeBCC(data, payloadLen) != bcc2) {
            printf("llReceive: wrong BCC2, sending REJ(N(r)=%d)\n", (int)rxSeqNum);
            unsigned char frame[5];
            buildSupervisionFrame(frame, ADDR_RX,
                                  (rxSeqNum == 0) ? CTRL_REJ0 : CTRL_REJ1);
            if (writeBytesSerialPort(frame, 5) != 5)
                printf("llReceive: error sending REJ\n");
            continue;
        }

        // Expected frame with a valid BCC2: accept it and acknowledge with N(r)=Ns^1.
        for (int i = 0; i < payloadLen; i++)
            packet[i] = data[i];

        unsigned char frame[5];
        buildSupervisionFrame(frame, ADDR_RX, (rxSeqNum == 0) ? CTRL_RR1 : CTRL_RR0);
        if (writeBytesSerialPort(frame, 5) != 5) {
            printf("llReceive: error sending RR\n");
            return -1;
        }

        printf("llReceive: I(Ns=%d) accepted (%d bytes), RR(N(r)=%d) sent\n",
               (int)ns, payloadLen, (int)(rxSeqNum ^ 1));

        statIFramesReceived++;
        statBytesReceived += payloadLen;

        rxSeqNum ^= 1;
        return payloadLen;
    }
}

////////////////////////////////////////////////
// LLCLOSE
////////////////////////////////////////////////
// Print the accumulated link layer transmission statistics.
static void printStatistics(const char *role)
{
    printf("--- Link layer statistics (%s) ---\n", role);
    printf("%-25s%lu\n", "I frames sent:", statIFramesSent);
    printf("%-25s%lu\n", "I frames received:", statIFramesReceived);
    printf("%-25s%lu\n", "I retransmissions:", statRetransmissions);
    printf("%-25s%lu\n", "Payload octets sent:", statBytesSent);
    printf("%-25s%lu\n", "Payload octets received:", statBytesReceived);
    printf("----------------------------------\n");
}

// Tx termination: send DISC, wait for the Rx DISC, answer with UA.
int llCloseTx()
{
    unsigned char disc[5];
    buildSupervisionFrame(disc, ADDR_TX, CTRL_DISC);

    int maxAttempts = attemptLimit(currentLinkLayer.nRetransmissions);
    int gotDisc = FALSE;

    for (int attempt = 1; attempt <= maxAttempts && !gotDisc; attempt++) {
        if (writeBytesSerialPort(disc, 5) != 5) {
            printf("llCloseTx: error writing DISC\n");
            break;
        }

        printf("llCloseTx: DISC sent (attempt %d/%d)\n", attempt, maxAttempts);

        alarmEnabled = TRUE;
        alarm(currentLinkLayer.timeout);

        while (alarmEnabled && !gotDisc) {
            unsigned char a = 0, c = 0;
            if (readSupervisionFrame(&a, &c) < 0)
                break; // timeout or read error, retransmit DISC

            if (c == CTRL_DISC)
                gotDisc = TRUE;
            else
                printf("llCloseTx: unexpected reply (A=0x%02X C=0x%02X), ignoring\n",
                       (unsigned int)a, (unsigned int)c);
        }

        alarm(0);
    }

    if (gotDisc) {
        unsigned char ua[5];
        buildSupervisionFrame(ua, ADDR_TX, CTRL_UA);
        if (writeBytesSerialPort(ua, 5) != 5)
            printf("llCloseTx: error writing UA\n");
        else
            printf("llCloseTx: UA sent\n");
    } else {
        printf("llCloseTx: no DISC reply after %d attempts\n", maxAttempts);
    }

    printStatistics("Tx");

    if (closeSerialPort() < 0) {
        perror("closeSerialPort");
        return -1;
    }

    txSeqNum = 0;
    rxSeqNum = 0;

    printf("llCloseTx: serial port %s closed\n", currentLinkLayer.serialPort);

    return gotDisc ? 0 : -1;
}

// Rx termination: wait for the Tx DISC, answer with DISC, wait for UA.
int llCloseRx()
{
    int maxAttempts = attemptLimit(currentLinkLayer.nRetransmissions);
    int gotDisc = FALSE;

    for (int attempt = 1; attempt <= maxAttempts && !gotDisc; attempt++) {
        alarmEnabled = TRUE;
        alarm(currentLinkLayer.timeout);

        while (alarmEnabled && !gotDisc) {
            unsigned char a = 0, c = 0;
            if (readSupervisionFrame(&a, &c) < 0)
                break; // timeout or read error, keep waiting for DISC

            if (c == CTRL_DISC)
                gotDisc = TRUE;
            else
                printf("llCloseRx: unexpected frame (A=0x%02X C=0x%02X), ignoring\n",
                       (unsigned int)a, (unsigned int)c);
        }

        alarm(0);
    }

    unsigned char disc[5];
    buildSupervisionFrame(disc, ADDR_RX, CTRL_DISC);

    int gotUa = FALSE;

    if (gotDisc) {
        for (int attempt = 1; attempt <= maxAttempts && !gotUa; attempt++) {
            if (writeBytesSerialPort(disc, 5) != 5) {
                printf("llCloseRx: error writing DISC\n");
                break;
            }

            printf("llCloseRx: DISC sent (attempt %d/%d)\n", attempt, maxAttempts);

            alarmEnabled = TRUE;
            alarm(currentLinkLayer.timeout);

            while (alarmEnabled && !gotUa) {
                unsigned char a = 0, c = 0;
                if (readSupervisionFrame(&a, &c) < 0)
                    break; // timeout or read error, retransmit DISC

                if (c == CTRL_UA)
                    gotUa = TRUE;
                else
                    printf("llCloseRx: unexpected reply (A=0x%02X C=0x%02X), ignoring\n",
                           (unsigned int)a, (unsigned int)c);
            }

            alarm(0);
        }

        if (gotUa)
            printf("llCloseRx: UA received\n");
        else
            printf("llCloseRx: no UA reply after %d attempts\n", maxAttempts);
    } else {
        printf("llCloseRx: no DISC received after %d attempts\n", maxAttempts);
    }

    printStatistics("Rx");

    if (closeSerialPort() < 0) {
        perror("closeSerialPort");
        return -1;
    }

    txSeqNum = 0;
    rxSeqNum = 0;

    printf("llCloseRx: serial port %s closed\n", currentLinkLayer.serialPort);

    return (gotDisc && gotUa) ? 0 : -1;
}
