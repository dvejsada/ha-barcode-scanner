#include "uart_readline.h"

#include <algorithm>

#include "esphome/core/hal.h"
#include "esphome/core/log.h"
#include "frame_parser.h"

namespace esphome {
namespace uart_readline {

static const char *const TAG = "uart_readline";

void UartReadlineTextSensor::setup() { this->buffer_.reserve(64); }

void UartReadlineTextSensor::loop() {
  uint8_t chunk[64];
  int avail;
  while ((avail = this->available()) > 0) {
    size_t len = std::min(static_cast<size_t>(avail), sizeof(chunk));
    if (!this->read_array(chunk, len))
      break;
    this->last_byte_ms_ = millis();
    for (size_t i = 0; i < len; i++) {
      ESP_LOGVV(TAG, "RX 0x%02X", chunk[i]);
      if (this->buffer_.size() < this->max_length_) {
        this->buffer_.push_back(static_cast<char>(chunk[i]));
      } else {
        this->dropped_bytes_++;
      }
    }
  }

  if ((!this->buffer_.empty() || this->dropped_bytes_ > 0) && millis() - this->last_byte_ms_ >= this->idle_timeout_)
    this->process_frame_();
}

void UartReadlineTextSensor::process_frame_() {
  if (this->dropped_bytes_ > 0) {
    // Publishing a truncated barcode would be wrong data, so drop it.
    ESP_LOGW(TAG, "Dropped a %u-byte message: longer than max_length (%u)",
             static_cast<unsigned>(this->buffer_.size() + this->dropped_bytes_),
             static_cast<unsigned>(this->max_length_));
    this->buffer_.clear();
    this->dropped_bytes_ = 0;
    return;
  }

  ParsedFrame frame = parse_frame(this->buffer_);
  this->buffer_.clear();

  for (const auto &reply : frame.replies) {
    if (reply.ok) {
      ESP_LOGD(TAG, "Scanner reply 0x%02X for %02X %02X: OK", reply.type, reply.pid, reply.fid);
    } else {
      ESP_LOGW(TAG, "Scanner rejected command %02X %02X (reply 0x%02X)", reply.pid, reply.fid, reply.type);
    }
  }
  for (const auto &barcode : frame.barcodes) {
    ESP_LOGD(TAG, "Barcode: %s", barcode.c_str());
    this->publish_state(barcode);
  }
}

void UartReadlineTextSensor::dump_config() {
  LOG_TEXT_SENSOR("", "UART Readline", this);
  ESP_LOGCONFIG(TAG, "  Idle timeout: %u ms", static_cast<unsigned>(this->idle_timeout_));
  ESP_LOGCONFIG(TAG, "  Max length: %u", static_cast<unsigned>(this->max_length_));
}

}  // namespace uart_readline
}  // namespace esphome
