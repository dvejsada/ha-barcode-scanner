// Host-side tests for the scanner frame parser.
// Run from the repository root:
//   g++ -std=c++17 -Wall -Wextra -I esphome/custom_components/uart_readline
//       tests/test_frame_parser.cpp -o test_frame_parser && ./test_frame_parser
#include "frame_parser.h"

#include <cstdio>
#include <string>
#include <vector>

using esphome::uart_readline::parse_frame;

static int failures = 0;

static void expect(const char *name, const std::string &frame, std::vector<std::string> barcodes, size_t replies) {
  auto out = parse_frame(frame);
  if (out.barcodes != barcodes || out.replies.size() != replies) {
    failures++;
    std::printf("FAIL %s: got %zu barcodes, %zu replies\n", name, out.barcodes.size(), out.replies.size());
    for (auto &b : out.barcodes)
      std::printf("  [%s]\n", b.c_str());
  } else {
    std::printf("ok   %s\n", name);
  }
}

static std::string bytes(std::initializer_list<int> b) {
  std::string s;
  for (int c : b)
    s.push_back(static_cast<char>(c));
  return s;
}

int main() {
  // Replies documented in the scanner protocol manual
  expect("config write reply", bytes({0x22, 0x61, 0x41, 0x00, 0x00}), {}, 1);
  expect("stop decode reply", bytes({0x33, 0x75, 0x02, 0x00, 0x00}), {}, 1);
  expect("config read reply", bytes({0x24, 0x61, 0x41, 0x05}), {}, 1);
  expect("status reply", bytes({0x44, 0x02, 0xC1, 0x00, 0x09, 'B', 'F', '3', '5', '3', '1', '_', '1', '.', '0'}), {}, 1);
  expect("illegal command reply", bytes({0x22, 0x61, 0x41, 0x09, 0x01}), {}, 1);
  expect("several replies", bytes({0x22, 0x42, 0x40, 0x00, 0x00, 0x22, 0x61, 0x41, 0x00, 0x00}), {}, 2);

  // Barcodes the old parser mangled or dropped
  expect("EAN-13 starting with 3", "3017620422003", {"3017620422003"}, 0);
  expect("code starting with D", "DE123456789", {"DE123456789"}, 0);
  expect("code starting with $", "$100", {"$100"}, 0);
  expect("short code", "42", {"42"}, 0);
  expect("UTF-8 QR content", "P\xC5\x99\xC3\xADli\xC5\xA1", {"P\xC5\x99\xC3\xADli\xC5\xA1"}, 0);
  expect("GS1 with GS separator", "0109501101530003\x1D" "10ABC", {"0109501101530003\x1D" "10ABC"}, 0);
  std::string long_qr(400, 'x');
  expect("long QR in one piece", long_qr, {long_qr}, 0);

  // Suffixes and mixed frames
  expect("CRLF suffix", "12345\r\n", {"12345"}, 0);
  expect("two codes, CRLF", "111\r\n222\r\n", {"111", "222"}, 0);
  expect("NUL suffix", bytes({'A', 'B', 'C', 0x00}), {"ABC"}, 0);
  expect("reply then barcode", bytes({0x33, 0x75, 0x02, 0x00, 0x00, '9', '8', '7'}), {"987"}, 1);
  expect("barcode then reply", bytes({'A', 'B', 'C', '1', '2', '3', 0x33, 0x75, 0x02, 0x00, 0x00}), {"ABC123"}, 1);
  expect("barcode, CRLF, reply", bytes({'1', '2', '3', '\r', '\n', 0x33, 0x75, 0x02, 0x00, 0x00}), {"123"}, 1);
  expect("GS1 starting with D", "D12\x1D" "345", {"D12\x1D" "345"}, 0);
  expect("GS1 starting with $", "$12\x1D" "345", {"$12\x1D" "345"}, 0);
  expect("barcode ending in quote, then reply", bytes({'X', '"', 0x33, 0x75, 0x02, 0x00, 0x00}), {"X\""}, 1);
  expect("Code 93 enable reply (PID 0x22)", bytes({0x22, 0x22, 0x40, 0x01, 0x00, 0x22, 0x61, 0x41, 0x00, 0x00}), {}, 2);
  expect("lone 3 at end", "123", {"123"}, 0);
  expect("5 chars starting with 3", "34567", {"34567"}, 0);
  expect("empty", "", {}, 0);

  std::printf(failures ? "\n%d FAILED\n" : "\nall passed\n", failures);
  return failures ? 1 : 0;
}
