/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include "reone/net/protocol.h"

namespace reone::game {

// The synchronized guest already includes equipment and preserved cross-game
// items. Budget a new slot even when a live stack might absorb the purchase.
inline bool vendorItemFits(const net::GuestCharacter &guest, const net::GuestItem &item) {
    if (guest.items.size() >= net::kMaxGuestItems) {
        return false;
    }
    auto projected = guest;
    projected.items.push_back(item);
    auto bytes = net::encode(projected);
    net::GuestCharacter restored;
    return bytes.size() <= net::kMaxGuestCharacterBytes && net::decode(bytes, restored) &&
           restored.items.size() == projected.items.size();
}

} // namespace reone::game
