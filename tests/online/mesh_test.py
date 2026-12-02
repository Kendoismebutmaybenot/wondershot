"""Multi-node Local Wireless room test: real nodes (tests/online/room.c, through the real WebRTC transport)
against a local room service (wrangler dev, TURN off). Every node is its own process with its own profile, so
identities are as distinct as on separate PCs; all of them run on this one PC.

    python -I tests/online/mesh_test.py <ldn_node.exe> [--service http://127.0.0.1:8787]

Without --service it starts `wrangler dev` from online-service/ (npm ci first) and stops it at the end."""
import argparse
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FULL, REJECTED, MISSING = '0x120cb', '0x86cb', '0x82cb'   # nn::ldn TooManyPlayers, ConnectRejected, ConnectNotFound
STATION, CONNECTED = 4, 5
failures = []


def check(condition, message):
    print(('PASS ' if condition else 'FAIL ') + message, flush=True)
    if not condition:
        failures.append(message)


class Node:
    def __init__(self, exe, name, profile, service, logs):
        self.name = name
        env = dict(os.environ, WONDER_ONLINE_SERVICE=service, WONDER_PROFILE_DIR=str(profile))
        self.log = open(logs / (name + '.log'), 'w', encoding='utf-8')
        self.process = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
                                        env=env, text=True, encoding='utf-8')
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        assert self.line(30) == 'ready', name + ' did not start'

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(line.rstrip('\n'))
        self.lines.put(None)

    def line(self, timeout=20):
        value = self.lines.get(timeout=timeout)
        if value is None:
            raise RuntimeError(self.name + ' exited')
        return value

    def do(self, command, timeout=30):
        self.process.stdin.write(command + '\n')
        self.process.stdin.flush()
        return self.line(timeout)

    def recv(self, ms):
        self.process.stdin.write('recv %d\n' % ms)
        self.process.stdin.flush()
        messages = []
        while (line := self.line(ms / 1000 + 20)) != 'end':
            _, source, text = line.split(' ', 2)
            messages.append((int(source), text))
        return messages

    def state(self):
        _, state, reason = self.do('state').split()
        return int(state), int(reason)

    def close(self):
        try:
            self.process.stdin.write('quit\n'); self.process.stdin.flush()
            self.process.wait(10)
        except Exception:
            self.process.kill()
        self.log.close()


def wait_state(node, want, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        state = node.state()
        if state[0] == want:
            return state
        time.sleep(0.25)
    return node.state()


def mesh_traffic(nodes, label):
    """Every node sends one unicast to every other node, by its in-game address, and one broadcast; each must
    get exactly the others', each from the sender's own address."""
    nodes = [(node, int(node.do('ip').split()[1])) for node, _ in nodes]
    for node, own in nodes:
        for _, other in nodes:
            if other != own:
                assert node.do('send %d u%d-%d' % (other, own, other)) == 'sent'
        assert node.do('send 255 b%d' % own) == 'sent'
    for node, own in nodes:
        got = sorted(node.recv(1500))
        expected = sorted([(other, 'u%d-%d' % (other, own)) for _, other in nodes if other != own] +
                          [(other, 'b%d' % other) for _, other in nodes if other != own])
        check(got == expected, '%s: .%d received each other player\'s unicast and broadcast once, from the right address (%s)'
              % (label, own, got if got != expected else len(got)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('node')
    parser.add_argument('--service')
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix='wonder-mesh-'))
    logs = work / 'logs'; logs.mkdir()
    service, wrangler = args.service, None
    if not service:
        service = 'http://127.0.0.1:8787'
        npx = shutil.which('npx.cmd') or shutil.which('npx')
        wrangler = subprocess.Popen([npx, 'wrangler', 'dev', '--ip', '127.0.0.1', '--port', '8787', '--var', 'PRIVATE_TEST:false',
                                     '--var', 'TURN_ENABLED:false', '--persist-to', str(work / 'state')],
                                    cwd=ROOT / 'online-service', stdout=open(logs / 'wrangler.log', 'w'), stderr=subprocess.STDOUT)
        for _ in range(120):
            try:
                if json.load(urllib.request.urlopen(service + '/health', timeout=2)).get('protocols') == [2, 3]:
                    break
            except Exception:
                time.sleep(0.5)
        else:
            raise RuntimeError('wrangler dev did not start')
    nodes = []

    def node(name, profile=None):
        n = Node(args.node, name, work / 'profiles' / (profile or name), service, logs)
        nodes.append(n)
        return n

    try:
        # A four-node room, as Local Wireless asks for; three stations fill it.
        host = node('host')
        check(host.do('host 4 -') == 'ok 0', 'host creates a four-node room')
        stations = []
        for i in range(1, 4):
            s = node('station%d' % i)
            listing = s.do('scan')
            check(listing.startswith('rooms ') and ('%d/4' % i) in listing, 'station %d sees the room with %d of 4 nodes (%s)' % (i, i, listing))
            check(s.do('join 0 -') == 'ok %d' % i, 'station %d joins as node %d' % (i, i))
            stations.append(s)
        everyone = [(host, 0)] + [(s, i + 1) for i, s in enumerate(stations)]
        for n, number in everyone:
            opened = n.do('wait 15', 40)
            check(opened == 'open %#x' % (0xf & ~(1 << number)), 'node %d has a channel to each other node (%s)' % (number, opened))
        for n, number in everyone:
            check(n.do('info') == 'info 4 4 0xf distinct', 'node %d sees 4 of 4 nodes with distinct addresses and MACs' % number)
        check(int(host.do('events').split()[1]) >= 3, 'host was signalled for the joins')
        mesh_traffic(everyone, 'full room')
        # A connected room should cost the service nothing while it plays: no polling, only socket pushes.
        # Each node counts the billable requests it makes (HTTP, socket upgrades, socket messages).
        count = lambda: sum(int(n.do('requests').split()[1]) for n, _ in everyone)
        before = count()
        time.sleep(10)
        quiet = count() - before
        check(quiet == 0, 'a connected four-PC room makes no service requests for 10 s (%d made)' % quiet)
        print('INFO requests to set up the four-PC room: %d' % before, flush=True)

        # The fifth PC gets the game's own "too many players".
        extra = node('station4')
        check('4/4' in extra.do('scan'), 'a fifth PC sees the room full')
        check(extra.do('join 0 -') == 'err ' + FULL, 'a fifth PC is refused with TooManyPlayers')

        # A guest leaves; its seat frees; another joins in its place and the mesh heals.
        leaving = stations[1]
        check(leaving.do('disconnect') == 'ok' and leaving.state() == (STATION, 1), 'node 2 leaves (DisconnectedByUser)')
        time.sleep(1.5)
        check(host.do('info') == 'info 3 4 0xb distinct', 'host sees node 2 gone')
        check(extra.do('scan').count('3/4') == 1 and extra.do('join 0 -') == 'ok 2', 'the waiting PC takes node 2')
        stations[1] = extra
        everyone = [(host, 0)] + [(s, i + 1) for i, s in enumerate(stations)]
        for n, number in everyone:
            n.do('wait 15', 40)
        mesh_traffic(everyone, 'after a replacement')
        # The guest that left can come back once there is room.
        check(stations[2].do('disconnect') == 'ok', 'node 3 leaves')
        time.sleep(1.5)
        check(leaving.do('scan').count('3/4') == 1 and leaving.do('join 0 -') == 'ok 3', 'the first leaver rejoins as node 3')
        stations[2] = leaving
        everyone = [(host, 0)] + [(s, i + 1) for i, s in enumerate(stations)]
        for n, number in everyone:
            n.do('wait 15', 40)
        mesh_traffic(everyone, 'after a rejoin')

        # A second room at the same time, with a PIN, isolated from the first.
        host_b = node('host-b')
        check(host_b.do('host 2 1234') == 'ok 0', 'a second host creates a two-node PIN room')
        copy = node('copy-of-host-b', profile='host-b')
        copy.do('scan')
        listing = copy.do('scan')
        check(listing.startswith('rooms 2'), 'both rooms are listed (%s)' % listing)
        room_b = 0 if listing.split()[2] == '1/2' else 1
        check(copy.do('join %d 1234' % room_b) == 'err ' + REJECTED, 'a copy of the host\'s profile cannot join its room')
        guest_b = node('guest-b')
        guest_b.do('scan')
        check(guest_b.do('join %d 9999' % room_b) == 'err ' + MISSING, 'a wrong PIN is refused')
        check(guest_b.do('join %d 1234' % room_b) == 'ok 1', 'the right PIN joins room B as node 1')
        guest_b.do('wait 1', 40); host_b.do('wait 2', 40)
        host_b.do('send 255 roomB')
        check(guest_b.recv(1000) == [(1, 'roomB')], 'room B carries its own traffic')
        check(all(not n.recv(300) for n, _ in everyone), 'room A hears nothing from room B')

        # The host removes one player; that player learns why.
        check(host.do('reject 3') == 'ok', 'host rejects node 3')
        check(wait_state(stations[2], STATION) == (STATION, 5), 'node 3 is back to scanning with reason Rejected')
        # The host closes the room to new players.
        check(host.do('policy 1') == 'ok', 'host stops accepting players')
        late = node('late')
        late.do('scan')
        listing = late.do('scan')
        index = [i for i, part in enumerate(listing.split()[2:]) if part.endswith('/4')][0]
        check(late.do('join %d -' % index) == 'err ' + REJECTED, 'a closed room refuses a new player with ConnectRejected')

        # The host leaves: everyone in the room loses it, with reason DestroyedByUser.
        for s, _ in [(stations[0], 1), (stations[1], 2)]:
            s.do('info')   # The last NetworkInfo each read: the game's list of who to reconnect with.
        old_addresses = [int(s.do('ip').split()[1]) for s in (stations[0], stations[1])]
        check(host.do('destroy') == 'ok', 'host destroys the room')
        for s, number in [(stations[0], 1), (stations[1], 2)]:
            check(wait_state(s, STATION) == (STATION, 3), 'node %d loses the room with reason DestroyedByUser' % number)
        check(host_b.do('info') == 'info 2 2 0x3 distinct', 'room B is unaffected')

        # The game's host migration: a former member re-hosts privately, accepting only the previous members'
        # MACs; another reconnects by the SecurityParameter alone, without scanning. An outsider is refused.
        reply = stations[0].do('hostprivate 8')
        check(reply.startswith('ok '), 'node 1 re-hosts privately with a whitelist of the old members (%s)' % reply[:20])
        parameter = reply.split()[1] if reply.startswith('ok ') else '00' * 32
        check(stations[1].do('joinprivate ' + parameter) == 'ok 1', 'node 2 reconnects to the new host by its MAC, without scanning')
        new_addresses = [int(s.do('ip').split()[1]) for s in (stations[0], stations[1])]
        check(new_addresses == old_addresses, 'both keep the in-game addresses they had in the old room (%s, before %s)' % (new_addresses, old_addresses))
        outsider = node('outsider')
        check(outsider.do('joinprivate ' + parameter) == 'err ' + REJECTED, 'a player who was not in the old room is refused')
        stations[0].do('wait 2', 40); stations[1].do('wait 1', 40)
        mesh_traffic([(stations[0], 0), (stations[1], 1)], 'after host migration')
    finally:
        for n in nodes:
            n.close()
        if wrangler:
            wrangler.terminate()
            try:
                wrangler.wait(10)
            except subprocess.TimeoutExpired:
                wrangler.kill()
        print('Logs:', logs, flush=True)
    print('%d failure(s)' % len(failures))
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
