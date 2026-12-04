import esphome.codegen as cg
from esphome.components import text_sensor, uart
import esphome.config_validation as cv

from . import uart_readline_ns

DEPENDENCIES = ["uart"]

CONF_IDLE_TIMEOUT = "idle_timeout"
CONF_MAX_LENGTH = "max_length"

UartReadlineTextSensor = uart_readline_ns.class_(
    "UartReadlineTextSensor", text_sensor.TextSensor, uart.UARTDevice, cg.Component
)

CONFIG_SCHEMA = (
    text_sensor.text_sensor_schema(UartReadlineTextSensor, icon="mdi:barcode-scan")
    .extend(
        {
            # A message is complete once the line has been quiet for this long.
            cv.Optional(
                CONF_IDLE_TIMEOUT, default="50ms"
            ): cv.positive_time_period_milliseconds,
            # Longer messages are dropped (with a warning) instead of being split.
            cv.Optional(CONF_MAX_LENGTH, default=1024): cv.int_range(min=16, max=8192),
        }
    )
    .extend(uart.UART_DEVICE_SCHEMA)
    .extend(cv.COMPONENT_SCHEMA)
)


async def to_code(config):
    var = await text_sensor.new_text_sensor(config)
    await cg.register_component(var, config)
    await uart.register_uart_device(var, config)
    cg.add(var.set_idle_timeout(config[CONF_IDLE_TIMEOUT]))
    cg.add(var.set_max_length(config[CONF_MAX_LENGTH]))
