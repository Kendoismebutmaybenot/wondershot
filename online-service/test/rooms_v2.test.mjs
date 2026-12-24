import { env } from 'cloudflare:workers';
import { describe, expect, it } from 'vitest';
import worker, { WonderRoomV2 } from '../worker.mjs';
import { INFO_SIZE, REASON, mergeInfo } from '../rooms_v2.mjs';

const ADMISSION = 'ab'.repeat(32);
let identities = 0;
const identity = () => (++identities).toString(16).padStart(64, '0');
const call = (path, token, value, method = value === undefined ? 'GET' : 'POST') => worker.fetch(new Request('https://test' + path, {
  method, headers: { Authorization: `Bearer ${token || ''}`, 'Content-Type': 'application/json' },
  body: value === undefined ? undefined : JSON.stringify(value)
}), env);
const hex = bytes => [...bytes].map(x => x.toString(16).padStart(2, '0')).join('');
const bytes = text => Uint8Array.from(text.match(/../g), x => parseInt(x, 16));

// The NetworkInfo a host's game would publish: its own node, room metadata and an advertisement.
function hostInfo({ version = 7, policy = 0, name = 'Hosting player', advert = 'Wonder' } = {}) {
  const info = new Uint8Array(INFO_SIZE);
  info.set([42, 0, 0, 0, 0, 0, 0, 0], 0);
  info[0x62] = policy;
  info.set(new TextEncoder().encode(name), 0x74);
  new DataView(info.buffer).setInt16(0x96, version, true);
  info.fill(0x5a, 0xa8, 0x268); // A host cannot write station nodes; the service replaces these.
  info[0x26a] = advert.length; info.set(new TextEncoder().encode(advert), 0x26c);
  return hex(info);
}
async function room(capacity = 4, info = {}) {
  const host = await (await call('/v2/rooms', '', { admission: ADMISSION, identity: identity(), capacity })).json();
  const root = `/v2/rooms/${host.code}`;
  expect((await call(root + '/info', host.token, { info: hostInfo(info) })).status).toBe(200);
  return { host, root };
}
const join = (root, extra = {}) => call(root + '/join', '', { admission: ADMISSION, identity: identity(), name: 'Station', version: 7, ...extra });
// Signals carry their sequence id (a client's cursor); the tests compare the rest.
const poll = async (root, token, after = 0) => {
  const state = await (await call(`${root}/poll?after=${after}`, token)).json();
  state.signals = state.signals?.map(({id, ...rest}) => { expect(id).toBeGreaterThan(after); return rest; });
  return state;
};

describe('protocol 3 rooms', () => {
  it('admits stations up to the game-declared capacity and refuses the next one', async () => {
    const { host, root } = await room(4);
    expect(host.node).toBe(0);
    const nodes = [];
    for (let i = 0; i < 3; ++i) nodes.push((await (await join(root, { name: `Player ${i + 2}` })).json()).node);
    expect(nodes).toEqual([1, 2, 3]);
    const full = await join(root);
    expect(full.status).toBe(409);
    expect((await full.json()).reason).toBe('full');
    const state = await poll(root, host.token);
    const info = bytes(state.info);
    expect(info[0x66]).toBe(4); expect(info[0x67]).toBe(4);
    expect(state.members.map(m => m.node)).toEqual([0, 1, 2, 3]);
    expect(new Set(state.members.map(m => m.actor)).size).toBe(4);
    for (let node = 1; node < 4; ++node) {
      const at = 0x68 + node * 0x40;
      expect(new DataView(info.buffer).getUint32(at, true)).toBe(0xa9fe7201 + node);
      expect(info[at + 10]).toBe(node); expect(info[at + 11]).toBe(1);
      expect(new TextDecoder().decode(info.subarray(at + 12, at + 20))).toBe(`Player ${node + 1}`);
      expect(new DataView(info.buffer).getInt16(at + 0x2e, true)).toBe(7);
    }
    // Nodes past the capacity stay empty even though the host's bytes filled them.
    expect(info.subarray(0x68 + 4 * 0x40, 0x268).every(x => x === 0)).toBe(true);
  });
  it('supports eight-node rooms and rejects capacities nn::ldn cannot express', async () => {
    const { root } = await room(8);
    for (let i = 1; i < 8; ++i) expect((await (await join(root)).json()).node).toBe(i);
    expect((await join(root)).status).toBe(409);
    for (const capacity of [1, 9, 'x', undefined])
      expect((await call('/v2/rooms', '', { admission: ADMISSION, identity: identity(), capacity })).status).toBe(400);
  });
  it('keeps one seat per persistent identity, including the host', async () => {
    const hostIdentity = identity();
    const host = await (await call('/v2/rooms', '', { admission: ADMISSION, identity: hostIdentity, capacity: 4 })).json();
    const root = `/v2/rooms/${host.code}`;
    await call(root + '/info', host.token, { info: hostInfo() });
    expect((await (await join(root, { identity: hostIdentity })).json()).reason).toBe('duplicate');
    const station = identity();
    expect((await join(root, { identity: station })).status).toBe(200);
    expect((await (await join(root, { identity: station })).json()).reason).toBe('duplicate');
    expect((await join(root, { identity: 'not-hex' })).status).toBe(400);
  });
  it('waits for the host network info and enforces the game version', async () => {
    const host = await (await call('/v2/rooms', '', { admission: ADMISSION, identity: identity(), capacity: 4 })).json();
    const root = `/v2/rooms/${host.code}`;
    expect((await (await join(root)).json()).reason).toBe('missing');
    await call(root + '/info', host.token, { info: hostInfo({ version: 7 }) });
    expect((await (await join(root, { version: 6 })).json()).reason).toBe('older');
    expect((await (await join(root, { version: 8 })).json()).reason).toBe('newer');
    expect((await join(root, { version: 7 })).status).toBe(200);
  });
  it('limits wrong passwords to six a minute without limiting right ones', async () => {
    const { root } = await room(8);
    for (let i = 0; i < 7; ++i) expect((await join(root)).status).toBe(200); // Joins with the right password never count.
    const wrong = { admission: 'cd'.repeat(32) };
    const second = await room(4);
    for (let i = 0; i < 6; ++i) expect((await join(second.root, wrong)).status).toBe(403);
    expect((await join(second.root, wrong)).status).toBe(429);
    expect((await join(second.root)).status).toBe(429); // Guessing stops until the minute is over.
  });
  it('rejects a wrong admission proof without consuming a seat', async () => {
    const { root } = await room(2);
    expect((await join(root, { admission: 'cd'.repeat(32) })).status).toBe(403);
    expect((await join(root)).status).toBe(200);
  });
  it('frees a leaving station seat and gives a rejoin a new pairing epoch', async () => {
    const { host, root } = await room(3);
    const first = await (await join(root)).json();
    const second = await (await join(root)).json();
    const before = (await poll(root, host.token)).members.find(m => m.node === first.node).epoch;
    expect((await call(root + '/leave', first.token, {})).status).toBe(200);
    const gone = await call(root + '/poll', first.token);
    expect(gone.status).toBe(410); expect((await gone.json()).reason).toBe(REASON.user);
    let state = await poll(root, second.token);
    expect(state.members.map(m => m.node)).toEqual([0, second.node]);
    expect(bytes(state.info)[0x67]).toBe(2);
    expect(bytes(state.info).subarray(0x68 + first.node * 0x40, 0x68 + (first.node + 1) * 0x40).every(x => !x)).toBe(true);
    const again = await (await join(root)).json();
    expect(again.node).toBe(first.node); expect(again.token).not.toBe(first.token);
    state = await poll(root, host.token);
    expect(state.members.find(m => m.node === again.node).epoch).toBeGreaterThan(before);
  });
  it('lets the host reject one station and tells that station why', async () => {
    const { host, root } = await room(4);
    const a = await (await join(root)).json(), b = await (await join(root)).json();
    expect((await call(root + '/reject', a.token, { node: b.node })).status).toBe(403);
    expect((await call(root + '/reject', host.token, { node: b.node })).status).toBe(200);
    const rejected = await call(root + '/poll', b.token);
    expect(rejected.status).toBe(410); expect((await rejected.json()).reason).toBe(REASON.rejected);
    expect((await call(root + '/poll', a.token)).status).toBe(200);
  });
  it('closes the room for every station when the host leaves', async () => {
    const { host, root } = await room(4);
    const a = await (await join(root)).json();
    expect((await call(root + '/leave', host.token, {})).status).toBe(200);
    const closed = await call(root + '/poll', a.token);
    expect(closed.status).toBe(404); expect((await closed.json()).reason).toBe(REASON.destroyed);
    expect((await (await call('/v2/rooms')).json()).rooms.some(r => r.code === host.code)).toBe(false);
  });
  it('lists the room with its player count but never a station name', async () => {
    const { host, root } = await room(4);
    await join(root, { name: 'Secret station name' });
    const listed = (await (await call('/v2/rooms')).json()).rooms.find(r => r.code === host.code);
    const info = bytes(listed.info);
    expect(info[0x66]).toBe(4); expect(info[0x67]).toBe(2);
    expect(listed.info).not.toContain(hex(new TextEncoder().encode('Secret')));
    expect(info.subarray(0xa8, 0x268).every(x => !x)).toBe(true);
    expect(new TextDecoder().decode(info.subarray(0x26c, 0x272))).toBe('Wonder');
    // Version 2 clients see only their own protocol's rooms, and the reverse.
    expect((await (await call('/rooms')).json()).rooms.some(r => r.code === host.code)).toBe(false);
  });
  it('relays mesh signaling only to its target and only for the current pairing', async () => {
    const { host, root } = await room(4);
    const a = await (await join(root)).json(), b = await (await join(root)).json();
    const state = await poll(root, a.token);
    const epoch = n => state.members.find(m => m.node === n).epoch;
    const pair = `${epoch(a.node)}.${epoch(b.node)}`;
    const offer = { to: b.node, pair, attempt: 0, type: 'description', kind: 'offer', sdp: 'v=0 test' };
    expect((await call(root + '/signals', a.token, { signals: [offer, { to: b.node, pair, attempt: 0, type: 'candidate', candidate: 'c', mid: '0' }] })).status).toBe(200);
    // The higher node answers; it may not offer. One offer per attempt.
    expect((await call(root + '/signals', b.token, { signals: [{ ...offer, to: a.node }] })).status).toBe(400);
    expect((await call(root + '/signals', a.token, { signals: [{ ...offer, to: a.node }] })).status).toBe(400);
    expect((await call(root + '/signals', a.token, { signals: [offer] })).status).toBe(400);
    expect((await call(root + '/signals', a.token, { signals: [{ ...offer, attempt: 8 }] })).status).toBe(400);
    const received = await poll(root, b.token);
    expect(received.signals).toEqual([
      { from: a.node, pair, attempt: 0, type: 'description', kind: 'offer', sdp: 'v=0 test' },
      { from: a.node, pair, attempt: 0, type: 'candidate', candidate: 'c', mid: '0' }]);
    expect((await poll(root, host.token)).signals).toEqual([]);
    expect((await poll(root, b.token, received.cursor)).signals).toEqual([]);
    // A rebuilt connection's attempt replaces the failed one's signals.
    expect((await call(root + '/signals', a.token, { signals: [{ ...offer, attempt: 1, sdp: 'v=0 retry' }] })).status).toBe(200);
    expect((await poll(root, b.token)).signals).toEqual([{ from: a.node, pair, attempt: 1, type: 'description', kind: 'offer', sdp: 'v=0 retry' }]);
    // After b rejoins, a's old pairing is stale and its signals are dropped.
    await call(root + '/leave', b.token, {});
    const c = await (await join(root)).json();
    expect((await (await call(root + '/signals', a.token, { signals: [{ ...offer, to: c.node }] })).json()).accepted).toBe(0);
    expect((await poll(root, c.token)).signals).toEqual([]);
  });
  it('never shows a member address to the room list or to anyone outside the room', async () => {
    const { host, root } = await room(4);
    const a = await (await join(root)).json();
    const state = await poll(root, a.token);
    const pair = `${state.members[0].epoch}.${state.members[1].epoch}`;
    const candidate = 'candidate:1 1 UDP 2122252543 203.0.113.77 50000 typ host';
    await call(root + '/signals', host.token, { signals: [{ to: a.node, pair, attempt: 0, type: 'candidate', candidate, mid: '0' }] });
    const everything = JSON.stringify(await (await call('/v2/rooms')).json()) + JSON.stringify(await (await call('/rooms')).json());
    expect(everything).not.toContain('203.0.113.77');
    expect(everything).not.toContain(hex(new TextEncoder().encode('203.0.113.77')));
    // A non-member, even one holding another room's valid token, gets nothing.
    const other = await room(2);
    const outsider = await call(root + '/poll', other.host.token);
    expect(outsider.status).toBe(403);
    expect(await outsider.text()).not.toContain('203.0.113.77');
    // Only the member the signal was addressed to receives it.
    expect(JSON.stringify((await poll(root, a.token)).signals)).toContain('203.0.113.77');
  });
  it('isolates rooms from each other', async () => {
    const one = await room(4), two = await room(4);
    const a = await (await join(one.root)).json();
    expect((await call(two.root + '/poll', a.token)).status).toBe(403);
    expect((await call(two.root + '/reject', one.host.token, { node: 1 })).status).toBe(403);
    const b = await (await join(two.root)).json();
    expect(a.node).toBe(1); expect(b.node).toBe(1);
    expect((await poll(two.root, b.token)).members.length).toBe(2);
  });
  it('follows the host station accept policy', async () => {
    const { host, root } = await room(4, { policy: 1 });
    expect((await (await join(root)).json()).reason).toBe('closed');
    await call(root + '/info', host.token, { info: hostInfo({ policy: 0 }) });
    expect((await join(root)).status).toBe(200);
  });
  it('removes a silent station and keeps the host', async () => {
    const storage = new Map();
    const context = { blockConcurrencyWhile: fn => fn(), storage: { get: async k => storage.get(k), put: async (k, v) => storage.set(k, v), setAlarm: async () => {}, deleteAll: async () => storage.clear() } };
    const directory = { getByName: () => ({ fetch: async () => Response.json({ ok: true }) }) };
    const durable = new WonderRoomV2(context, { ...env, DIRECTORY: directory });
    await durable.ready;
    const created = await (await durable.fetch(new Request('https://room/create', { method: 'POST', body: JSON.stringify({ code: 'ab'.repeat(16), admission: ADMISSION, identity: identity(), capacity: 4 }) }))).json();
    await durable.fetch(new Request('https://room/info', { method: 'POST', headers: { Authorization: `Bearer ${created.token}` }, body: JSON.stringify({ info: hostInfo() }) }));
    const station = await (await durable.fetch(new Request('https://room/join', { method: 'POST', body: JSON.stringify({ admission: ADMISSION, identity: identity(), version: 7 }) }))).json();
    durable.room.members[station.node].seen = Date.now() - 31000;
    await durable.alarm();
    expect(durable.room.members[station.node]).toBe(null);
    expect(durable.room.departed[station.token].reason).toBe(REASON.lost);
    durable.room.members[0].seen = Date.now() - 61000;
    await durable.alarm();
    expect(durable.room).toBe(null); expect(storage.size).toBe(0);
  });
  it('gives a dropped host its grace period even while its closing socket is still listed', async () => {
    let alarm = 0; const sockets = [];
    const ctx = { storage: { get: async () => undefined, put: async () => {}, deleteAll: async () => {}, setAlarm: async at => { alarm = at; } },
      blockConcurrencyWhile: f => f(), getWebSockets: () => sockets, acceptWebSocket() {} };
    const durable = new WonderRoomV2(ctx, {});
    const created = await (await durable.fetch(new Request('https://room/create', { method: 'POST', body: JSON.stringify({ code: 'c'.repeat(32), admission: ADMISSION, identity: identity(), capacity: 4 }) }))).json();
    const socket = { deserializeAttachment: () => ({ node: 0, token: created.token }), send() {}, close() {} };
    sockets.push(socket);
    await durable.schedule(); expect(alarm).toBe(durable.room.expires);
    await durable.webSocketClose(socket); expect(alarm).toBeLessThanOrEqual(Date.now() + 61000);
  });
  it('validates host network info before storing it', () => {
    const roomState = { capacity: 2, members: [{ actor: 5 }, null, null, null, null, null, null, null] };
    const broken = bytes(hostInfo()); broken[0x26a] = 0xff; broken[0x26b] = 0xff;
    expect(() => mergeInfo(hex(broken), roomState)).toThrow();
    expect(() => mergeInfo('00', roomState)).toThrow();
  });
  it('gates protocol 3 discovery, creation and admission in a private test', async () => {
    const privateEnv = { ...env, PRIVATE_TEST: 'true', TEST_ACCESS_KEY: 'test-only-key' };
    const { host } = await room(2);
    for (const [path, method] of [['/v2/rooms', 'GET'], ['/v2/rooms', 'POST'], [`/v2/rooms/${host.code}/join`, 'POST']]) {
      const response = await worker.fetch(new Request('https://test' + path, { method, body: method === 'POST' ? '{}' : undefined }), privateEnv);
      expect(response.status).toBe(403);
      expect(await response.text()).not.toContain(host.token);
    }
  });
});

// A member's room socket: messages arrive in a queue the test reads in order.
async function socket(root, token, after = 0) {
  const response = await worker.fetch(new Request(`https://test${root}/socket?after=${after}`, {
    headers: { Authorization: `Bearer ${token}`, Upgrade: 'websocket' } }), env);
  expect(response.status).toBe(101);
  const ws = response.webSocket, inbox = [], waiting = [];
  ws.accept();
  ws.addEventListener('message', event => { const m = JSON.parse(event.data); waiting.length ? waiting.shift()(m) : inbox.push(m); });
  ws.addEventListener('close', () => { const m = { type: 'closed' }; waiting.length ? waiting.shift()(m) : inbox.push(m); });
  const next = () => inbox.length ? Promise.resolve(inbox.shift()) :
    Promise.race([new Promise(resolve => waiting.push(resolve)), new Promise((_, fail) => setTimeout(() => fail(new Error('No message')), 3000))]);
  return { ws, next };
}

describe('protocol 3 room sockets', () => {
  it('pushes joins, leaves and the room state to every connected member', async () => {
    const { host, root } = await room(4);
    const hostSocket = await socket(root, host.token);
    const first = await hostSocket.next();
    expect(first.type).toBe('state'); expect(first.members.map(m => m.node)).toEqual([0]);
    const a = await (await join(root, { name: 'Socket player' })).json();
    const pushed = await hostSocket.next();
    expect(pushed.type).toBe('state'); expect(pushed.members.map(m => m.node)).toEqual([0, a.node]);
    expect(bytes(pushed.info)[0x67]).toBe(2);
    const stationSocket = await socket(root, a.token);
    expect((await stationSocket.next()).members.length).toBe(2);
    await call(root + '/leave', a.token, {});
    expect(await stationSocket.next()).toEqual({ type: 'gone', reason: REASON.user });
    expect((await hostSocket.next()).members.map(m => m.node)).toEqual([0]);
  });
  it('carries signals both ways over sockets, only to the target member', async () => {
    const { host, root } = await room(4);
    const a = await (await join(root)).json(), b = await (await join(root)).json();
    const sa = await socket(root, a.token), sb = await socket(root, b.token), sh = await socket(root, host.token);
    const state = await sa.next(); await sb.next(); await sh.next();
    const epoch = n => state.members.find(m => m.node === n).epoch;
    const pair = `${epoch(a.node)}.${epoch(b.node)}`;
    sa.ws.send(JSON.stringify({ type: 'signals', signals: [{ to: b.node, pair, attempt: 0, type: 'description', kind: 'offer', sdp: 'v=0 socket' }] }));
    const delivered = await sb.next();
    expect(delivered.type).toBe('signals');
    expect(delivered.signals).toEqual([{ id: expect.any(Number), from: a.node, pair, attempt: 0, type: 'description', kind: 'offer', sdp: 'v=0 socket' }]);
    // A refused signal is reported to its sender only.
    sb.ws.send(JSON.stringify({ type: 'signals', signals: [{ to: a.node, pair, attempt: 0, type: 'description', kind: 'offer', sdp: 'x' }] }));
    expect(await sb.next()).toEqual({ type: 'error', status: 400 });
    sb.ws.send('not json');
    expect(await sb.next()).toEqual({ type: 'error', status: 400 });
    // A reconnect after a drop picks up the signals it missed, from its cursor.
    const again = await socket(root, b.token, 0);
    const resumed = await again.next();
    expect(resumed.signals.map(s => s.sdp)).toEqual(['v=0 socket']);
    expect((await (await socket(root, b.token, resumed.cursor)).next()).signals).toEqual([]);
  });
  it('tells a removed member why and closes its socket', async () => {
    const { host, root } = await room(4);
    const a = await (await join(root)).json();
    const sa = await socket(root, a.token);
    await sa.next();
    await call(root + '/reject', host.token, { node: a.node });
    expect(await sa.next()).toEqual({ type: 'gone', reason: REASON.rejected });
    expect((await sa.next()).type).toBe('closed');
    const refused = await worker.fetch(new Request(`https://test${root}/socket`, { headers: { Authorization: `Bearer ${a.token}`, Upgrade: 'websocket' } }), env);
    expect(refused.status).toBe(410);
  });
  it('keeps a hibernating room listed without refreshing it', async () => {
    const { host } = await room(4);
    const directory = env.DIRECTORY.getByName('wonder-sw2-public-v2');
    const listed = async () => (await (await directory.fetch(new Request('https://directory/list'))).json()).rooms.some(r => r.code === host.code);
    expect(await listed()).toBe(true);
    // A protocol 2 entry without a lifetime still expires after 30 seconds of silence.
    const code = 'ef'.repeat(16);
    await directory.fetch(new Request('https://directory/publish', { method: 'POST', body: JSON.stringify({ code, info: '00'.repeat(INFO_SIZE) }) }));
    expect((await (await directory.fetch(new Request('https://directory/list'))).json()).rooms.some(r => r.code === code)).toBe(true);
  });
});
