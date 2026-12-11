#include "tracer.h"
#include <stdio.h>
#include <string.h>
#include <time.h>

static FILE *g_out = NULL;
static uint32_t g_seq = 0;

void tt_init(const char *out_path) {
    g_out = out_path ? fopen(out_path, "wb") : stdout;
    g_seq = 0;
}

void tt_close(void) {
    if (g_out && g_out != stdout) {
        fclose(g_out);
        g_out = NULL;
    }
}

uint64_t tt_cycles(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static void write_frame(uint8_t type, const void *data, uint16_t len) {
    if (!g_out) return;
    uint8_t magic[2] = {0x54, 0x54};
    uint32_t seq = ++g_seq;
    uint64_t cyc = tt_cycles();
    fwrite(magic, 1, 2, g_out);
    fwrite(&seq, sizeof(seq), 1, g_out);
    fwrite(&cyc, sizeof(cyc), 1, g_out);
    fwrite(&type, sizeof(type), 1, g_out);
    fwrite(&len, sizeof(len), 1, g_out);
    if (len > 0 && data) {
        fwrite(data, 1, len, g_out);
    }
    fflush(g_out);
}

void tt_irq_enter(const char *irq_name) {
    write_frame(TT_EVT_IRQ_ENTER, irq_name, (uint16_t)strlen(irq_name));
}

void tt_irq_exit(const char *irq_name) {
    write_frame(TT_EVT_IRQ_EXIT, irq_name, (uint16_t)strlen(irq_name));
}

void tt_log_var_i32(const char *name, const void *addr, int32_t val) {
    uint8_t buf[128];
    uint16_t nlen = (uint16_t)strlen(name);
    if (nlen > 100) nlen = 100;
    uintptr_t uaddr = (uintptr_t)addr;
    memcpy(buf, &nlen, 2);
    memcpy(buf + 2, name, nlen);
    memcpy(buf + 2 + nlen, &uaddr, sizeof(uaddr));
    memcpy(buf + 2 + nlen + sizeof(uaddr), &val, sizeof(val));
    write_frame(TT_EVT_VAR_WRITE, buf, (uint16_t)(2 + nlen + sizeof(uaddr) + sizeof(val)));
}

void tt_snap_memory(const char *region, uint32_t base_addr, const void *mem, uint32_t len) {
    uint16_t rlen = (uint16_t)strlen(region);
    if (rlen > 36) rlen = 36;
    uint8_t hdr[64];
    memcpy(hdr, &rlen, 2);
    memcpy(hdr + 2, region, rlen);
    memcpy(hdr + 2 + rlen, &base_addr, sizeof(base_addr));
    memcpy(hdr + 2 + rlen + sizeof(base_addr), &len, sizeof(len));
    uint16_t meta_len = (uint16_t)(2 + rlen + sizeof(base_addr) + sizeof(len));
    write_frame(TT_EVT_MEM_SNAP, hdr, meta_len);
    if (g_out && len > 0 && mem) {
        fwrite(mem, 1, len, g_out);
    }
    fflush(g_out);
}

void tt_log_msg(const char *msg) {
    write_frame(TT_EVT_LOG, msg, (uint16_t)strlen(msg));
}

void tt_trigger_fault(const char *fault_name, int32_t code) {
    uint8_t buf[128];
    uint16_t flen = (uint16_t)strlen(fault_name);
    if (flen > 116) flen = 116;
    memcpy(buf, &flen, 2);
    memcpy(buf + 2, fault_name, flen);
    memcpy(buf + 2 + flen, &code, sizeof(code));
    write_frame(TT_EVT_FAULT, buf, (uint16_t)(2 + flen + sizeof(code)));
}
