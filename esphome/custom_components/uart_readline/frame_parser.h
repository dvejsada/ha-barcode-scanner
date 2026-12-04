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
//     barcode is delimited by the pause after it. A CR and/or LF suffix is
//     stripped and also separates several barcodes. A NUL (0x00) suffix is not
//     supported: it cannot be told apart from the result byte of a reply.
//
// Barcode text never contains 0x00 or 0x01, so a 22/33 block ending in a
// result byte is a reply wherever it appears in a burst (for example when a
// "stop decoding" reply arrives right after a barcode).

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

// Read / status replies carry binary bytes; barcode text only has CR, LF,
// tab and GS (GS1 field separator) below 0x20.
inline bool has_binary_byte(const std::string &s, size_t from) {
  for (size_t i = from; i < s.size(); i++) {
    auto b = static_cast<uint8_t>(s[i]);
    if (b < 0x20 && b != '\r' && b != '\n' && b != '\t' && b != 0x1D)
      return true;
  }
  return false;
}

// 22 <PID> <FID> <PAR> <RID> or 33 <PID> <FID> <PAR> <RID>. PAR repeats the
// command's value only when it had exactly one parameter byte (FID bits 7..6
// == 01); otherwise it is 00.
inline bool is_short_reply(const std::string &s, size_t i) {
  if (i >= s.size() || s.size() - i < 5)
    return false;
  auto type = static_cast<uint8_t>(s[i]);
  auto fid = static_cast<uint8_t>(s[i + 2]);
  auto par = static_cast<uint8_t>(s[i + 3]);
  auto rid = static_cast<uint8_t>(s[i + 4]);
  if (type != 0x22 && type != 0x33)
    return false;
  if (rid != 0x00 && rid != 0x01)
    return false;
  return (fid & 0xC0) == 0x40 || par == 0x00;
}

// A barcode ending in '"' (0x22) or '3' (0x33) right before a reply can look
// like a reply starting one byte early. The result byte ends the real reply,
// so when two candidates overlap the later one wins.
inline bool is_reply_at(const std::string &s, size_t i) {
  if (!is_short_reply(s, i))
    return false;
  for (size_t k = 1; k <= 4; k++) {
    if (is_short_reply(s, i + k))
      return false;
  }
  return true;
}

inline ParsedFrame parse_frame(const std::string &frame) {
  ParsedFrame out;
  const size_t n = frame.size();
  std::string current;

  auto end_barcode = [&]() {
    if (!current.empty())
      out.barcodes.push_back(current);
    current.clear();
  };

  for (size_t pos = 0; pos < n;) {
    auto b = static_cast<uint8_t>(frame[pos]);

    if (is_reply_at(frame, pos)) {
      end_barcode();
      out.replies.push_back({b, static_cast<uint8_t>(frame[pos + 1]), static_cast<uint8_t>(frame[pos + 2]),
                             frame[pos + 4] == 0x00});
      pos += 5;
      continue;
    }

    // Variable-length read / status reply: it has no terminator, so it takes
    // the rest of the burst. Only recognised where a barcode would start.
    if (current.empty() && (b == 0x24 || b == 0x44) && n - pos >= 2 && has_binary_byte(frame, pos)) {
      uint8_t pid = static_cast<uint8_t>(frame[pos + 1]);
      uint8_t fid = n - pos >= 3 ? static_cast<uint8_t>(frame[pos + 2]) : 0;
      out.replies.push_back({b, pid, fid, true});
      break;
    }

    if (is_line_end(b)) {
      end_barcode();
    } else if (keep_byte(b)) {
      current.push_back(static_cast<char>(b));
    }
    pos++;
  }
  end_barcode();
  return out;
}

}  // namespace uart_readline
}  // namespace esphome
