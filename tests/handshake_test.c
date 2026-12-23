#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include "link_layer.h"

int main(int argc, char *argv[])
{
    if (argc < 5) { printf("uso: %s porta baud tx|rx timeout\n", argv[0]); return 1; }
    LinkLayer p = {0};
    snprintf(p.serialPort, sizeof(p.serialPort), "%s", argv[1]);
    p.baudRate = atoi(argv[2]);
    p.nRetransmissions = 3;
    p.timeout = atoi(argv[4]);
    int rc;
    if (strcmp(argv[3], "tx") == 0) {
        rc = llOpenTx(p);
        printf("HANDSHAKE TX rc=%d\n", rc);
        if (rc == 0) { int c = llCloseTx(); printf("CLOSE TX rc=%d\n", c); }
    } else {
        rc = llOpenRx(p);
        printf("HANDSHAKE RX rc=%d\n", rc);
        if (rc == 0) { int c = llCloseRx(); printf("CLOSE RX rc=%d\n", c); }
    }
    return rc;
}
