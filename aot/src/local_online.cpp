// The Linux research build uses the LAN or direct6 lobby. Keep the optional
// presence and vendor bridges disabled without advertising fake success.
#include "coop_invite.h"
#include "ea_server.h"
#include "openportroid_net.h"

#include <rex/cvar.h>
#include <stdexcept>

REXCVAR_DEFINE_UINT32(ao2_invite_port, 18491, "Online", "Reserved for the optional invitation service");

namespace ao2::invite
{
  void Start() {}
  void ShowPlayers() { ea::LogMessage("Use Campaign > Search Co-op Game for the private lobby"); }
  bool HasPendingInvite() { return false; }
  void AcceptPendingInvite() {}
  bool Running() { return false; }
  bool IsOtherBuild(const std::string &) { return true; }
  void InviteAddress(uint32_t, const std::string &) { ShowPlayers(); }
  bool HostsGame() { return false; }
  void OnPartnerLost(uint32_t, bool desync)
  {
    ea::LogMessage(desync ? "Lockstep mismatch. Preserve both traces before restarting."
                          : "Partner disconnected. Restart the pair at the last checkpoint.");
  }
  bool DrawTab(ImVec2, float, bool)
  {
    ImGui::TextUnformatted("Use Campaign > Search Co-op Game. Invites are disabled.");
    return false;
  }
}

namespace ao2::opnet
{
  void Start(const std::string &, uint16_t, const std::string &)
  {
    throw std::runtime_error("OpenPortroid service unavailable in this Linux build");
  }
  bool Active() { return false; }
  std::string KeyHex() { return {}; }
  uint32_t SelfIp(int) { return 0; }
  std::vector<uint32_t> PeerAddresses() { return {}; }
  void Connect(uint32_t) {}
  std::string PathTo(uint32_t) { return {}; }
}
