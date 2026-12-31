// Exercise the patched SDK's actual policy and the ELF lookup used by mouse_aim.
// Devices are only descriptors. No physical input devices or SDL events are used.
#include <dlfcn.h>
#include <rex/input/device_assignment.h>
#include <rex/input/input_system.h>
#include <rex/cvar.h>
#include <iostream>

int main() {
  using namespace rex::input;
  auto owner = reinterpret_cast<decltype(&rex_input_keyboard_user)>(
      dlsym(RTLD_DEFAULT, "rex_input_keyboard_user"));
  if (!owner) return 1;
  constexpr DeviceId keyboard{11}, first{21}, second{22}, nop{31};
  std::vector<DeviceInfo> devices{
      {first, 0, "Controller A", "", false}, {second, 1, "Controller B", "", false},
      {keyboard, 2, "Keyboard and Mouse", "", true}, {nop, 3, "Stand-in", "", true}};
  SlotAssignment policy;
  auto check = [&](uint32_t expected, std::vector<DeviceId> p1, std::vector<DeviceId> p2) {
    policy.OnDevicesChanged(devices);
    std::vector<DeviceId> one, two;
    policy.DevicesForUser(0, one);
    policy.DevicesForUser(1, two);
    return owner() == expected && one == p1 && two == p2;
  };
  if (!check(0, {first, keyboard, nop}, {second}) || rex_input_gamepads() != 2) return 2;
  if (!rex::cvar::SetFlagByName("input_player1", "pad1") ||
      !rex::cvar::SetFlagByName("input_player2", "keyboard,pad2") ||
      !check(1, {first, nop}, {second, keyboard})) return 3;
  auto generation = AssignmentGeneration();
  rex_input_split_players(1, 0, 2, 1);
  if (generation == AssignmentGeneration() || !check(0, {second, keyboard, nop}, {first})) return 4;
  rex_input_split_players(2, UINT32_MAX, 1, 2);
  if (!check(UINT32_MAX, {first, nop}, {second, nop})) return 5;
  rex_input_split_players(0, 0, 0, 0);
  devices.erase(devices.begin());
  if (!check(1, {nop}, {second, keyboard}) || rex_input_gamepads() != 1) return 6;
  std::cout << "SDK input: ELF owner lookup, player 2 keyboard, split override, disabled keyboard, "
               "restoration and hot unplug passed\n";
}
