#ifndef TIMETRACE_H
#define TIMETRACE_H

#include <stdint.h>
#include <stddef.h>

typedef enum {
    TT_EVT_IRQ_ENTER = 1,
    TT_EVT_IRQ_EXIT  = 2,
    TT_EVT_VAR_WRITE = 3,
    TT_EVT_MEM_SNAP  = 4,
    TT_EVT_LOG       = 5,
    TT_EVT_FAULT     = 6
} tt_event_type_t;

void tt_init(const char *out_path);
void tt_close(void);
uint64_t tt_cycles(void);

void tt_irq_enter(const char *irq_name);
void tt_irq_exit(const char *irq_name);
void tt_log_var_i32(const char *name, const void *addr, int32_t val);
void tt_snap_memory(const char *region, uint32_t base_addr, const void *buf, uint32_t len);
void tt_log_msg(const char *msg);
void tt_trigger_fault(const char *fault_name, int32_t code);

#endif
