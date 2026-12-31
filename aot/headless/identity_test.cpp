#include "identity.h"

#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <unistd.h>

namespace id = ao2::identity;
namespace fs = std::filesystem;
#define CHECK(test) do { if (!(test)) throw std::runtime_error(#test); } while (false)

std::string Hex(const auto &bytes)
{
  constexpr char digits[] = "0123456789abcdef";
  std::string hex;
  for (auto byte : bytes)
  {
    hex += digits[byte >> 4];
    hex += digits[byte & 15];
  }
  return hex;
}

// Synthetic AO2I1 data. Only exercise the signing boundary, no live invite.
std::string Payload(const id::PublicKey &pk)
{
  return "AO2I1 HELLO\nname=Test\npk=" + Hex(pk) + "\nts=1700000000\n";
}

int main(int argc, char **argv)
{
  const auto original = fs::current_path();
  bool interop = argc == 2 && std::string_view(argv[1]) == "--interop";
  char dir[] = "identity-test-XXXXXX";
  if (!interop)
  {
    CHECK(mkdtemp(dir));
    fs::current_path(dir);
  }

  if (!id::Start())
    return 2;
  CHECK(id::Ready() && id::Start());
  auto pk = id::OwnPublicKey();
  auto data = Payload(pk);
  auto sig = id::Sign(data);
  CHECK(id::Verify(pk, data, sig));
  CHECK(!id::Verify(pk, data + "!", sig));
  CHECK(!id::Verify({}, data, sig));
  CHECK(!id::Verify(pk, data, {}));
  CHECK(id::OwnPlayerId().size() == 32 && id::OwnXuid() != 0);
  CHECK(id::NormalizeFriendCode(id::OwnFriendCode()) == id::OwnFriendCode());
  CHECK(id::NormalizeFriendCode("oi l1-2345") == "0111-2345");
  CHECK(id::NormalizeFriendCode("invalid").empty());
  if (interop)
  {
    // Independent SunEC peer supplies X||Y followed by raw r||s.
    id::PublicKey other;
    id::Signature proof;
    CHECK(std::cin.read(reinterpret_cast<char *>(other.data()), other.size()));
    CHECK(std::cin.read(reinterpret_cast<char *>(proof.data()), proof.size()));
    CHECK(id::Verify(other, Payload(other), proof));
    std::cout << Hex(pk) << ' ' << Hex(sig) << ' ' << id::OwnPlayerId() << ' '
              << id::OwnFriendCode() << ' ' << std::hex << id::OwnXuid() << ' ' << id::DefaultGamertag() << '\n';
    return 0;
  }
  auto mode = fs::status("settings/identity.key").permissions();
  CHECK((mode & (fs::perms::group_all | fs::perms::others_all)) == fs::perms::none);
  fs::current_path(original);
  fs::remove_all(dir);
  std::cout << "P-256 roundtrip, changed data, invalid point/signature, IDs and key mode passed\n";
}
