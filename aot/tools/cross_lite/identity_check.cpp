// Use only in an empty private working directory supplied by smoke.py.
// Output contains a throwaway public key, player ID and detached test signature.
#include "identity.h"

#include <filesystem>
#include <iostream>
#include <string>

namespace id = ao2::identity;
namespace fs = std::filesystem;

static std::string hex(const auto& bytes) {
  constexpr char digits[] = "0123456789abcdef";
  std::string result;
  for (auto v : bytes) {
    result += digits[v >> 4];
    result += digits[v & 15];
  }
  return result;
}

int main(int argc, char** argv) {
  if (argc != 2) return 2;
  const std::string_view mode = argv[1];
  if (mode == "create") {
    if (!fs::is_empty(fs::current_path())) return 2;
  } else if (mode != "reload" || !fs::is_regular_file("settings/identity.key") ||
             !fs::is_regular_file("test.created")) {
    return 2;
  }
  if (!id::Start() || !id::Ready()) return 1;
  const auto public_key = id::OwnPublicKey();
  const auto player = id::OwnPlayerId();
  constexpr std::string_view message = "AO2 host component signature test";
  const auto signature = id::Sign(message);
  if (!id::Verify(public_key, message, signature) || id::Verify(public_key, "changed", signature)
      || id::Verify(public_key, message, {}) || player != id::PlayerIdOf(public_key)
      || id::OwnXuid() != id::XuidOf(player) || player.size() != 32) return 1;
  std::cout << hex(public_key) << ' ' << player << ' ' << hex(signature) << '\n';
}
