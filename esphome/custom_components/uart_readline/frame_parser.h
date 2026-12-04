#pragma once

// Splits one burst of bytes received from the scanner into command replies
// and barcodes. Kept free of ESPHome dependencies so it can be unit tested
// on a host machine (see tests/test_frame_parser.cpp).
//
// Scanner protocol (M5Stack "Atomic QRCode2 Base Recognition Reading Protocol"):
//   - Configuration write reply: 22 <PID> <FID> <PAR> <RID>   (always 5 bytes)
//   - Control reply:             33 <PID> <FID> <PAR> <RID>   (always 5 bytes)
//   - Configuration read reply:  24 <PID> <FID> <PARAM...>
//   - Status reply:              44 <PID> <FID> <PARAM...>
//   RID is 0x00 on success and 0x01 on an illegal command.
//   - Barcodes are sent as raw data, by default with no prefix or suffix, so a
//     barcode is delimited by the pause after it. If a CR/LF/NUL suffix is
//     configured it is stripped, and it also separates several barcodes.

#include <cstdint>
#include <string>
#include <vector>

namespace esphome {
namespace uart_readline {

struct ScannerReply {
  uint8_t type;  // 0x22, 0x24, 0x33 or 0x44
  uint8_t pid;
  uint8_t fid;
  bool ok;
};

struct ParsedFrame {
  std::vector<ScannerReply> replies;
  std::vector<std::string> barcodes;
};

inline bool is_line_end(uint8_t b) { return b == '\r' || b == '\n' || b == 0x00; }

// Keeps printable ASCII, UTF-8 (bytes >= 0x80), tab and GS (0x1D, the GS1
// field separator). Drops all other control characters.
inline bool keep_byte(uint8_t b) { return b >= 0x20 ? b != 0x7F : (b == '\t' || b == 0x1D); }

inline bool has_control_byte(const std::string &s, size_t from) {
  for (size_t i = from; i < s.size(); i++) {
    auto b = static_cast<uint8_t>(s[i]);
    if (b < 0x20 && b != '\r' && b != '\n' && b != '\t')
      return true;
  }
  return false;
}

inline ParsedFrame parse_frame(const std::string &frame) {
  ParsedFrame out;
  const size_t n = frame.size();
  size_t pos = 0;

  // Leading command replies. Barcode text never ends in 0x00 / 0x01, so a
  // 5-byte block starting 0x22/0x33 and ending in a result code is a reply.
  while (pos < n) {
    auto type = static_cast<uint8_t>(frame[pos]);
    if ((type == 0x22 || type == 0x33) && n - pos >= 5) {
      auto rid = static_cast<uint8_t>(frame[pos + 4]);
      if (rid == 0x00 || rid == 0x01) {
        out.replies.push_back({type, static_cast<uint8_t>(frame[pos + 1]), static_cast<uint8_t>(frame[pos + 2]),
                               rid == 0x00});
        pos += 5;
        continue;
      }
    }
    // Read / status replies have a variable length; they always carry binary
    // bytes, which plain barcode text does not.
    if ((type == 0x24 || type == 0x44) && n - pos >= 2 && has_control_byte(frame, pos)) {
      uint8_t pid = static_cast<uint8_t>(frame[pos + 1]);
      uint8_t fid = n - pos >= 3 ? static_cast<uint8_t>(frame[pos + 2]) : 0;
      out.replies.push_back({type, pid, fid, true});
      pos = n;
    }
    break;
  }

  std::string current;
  for (; pos <= n; pos++) {
    if (pos == n || is_line_end(static_cast<uint8_t>(frame[pos]))) {
      if (!current.empty())
        out.barcodes.push_back(current);
      current.clear();
      continue;
    }
    auto b = static_cast<uint8_t>(frame[pos]);
    if (keep_byte(b))
      current.push_back(static_cast<char>(b));
  }
  return out;
}

}  // namespace uart_readline
}  // namespace esphome
