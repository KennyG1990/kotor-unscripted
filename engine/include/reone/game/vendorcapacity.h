/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include "reone/net/protocol.h"

namespace reone::game {

// The synchronized guest already includes equipment and preserved cross-game
// items. Budget a new slot even when a live stack might absorb the purchase.
inline bool vendorItemFits(const net::GuestCharacter &guest, const net::GuestItem &item, size_t count = 1) {
    if (!count || count > net::kMaxGuestItems || guest.items.size() > net::kMaxGuestItems - count) {
        return false;
    }
    auto projected = guest;
    projected.items.insert(projected.items.end(), count, item);
    auto bytes = net::encode(projected);
    net::GuestCharacter restored;
    return bytes.size() <= net::kMaxGuestCharacterBytes && net::decode(bytes, restored) &&
           restored.items.size() == projected.items.size();
}

} // namespace reone::game
