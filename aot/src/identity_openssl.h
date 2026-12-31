#pragma once

// Linux backend. Calls with private state are serialized by identity.cpp.
#include "identity.h"

#include <filesystem>

namespace ao2::identity::crypto
{
  bool LoadOrCreate(const std::filesystem::path &path, PublicKey &out, bool &loaded);
  Signature Sign(std::string_view data);
  bool Verify(const PublicKey &key, std::string_view data, const Signature &signature);
}
