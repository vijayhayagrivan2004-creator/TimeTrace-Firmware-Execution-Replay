#include "tracer.h"
#include <stdint.h>
#include <string.h>

int main(int argc, char **argv) {
    int fault_mode = 1;
    const char *out_file = "trace.bin";

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--baseline") == 0) {
            fault_mode = 0;
        } else if (strcmp(argv[i], "--fault") == 0) {
            fault_mode = 1;
        } else if (strcmp(argv[i], "-o") == 0 && i + 1 < argc) {
            out_file = argv[++i];
        }
    }

    tt_init(out_file);
    tt_log_msg(fault_mode ? "BOOT_FAULT_SIM" : "BOOT_BASELINE_SIM");

    int32_t setpoint = 100;
    int32_t sensor_val = 80;
    int32_t pwm_duty = 0;
    uint8_t dma_ring[16] = {0xAA, 0x55, 0x01, 0x02, 0x00};

    tt_log_var_i32("setpoint", &setpoint, setpoint);
    tt_log_var_i32("sensor_val", &sensor_val, sensor_val);
    tt_log_var_i32("pwm_duty", &pwm_duty, pwm_duty);
    tt_snap_memory("dma_ring", 0x20000100U, dma_ring, sizeof(dma_ring));

    for (int tick = 1; tick <= 12; tick++) {
        tt_irq_enter("TIM2_UPDATE");

        int32_t err = setpoint - sensor_val;
        pwm_duty += err / 2;
        if (pwm_duty < 0) pwm_duty = 0;
        if (pwm_duty > 255) pwm_duty = 255;
        sensor_val += (pwm_duty / 25) - 2;

        if (fault_mode && tick == 8) {
            tt_snap_memory("dma_ring", 0x20000100U, dma_ring, sizeof(dma_ring));
            tt_trigger_fault("EXTI4_OVERCURRENT", 96);
            pwm_duty = 0;
            sensor_val = 145;
            tt_log_var_i32("pwm_duty", &pwm_duty, pwm_duty);
            tt_log_var_i32("sensor_val", &sensor_val, sensor_val);
            tt_snap_memory("dma_ring", 0x20000100U, dma_ring, sizeof(dma_ring));
        }

        dma_ring[tick % sizeof(dma_ring)] = (uint8_t)(sensor_val & 0xFF);
        dma_ring[(tick + 1) % sizeof(dma_ring)] = (uint8_t)(pwm_duty & 0xFF);

        tt_log_var_i32("sensor_val", &sensor_val, sensor_val);
        tt_log_var_i32("pwm_duty", &pwm_duty, pwm_duty);
        tt_snap_memory("dma_ring", 0x20000100U, dma_ring, sizeof(dma_ring));

        tt_irq_exit("TIM2_UPDATE");
    }

    tt_log_msg("HALT_SIM");
    tt_close();
    return 0;
}
