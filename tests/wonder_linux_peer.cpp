// Two instances, pointed at tests/wonder_linux_rooms.py inside an isolated VM.
#include "online_ui.h"
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <thread>
#include <cstdlib>
#include <dlfcn.h>

int main(int argc, char **argv) {
    assert(argc == 2);
    int node = std::atoi(argv[1]), other = 1 - node;
    auto ui = reinterpret_cast<int (*)(int, void *, unsigned)>(dlsym(RTLD_DEFAULT, "wonder_online_ui"));
    WonderOnlineView view{};
    assert(ui && ui(WONDER_UI_GET, &view, sizeof view) && view.privacy && view.enabled);
    unsigned char security[68]{}, info[0x480]{};
    if (!node) assert(!wonder_online_prepare_host(security, 2)); // No TURN on the test service.
    int privacy = 0;
    assert(ui(WONDER_UI_PRIVACY, &privacy, sizeof privacy));
    assert(wonder_profile_set_name(node ? "Guest" : "Host"));
    if (!node) {
        assert(wonder_online_prepare_host(security, 2));
        assert(wonder_online_publish_info(info, nullptr, 0, nullptr, 0));
    } else {
        int refusal = 0;
        assert(wonder_online_scan(info, 1) == 1);
        assert(wonder_online_prepare_join(info, info + 16, security, 1, &refusal) == 1);
    }
    bool received = false;
    for (int i = 0; i < 400; i++) {
        std::this_thread::sleep_for(std::chrono::milliseconds(75));
        if (!(wonder_online_open_mask() & (1u << other))) continue;
        int source = -1;
        uint16_t port = 0;
        char buffer[32]{};
        assert(wonder_online_send(other, 1801, 1802, "test", 4));
        if (wonder_online_receive(buffer, sizeof buffer, 1802, 3, &source, &port) == 4) {
            assert(source == other && port == 1801 && !std::memcmp(buffer, "test", 4));
            received = true;
            for (int n = 0; n < 10; ++n) {
                wonder_online_send(other, 1801, 1802, "test", 4);
                std::this_thread::sleep_for(std::chrono::milliseconds(50));
            }
            break;
        }
    }
    wonder_online_disconnect();
    assert(received);
    std::printf("PEER_PASS %d\n", node);
}
