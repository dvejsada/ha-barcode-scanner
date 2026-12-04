#pragma once

#include <string>

#include "esphome/components/text_sensor/text_sensor.h"
#include "esphome/components/uart/uart.h"
#include "esphome/core/component.h"

namespace esphome {
namespace uart_readline {

// Publishes each barcode received from the scanner as the text sensor state.
// Bytes are collected until the line has been idle for `idle_timeout`, then
// the message is split into scanner command replies (logged, not published)
// and barcodes (published). See frame_parser.h for the protocol details.
class UartReadlineTextSensor : public Component, public text_sensor::TextSensor, public uart::UARTDevice {
 public:
  void set_idle_timeout(uint32_t ms) { this->idle_timeout_ = ms; }
  void set_max_length(size_t len) { this->max_length_ = len; }

  void setup() override;
  void loop() override;
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::DATA; }

 protected:
  void process_frame_();

  std::string buffer_;
  uint32_t last_byte_ms_{0};
  uint32_t idle_timeout_{50};
  size_t max_length_{1024};
  size_t dropped_bytes_{0};
};

}  // namespace uart_readline
}  // namespace esphome
