// (Wondershot) How late a gameplay datagram arrives over the room's kind of channel, through a simulated network: two real
// WebRTC connections in this process, with a relay between them that delays and loses their packets. No service, no game.
//   channel_bench <key=value>...   delay= one way ms, jitter= ms, loss= percent, burst= ms of silence every= ms,
//   rate= datagrams/s, size= bytes, seconds=, and the channel's: lifetime= (0: maxRetransmits 0) rto= rtomax= sack= cwnd= burstmtu= tries=
// Prints one line: arrived %, and the delay over the network's own (ms): median, 99 %, worst; the longest gap between arrivals;
// and how long making a connection took.
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <mmsystem.h>
using socklen = int;
#else
#include <arpa/inet.h>
#include <sys/socket.h>
#include <unistd.h>
using SOCKET = int;
using socklen = socklen_t;
#define closesocket close
#endif
#include <rtc/rtc.hpp>
#include "../../host/wonder_online/channel.h"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <mutex>
#include <queue>
#include <random>
#include <regex>
#include <string>
#include <thread>
#include <vector>
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
static double nowMs() { return std::chrono::duration<double, std::milli>(Clock::now().time_since_epoch()).count(); }
static std::map<std::string, double> option{{"delay", 40}, {"jitter", 5}, {"loss", 0}, {"burst", 0}, {"rate", 60}, {"size", 200},
                                            {"seconds", 20}, {"tuned", 0}, {"lifetime", 0}, {"rto", 200}, {"rtomax", 10000},
                                            {"sack", 20}, {"cwnd", 10}, {"burstmtu", 10}, {"tries", 5}, {"every", 3000}};

// Side n's packets come in at port[n]; they leave to the other side from the other port, so each sees one steady address
struct Relay {
    struct Item { double due; int to; std::vector<char> data; bool operator<(const Item &o) const { return due > o.due; } };
    SOCKET sock[2]; unsigned short port[2]; sockaddr_in peer[2]{}; std::atomic<bool> known[2]{}, stop{false}, shaped{false};
    std::mutex mutex; std::priority_queue<Item> line; std::vector<std::thread> threads; double began = 0;
    Relay() {
        for (int i = 0; i < 2; ++i) {
            sock[i] = socket(AF_INET, SOCK_DGRAM, 0);
            sockaddr_in a{}; a.sin_family = AF_INET; a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
            socklen n = sizeof a;
            if (bind(sock[i], (sockaddr *)&a, sizeof a) || getsockname(sock[i], (sockaddr *)&a, &n)) std::abort();
            port[i] = ntohs(a.sin_port);
#ifdef _WIN32
            DWORD wait = 50;
#else
            timeval wait{0, 50000};
#endif
            setsockopt(sock[i], SOL_SOCKET, SO_RCVTIMEO, (const char *)&wait, sizeof wait);
            threads.emplace_back([this, i] { take(i); });
        }
        threads.emplace_back([this] { give(); });
    }
    void take(int side) {
        std::mt19937 random(side + 1); std::uniform_real_distribution<double> unit(0, 1);
        std::vector<char> buffer(4096);
        while (!stop) {
            sockaddr_in from{}; socklen n = sizeof from;
            const int size = (int)recvfrom(sock[side], buffer.data(), (int)buffer.size(), 0, (sockaddr *)&from, &n);
            if (size <= 0) continue;
            const double now = nowMs();
            std::lock_guard<std::mutex> lock(mutex);
            peer[side] = from; known[side] = true;
            if (shaped) {
                if (unit(random) * 100 < option["loss"]) continue;
                if (option["burst"] && std::fmod(now - began, option["every"]) > option["every"] - option["burst"]) continue;
            }
            line.push({now + option["delay"] + (shaped ? unit(random) * option["jitter"] : 0), 1 - side, {buffer.begin(), buffer.begin() + size}});
        }
    }
    void give() {
        while (!stop) {
            std::unique_lock<std::mutex> lock(mutex);
            if (line.empty() || line.top().due > nowMs()) { lock.unlock(); std::this_thread::sleep_for(500us); continue; }
            Item item = line.top(); line.pop();
            if (known[item.to]) sendto(sock[item.to], item.data.data(), (int)item.data.size(), 0, (sockaddr *)&peer[item.to], sizeof(sockaddr_in));
        }
    }
    ~Relay() { stop = true; for (auto &t : threads) t.join(); closesocket(sock[0]); closesocket(sock[1]); }
};

int main(int argc, char **argv) {
#ifdef _WIN32
    WSADATA data; WSAStartup(MAKEWORD(2, 2), &data); timeBeginPeriod(1);
#endif
    for (int i = 1; i < argc; ++i) if (char *eq = std::strchr(argv[i], '=')) option[std::string(argv[i], eq)] = std::atof(eq + 1);
    rtc::InitLogger(rtc::LogLevel::None);
    rtc::DataChannelInit init;
    if (option["tuned"]) { tuneGameplayChannels(); init = gameplayChannel(); }
    else {
        auto ms = [](const char *k) { return std::chrono::milliseconds((int)option[k]); };
        rtc::SctpSettings s; s.minRetransmitTimeout = ms("rto"); s.maxRetransmitTimeout = ms("rtomax"); s.delayedSackTime = ms("sack");
        s.initialCongestionWindow = (size_t)option["cwnd"]; s.maxBurst = (size_t)option["burstmtu"]; s.maxRetransmitAttempts = (unsigned)option["tries"];
        rtc::SetSctpSettings(s);
        init.reliability.unordered = true;
        if (option["lifetime"]) init.reliability.maxPacketLifeTime = ms("lifetime"); else init.reliability.maxRetransmits = 0;
    }
    int result = 1;
    {
        Relay relay;
        rtc::Configuration config; config.bindAddress = "127.0.0.1"; config.maxMessageSize = 4096;
        const double making = nowMs();
        std::shared_ptr<rtc::PeerConnection> pc[2] = {std::make_shared<rtc::PeerConnection>(config), std::make_shared<rtc::PeerConnection>(config)};
        const double made = (nowMs() - making) / 2;
        std::shared_ptr<rtc::DataChannel> dc[2]; std::atomic<int> open{0}; std::mutex mutex;
        struct Seen { std::vector<double> late; double last = 0, gap = 0; } seen[2];
        auto wire = [&](int side, std::shared_ptr<rtc::DataChannel> channel) {
            dc[side] = channel;
            channel->onOpen([&] { ++open; });
            channel->onMessage([&, side](rtc::message_variant m) {
                const double now = nowMs(); double sent;
                const auto &b = std::get<rtc::binary>(m); std::memcpy(&sent, b.data(), sizeof sent);
                std::lock_guard<std::mutex> lock(mutex);
                if (sent <= 0) return;
                auto &s = seen[side]; s.late.push_back(now - sent - option["delay"]);
                if (s.last) s.gap = std::max(s.gap, now - s.last);
                s.last = now;
            });
        };
        for (int i = 0; i < 2; ++i) {
            pc[i]->onLocalDescription([&, i](rtc::Description d) { d.extractCandidates(); pc[1 - i]->setRemoteDescription(d); });
            pc[i]->onLocalCandidate([&, i](rtc::Candidate c) {   // the other side is told the relay's port in place of this one's
                std::string text(c);
                text = std::regex_replace(text, std::regex(" 127\\.0\\.0\\.1 [0-9]+ "), " 127.0.0.1 " + std::to_string(relay.port[1 - i]) + " ");
                std::thread([&, i, text, mid = c.mid()] { std::this_thread::sleep_for(100ms); pc[1 - i]->addRemoteCandidate(rtc::Candidate(text, mid)); }).detach();
            });
        }
        pc[1]->onDataChannel([&](std::shared_ptr<rtc::DataChannel> channel) { wire(1, channel); if (channel->isOpen() && open < 2) ++open; });
        wire(0, pc[0]->createDataChannel("wondershot-gameplay", init));
        const double limit = nowMs() + 15000;
        while (nowMs() < limit && !(dc[0]->isOpen() && dc[1] && dc[1]->isOpen())) std::this_thread::sleep_for(10ms);
        if (!(dc[0]->isOpen() && dc[1] && dc[1]->isOpen())) std::puts("no connection");
        else {
            std::this_thread::sleep_for(500ms);
            relay.began = nowMs(); relay.shaped = true;
            const int count = (int)(option["rate"] * option["seconds"]);
            std::vector<std::byte> payload((size_t)std::max(8.0, option["size"]));
            for (int n = 0; n < count; ++n) {
                const double due = relay.began + n * 1000 / option["rate"];
                while (nowMs() < due) std::this_thread::sleep_for(500us);
                for (auto &channel : dc) { const double sent = nowMs(); std::memcpy(payload.data(), &sent, sizeof sent); try { channel->send(payload.data(), payload.size()); } catch (...) {} }
            }
            std::this_thread::sleep_for(1500ms);
            std::lock_guard<std::mutex> lock(mutex);
            std::vector<double> all(seen[0].late); all.insert(all.end(), seen[1].late.begin(), seen[1].late.end());
            std::sort(all.begin(), all.end());
            if (!all.empty()) {
                std::printf("arrived %.1f%% late median %.1f p99 %.1f worst %.1f gap %.0f making %.1f\n", 100.0 * all.size() / (2.0 * count), all[all.size() / 2],
                            all[all.size() * 99 / 100], all.back(), std::max(seen[0].gap, seen[1].gap), made);
                result = 0;
            }
        }
        for (auto &p : pc) { p->resetCallbacks(); p->close(); }
        std::this_thread::sleep_for(200ms);
    }
    std::fflush(stdout);
    std::_Exit(result);
}
