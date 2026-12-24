// (Wondershot) How a room's gameplay channels send (transport.cpp). A datagram is only worth something while it is fresh, so
// one that waited too long is dropped, as UDP would, and a channel that lost everything for a moment sends again soon after.
// Only the sending side's timing is here: encryption, who may join and who may send as whom are not touched by it.
// Measured by tests/online/channel_bench.cpp.
#pragma once
#include <rtc/rtc.hpp>
#include <chrono>

// Process-wide: before the first connection is made.
inline void tuneGameplayChannels() {
    using namespace std::chrono_literals;
    rtc::SctpSettings settings;
    // After a network's pause the library waits its retransmission time, doubled each time (200 ms to 10 s by default): the
    // game stood still for as long again as the pause itself.
    settings.minRetransmitTimeout = 50ms;
    settings.maxRetransmitTimeout = 500ms;
    // As many tries as keep a silent connection for some 12 s, as the defaults do.
    settings.maxRetransmitAttempts = 24;
    settings.initialCongestionWindow = 32;
    settings.maxBurst = 32;
    rtc::SetSctpSettings(settings);
}
inline rtc::DataChannelInit gameplayChannel() {
    rtc::DataChannelInit init;
    init.reliability.unordered = true;
    // Not maxRetransmits = 0: that never drops what has not been sent yet, and with some loss and steady traffic the
    // library's own queue grew to seconds.
    init.reliability.maxPacketLifeTime = std::chrono::milliseconds(100);
    return init;
}
