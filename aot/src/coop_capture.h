#pragma once
#include "coop_flight.h"
#include <filesystem>
#include <fstream>
#include <locale>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>

namespace ao2::diagnostics
{
  namespace fs = std::filesystem;
  inline constexpr size_t MiB = 1024 * 1024;

  // A reader sees only a complete file following a normal close and rename.
  // Power-loss durability would additionally require platform-specific flushes.
  inline bool Publish(const fs::path& target, std::string_view bytes)
  {
    fs::path temp = target;
    temp += ".partial";
    std::ofstream out(temp, std::ios::binary | std::ios::trunc);
    out.write(bytes.data(), std::streamsize(bytes.size()));
    out.close();
    if (!out) return false;
    std::error_code ec;
    fs::rename(temp, target, ec);
    return !ec;
  }

  inline bool Export(const fs::path& target, const flight::Ring& ring)
  {
    std::ostringstream bytes;
    bytes.imbue(std::locale::classic());
    return flight::write_csv(bytes, ring) && bytes.tellp() < std::streamoff(2 * MiB)
        && Publish(target, bytes.str());
  }

  // At most two chunks. Complete records only, with an explicit marker for
  // discarded history. File sizes and cumulative writes are both bounded.
  class BoundedLog
  {
  public:
    void Open(const fs::path& path, size_t chunk)
    {
      path_ = path;
      chunk_ = chunk;
      stream_.open(path_, std::ios::binary | std::ios::trunc);
      if (!stream_ || chunk < 64) throw std::runtime_error("Cannot initialize bounded capture");
    }

    bool Write(std::string_view record)
    {
      constexpr std::string_view dropped = "# DROPPED remaining records (capture limit)\n";
      if (done_ || !stream_) return false;
      if (used_ + record.size() + dropped.size() > chunk_)
      {
        if (rotated_ || record.size() + dropped.size() > chunk_)
        {
          stream_ << dropped;
          Close();
          return false;
        }
        stream_.close();
        if (!stream_) return false;
        fs::path old = path_;
        old += ".1";
        std::error_code ec;
        fs::rename(path_, old, ec);
        if (ec) return false;
        stream_.open(path_, std::ios::binary | std::ios::trunc);
        used_ = 0;
        rotated_ = true;
      }
      stream_.write(record.data(), std::streamsize(record.size()));
      used_ += record.size();
      if (++count_ % 60 == 0) stream_.flush();
      return bool(stream_);
    }

    void Close()
    {
      done_ = true;
      if (stream_.is_open()) stream_.close();
    }

  private:
    fs::path path_;
    std::ofstream stream_;
    size_t chunk_ = 0, used_ = 0, count_ = 0;
    bool done_ = false, rotated_ = false;
  };
}
