// Synthetic registrations of game-only settings. SDK registration, CLI parsing,
// log_to_files, reporting, checks, trigger, drift callback and export are real.
#include "coop_diagnostics.h"
#include <rex/cvar.h>
#include <cstdio>
#include <stdexcept>
#include <string>

#define FLAG(type, name, value) REXCVAR_DEFINE_##type(name, value, "Fixture", "Synthetic setting")
FLAG(BOOL, ao2_fps_unlock, false);
FLAG(INT32, ao2_fps_unlock_mode, 0);
FLAG(INT32, ao2_fps_target, 0);
FLAG(BOOL, ao2_decouple, false);
FLAG(INT32, ao2_sim_hz, 60);
FLAG(BOOL, ao2_coop_no_extra_draws, false);
FLAG(BOOL, ao2_coop_step_slip, false);
FLAG(BOOL, ao2_interp_camera, true);
FLAG(BOOL, ao2_interp_captures, true);
FLAG(BOOL, ao2_interp_objects, true);
FLAG(BOOL, ao2_coop_input_auto, true);
FLAG(INT32, ao2_coop_input_margin_ms, 0);
FLAG(BOOL, ao2_coop_force_lod, false);
FLAG(DOUBLE, ao2_coop_lod_scale, 1.0);
FLAG(BOOL, ao2_coop_ragdoll_pool_fix, false);
FLAG(BOOL, ao2_coop_whole_level_visibility, false);
FLAG(BOOL, ao2_coop_isolate_buoyancy_rand, false);
FLAG(BOOL, ao2_coop_block_streaming, true);
FLAG(BOOL, ao2_coop_sync_pool, true);
FLAG(BOOL, ao2_coop_god_mode, true);
FLAG(STRING, ao2_game_language, "auto");
FLAG(BOOL, ao2_coop_debug, false);
FLAG(BOOL, ao2_coop_sync_trace, false);
FLAG(INT32, ao2_coop_state_hash, 10);
FLAG(INT32, ao2_coop_sync_dump, 10);
#undef FLAG

int main(int argc, char** argv)
{
  using namespace ao2::diagnostics;
  rex::cvar::Init(argc, argv);
  rex::cvar::ApplyEnvironment();
  rex::cvar::FinalizeInit();
  try { Start(); }
  catch (const std::runtime_error& ex)
  {
    std::fprintf(stderr, "%s\n", ex.what());
    return 2;
  }
  if (SharedSettings().empty()) return 3;
  if (!rex::cvar::SetFlagByName("ao2_sim_hz", "60") || !SharedSettings().empty()) return 4;
  if (!rex::cvar::SetFlagByName("ao2_sim_hz", "30") || !SharedSettings().empty()) return 5;
  for (uint32_t i = 0; i < 128; ++i)
  {
    SyncTick(1.25, 0);
    EngineTime(3.0, false);
    EngineTime(0.125, true);
    EngineTime(0.375, true);
    Sample(i, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 7);
  }
  if (Recording()) return 6;
  Stop();
  return 0;
}
