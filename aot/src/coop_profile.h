#pragma once

#include <optional>
#include <string>
#include <string_view>

namespace ao2::diagnostics
{
  enum class Kind { Boolean, Integer, Real, Language };
  struct Key
  {
    const char* name;
    Kind type;
    const char* play;
    const char* trace = nullptr;
  };

  // Stable protocol order. Values are canonical TOML literals, deliberately
  // independent of locale, cvar registration order, CPU and operating system.
  inline constexpr Key keys[] = {
    {"ao2_fps_unlock", Kind::Boolean, "true"},
    {"ao2_fps_unlock_mode", Kind::Integer, "2"},
    {"ao2_fps_target", Kind::Integer, "30"},
    {"ao2_decouple", Kind::Boolean, "true"},
    {"ao2_sim_hz", Kind::Integer, "30"},
    {"ao2_coop_no_extra_draws", Kind::Boolean, "true"},
    {"ao2_coop_step_slip", Kind::Boolean, "true"},
    {"ao2_interp_camera", Kind::Boolean, "false"},
    {"ao2_interp_captures", Kind::Boolean, "false"},
    {"ao2_interp_objects", Kind::Boolean, "false"},
    {"ao2_coop_input_auto", Kind::Boolean, "false"},
    {"ao2_coop_input_margin_ms", Kind::Integer, "50"},
    {"ao2_coop_force_lod", Kind::Boolean, "true"},
    {"ao2_coop_lod_scale", Kind::Real, "2.0"},
    {"ao2_coop_ragdoll_pool_fix", Kind::Boolean, "true"},
    {"ao2_coop_whole_level_visibility", Kind::Boolean, "true"},
    {"ao2_coop_isolate_buoyancy_rand", Kind::Boolean, "true"},
    {"ao2_coop_block_streaming", Kind::Boolean, "false"},
    {"ao2_coop_sync_pool", Kind::Boolean, "false"},
    {"ao2_coop_god_mode", Kind::Boolean, "false"},
    {"ao2_game_language", Kind::Language, "\"en\""},
    {"log_to_files", Kind::Boolean, "false", "true"},
    {"ao2_coop_debug", Kind::Boolean, "false", "true"},
    {"ao2_coop_sync_trace", Kind::Boolean, "false", "true"},
    {"ao2_coop_state_hash", Kind::Integer, "0"},
    {"ao2_coop_sync_dump", Kind::Integer, "0"},
  };
  static_assert(sizeof(keys) / sizeof(*keys) == 26);

  struct Resolution
  {
    std::string bytes;
    std::string errors;
  };

  template<class Read>
  Resolution Resolve(std::string_view mode, Read read)
  {
    Resolution result;
    if (mode != "play" && mode != "trace") return {{}, "expected ao2_profile=play or trace"};
    for (const Key& k : keys)
    {
      std::optional<std::string> value = read(k);
      if (!value || *value != ((mode == "trace" && k.trace) ? k.trace : k.play))
      {
        result.errors += k.name;
        result.errors += value ? " differs\n" : " missing or wrong type\n";
        continue;
      }
      result.bytes += k.name;
      result.bytes += " = " + *value + "\n";
    }
    if (!result.errors.empty()) result.bytes.clear();
    return result;
  }
}
