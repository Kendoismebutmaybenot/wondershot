// Protocol 3: one host and up to seven stations, as many nodes as the game's own NetworkConfig asks for
// (nn::ldn allows at most eight). The service owns membership: it assigns node slots, writes each station's
// node entry and merges only the host's own fields into the shared NetworkInfo. Every pair of members
// connects directly (a WebRTC mesh), as nodes on a real Local Wireless network do; the service only relays
// signaling addressed from one authenticated member to another.
//
// Each member keeps one hibernating WebSocket to its room: the room pushes member, NetworkInfo and signaling
// changes as they happen, and sleeps (billing nothing for duration) in between. Gameplay never passes through
// here. A member whose socket drops keeps its seat for a grace period, so a reconnect is seamless; HTTP
// polling remains for a network that blocks WebSockets.
export const MAX_NODES = 8;
export const INFO_SIZE = 0x480;
const NODE = 0x68, NODE_SIZE = 0x40, AD_SIZE = 0x26a, AD_MAX = 384;
const TTL = 6 * 60 * 60 * 1000;
const STATION_TIMEOUT = 30000, HOST_TIMEOUT = 60000, DEPARTED_KEEP = 120000;
const SIGNALS_PER_DIRECTION = 64, SIGNALS_TOTAL = 512;
// nn::ldn::DisconnectReason values a station reads after losing its room.
export const REASON = { user: 1, destroyed: 3, rejected: 5, lost: 6 };

const json = (value, status = 200) => Response.json(value, { status, headers: { 'Cache-Control': 'no-store' } });
const randomToken = () => [...crypto.getRandomValues(new Uint8Array(16))].map(x => x.toString(16).padStart(2, '0')).join('');
const encode = bytes => [...bytes].map(x => x.toString(16).padStart(2, '0')).join('');
const decode = hex => Uint8Array.from(hex.match(/../g) || [], x => parseInt(x, 16));
const hash = async text => encode(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))));
const HEX64 = /^[a-f0-9]{64}$/;

export async function body(request, limit = 20000) {
  // Enforce the limit while reading, including chunked requests with no Content-Length.
  const reader = request.body?.getReader();
  if (!reader) throw new Error('Missing request body');
  const chunks = []; let size = 0;
  try {
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > limit) { await reader.cancel(); throw new Error('Request too large'); }
      chunks.push(value);
    }
  } finally { reader.releaseLock(); }
  const bytes = new Uint8Array(size); let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
  const result = JSON.parse(new TextDecoder('utf-8', {fatal:true}).decode(bytes));
  if (!result || typeof result !== 'object' || Array.isArray(result)) throw new Error('Expected an object');
  return result;
}

// The public room list carries network/session identifiers, the host's node and the game's advertisement only:
// never a station's name, unused nodes or padding.
export function advertisement(infoHex) {
  const input = decode(infoHex), out = new Uint8Array(INFO_SIZE);
  for (const [start, end] of [[0,0x48],[0x48,0x4c],[0x50,0x62],[0x66,0x98],[0x478,0x480]]) out.set(input.subarray(start, end), start);
  const length = input[AD_SIZE] | input[AD_SIZE + 1] << 8;
  if (length > AD_MAX) throw new Error('Invalid advertisement length');
  out[AD_SIZE] = input[AD_SIZE]; out[AD_SIZE + 1] = input[AD_SIZE + 1];
  out.set(input.subarray(AD_SIZE + 2, AD_SIZE + 2 + length), AD_SIZE + 2);
  return encode(out);
}

export function cleanName(text) {
  return typeof text === 'string' && /^[\x20-\x7e]{1,32}$/.test(text) && text.trim() ? text : 'Player';
}

// A node's 6-byte MAC: locally administered, then the member's public actor id.
export function nodeMac(actor) {
  return [2, actor & 255, actor >>> 8 & 255, actor >>> 16 & 255, actor >>> 24 & 255, 0];
}
// In-game addresses are 169.254.114.1-254. A slot in the node table and an address are separate things,
// as on a real network: normally the host is .1 and stations follow in join order, but when the game
// re-hosts after its host left, it pins each returning player's MAC to the address it had before
// (CreateNetworkPrivate's AddressEntry list), and the game knows its players by those addresses.
export const BASE_IP = 0xa9fe7201;
const validIp = ip => Number.isInteger(ip) && ip >= BASE_IP && ip < BASE_IP + 254;

// Writes the members the service knows into the host's NetworkInfo. The host may change its own node and the
// network's fields; station nodes, the node count and the capacity are the service's.
export function mergeInfo(hostInfo, room) {
  const info = decode(hostInfo);
  if (info.length !== INFO_SIZE) throw new Error('Invalid network info');
  const length = info[AD_SIZE] | info[AD_SIZE + 1] << 8;
  if (length > AD_MAX) throw new Error('Invalid advertisement length');
  info[0x66] = room.capacity;
  let count = 0;
  for (let node = 0; node < MAX_NODES; ++node) {
    const offset = NODE + node * NODE_SIZE, member = room.members[node];
    if (node === 0) {
      if (!member) throw new Error('Room has no host');
      const view = new DataView(info.buffer, offset);
      view.setUint32(0, member.ip ?? BASE_IP, true);
      info.set(nodeMac(member.actor), offset + 4);
      info[offset + 10] = 0; info[offset + 11] = 1;
      ++count; continue;
    }
    info.fill(0, offset, offset + NODE_SIZE);
    if (!member) continue;
    const view = new DataView(info.buffer, offset);
    view.setUint32(0, member.ip ?? BASE_IP + node, true);
    info.set(nodeMac(member.actor), offset + 4);
    info[offset + 10] = node; info[offset + 11] = 1;
    info.set(new TextEncoder().encode(member.name), offset + 12);
    view.setInt16(0x2e, member.version, true);
    ++count;
  }
  info[0x67] = count;
  return encode(info);
}

const pairKey = (a, b) => a < b ? `${a}-${b}` : `${b}-${a}`;

export class WonderRoomV2 {
  constructor(ctx, env) {
    this.ctx = ctx; this.env = env; this.ice = {};
    this.ready = ctx.blockConcurrencyWhile(async () => { this.room = await ctx.storage.get('room') || null; });
  }
  async save() { await this.ctx.storage.put('room', this.room); }
  memberFor(token) { return this.room.members.findIndex(m => m && m.token === token); }
  // A pair's epoch: both members' join epochs, lower node first. A member leaving or rejoining changes it,
  // which invalidates that pair's old signaling and makes both ends build a fresh connection.
  pairEpoch(a, b) {
    const [low, high] = a < b ? [a, b] : [b, a];
    return `${this.room.members[low].epoch}.${this.room.members[high].epoch}`;
  }
  // The directory keeps a room's entry until the room replaces or removes it (or the room's lifetime ends),
  // so a quiet, hibernating room stays listed without waking to refresh it.
  async publish() {
    if (!this.env.DIRECTORY || !this.room) return;
    const directory = this.env.DIRECTORY.getByName(this.room.public ? 'wonder-sw2-public-v2' : 'wonder-sw2-private-v2');
    const live = this.room.info && !this.room.closed;
    await directory.fetch(new Request('https://directory/publish', { method: 'POST', body: JSON.stringify({
      code: this.room.code, info: live ? advertisement(this.room.info) : null, expires: this.room.expires
    }) }));
  }
  socketsFor(node) { return this.ctx.getWebSockets ? this.ctx.getWebSockets('node' + node) : []; }
  sendTo(node, message) {
    const text = JSON.stringify(message);
    for (const socket of this.socketsFor(node)) { try { socket.send(text); } catch { /* A closing socket. */ } }
  }
  snapshot(node, after) {
    return { node, capacity: this.room.capacity, rev: this.room.rev, info: this.room.info,
      members: this.room.members.map((m, i) => m && { node: i, epoch: m.epoch, actor: m.actor, ip: m.ip }).filter(Boolean),
      cursor: this.room.sequence,
      signals: after === null ? [] : this.room.signals.filter(s => s.to === node && s.id > after)
        .map(({id, from, pair, data}) => ({id, from, pair, ...data})) };
  }
  // Saves a change, then tells the directory and every connected member.
  async commit() {
    await this.save();
    await this.publish();
    for (let node = 0; node < MAX_NODES; ++node)
      if (this.room.members[node]) this.sendTo(node, { type: 'state', ...this.snapshot(node, null) });
  }
  // Alarms run only when something waits on time: a dropped socket's grace period, a member on HTTP polling,
  // or the room's end. A room whose members all hold sockets sleeps until it expires.
  // `closing` is a socket whose close is being handled: getWebSockets may still list it, but its member has dropped.
  async schedule(closing = null) {
    if (!this.room) return;
    const now = Date.now();
    let next = this.room.expires;
    for (let node = 0; node < MAX_NODES; ++node) {
      const member = this.room.members[node];
      if (member && !this.socketsFor(node).some(s => s !== closing)) next = Math.min(next, member.seen + (node ? STATION_TIMEOUT : HOST_TIMEOUT) + 1000);
    }
    await this.ctx.storage.setAlarm(Math.max(next, now + 1000));
  }
  async refreshInfo() {
    if (this.room.hostInfo && this.room.members[0]) this.room.info = mergeInfo(this.room.hostInfo, this.room);
    ++this.room.rev;
  }
  async remove(node, reason) {
    const member = this.room.members[node];
    if (!member) return;
    const now = Date.now();
    for (const [token, entry] of Object.entries(this.room.departed)) if (entry.until < now) delete this.room.departed[token];
    this.room.departed[member.token] = { reason, until: now + DEPARTED_KEEP };
    for (const socket of this.socketsFor(node)) {
      try { socket.send(JSON.stringify({ type: 'gone', reason })); socket.close(1000, 'Left the room'); } catch { /* Already closed. */ }
    }
    this.room.members[node] = null;
    delete this.ice[node];
    this.room.signals = this.room.signals.filter(s => s.from !== node && s.to !== node);
    await this.refreshInfo();
  }
  async close(reason) {
    for (let node = 0; node < MAX_NODES; ++node) await this.remove(node, reason);
    this.room.closed = true;
    try { await this.publish(); } catch { /* Directory entries also expire independently. */ }
    await this.ctx.storage.deleteAll(); this.room = null; this.ice = {};
  }
  async fetch(request) {
    await this.ready;
    const url = new URL(request.url), action = url.pathname.split('/').pop();
    try {
      if (action === 'create' && request.method === 'POST') {
        if (this.room) return json({ error: 'Room already exists' }, 409);
        const initial = await body(request, 1000);
        if (!HEX64.test(initial.admission || '') || !HEX64.test(initial.identity || '')) return json({error:'Missing admission proof or identity'},400);
        const capacity = Number(initial.capacity);
        if (!Number.isInteger(capacity) || capacity < 2 || capacity > MAX_NODES) return json({error:'Invalid capacity'},400);
        const salt = randomToken();
        this.room = { code: initial.code, salt, admission: await hash(salt + initial.admission), capacity,
          public: this.env.PRIVATE_TEST === 'false', expires: Date.now() + TTL, rev: 1, sequence: 0,
          members: new Array(MAX_NODES).fill(null), epochs: new Array(MAX_NODES).fill(0), signals: [], departed: {},
          hostInfo: null, info: null, filters: [] };
        const host = await this.admit(0, initial.identity, 'Host', 0);
        await this.save(); await this.schedule();
        return json({ token: host.token, node: 0, actor: host.actor, capacity });
      }
      if (!this.room || this.room.closed || Date.now() >= this.room.expires) return json({ error: 'Room closed', reason: REASON.destroyed }, 404);
      if (action === 'join' && request.method === 'POST') return this.join(await body(request, 1000));

      const bearer = (request.headers.get('Authorization') || '').replace(/^Bearer /, '');
      const node = bearer ? this.memberFor(bearer) : -1;
      if (node < 0) {
        const departed = this.room.departed[bearer];
        if (departed) return json({ error: 'No longer in the room', reason: departed.reason }, 410);
        return json({ error: 'Unauthorized' }, 403);
      }
      const member = this.room.members[node];
      member.seen = Date.now();
      if (Date.now() - (this.lastHeartbeatSave || 0) > 10000) { this.lastHeartbeatSave = Date.now(); await this.save(); }

      if (action === 'ice' && request.method === 'GET') return this.iceServers(node);
      if (action === 'poll' && request.method === 'GET') {
        const after = Number(url.searchParams.get('after') || 0);
        if (!this.socketsFor(node).length) await this.schedule(); // A polling member is watched by the alarm.
        return json(this.snapshot(node, after));
      }
      if (action === 'socket' && request.method === 'GET') {
        if (request.headers.get('Upgrade') !== 'websocket') return json({ error: 'Expected a WebSocket upgrade' }, 426);
        // One socket per member: a reconnect replaces the old one.
        for (const old of this.socketsFor(node)) { try { old.close(1000, 'Replaced'); } catch { /* Already closed. */ } }
        const [client, server] = Object.values(new WebSocketPair());
        this.ctx.acceptWebSocket(server, ['node' + node]);
        server.serializeAttachment({ node, token: member.token });
        server.send(JSON.stringify({ type: 'state', ...this.snapshot(node, Number(url.searchParams.get('after') || 0)) }));
        await this.save(); await this.schedule();
        return new Response(null, { status: 101, webSocket: client });
      }
      if (action === 'signals' && request.method === 'POST') return this.signal(node, await body(request, 64000));
      if (action === 'info' && request.method === 'POST') {
        if (node !== 0) return json({ error: 'Only the host updates the room' }, 403);
        const data = await body(request, 8000);
        if (typeof data.info !== 'string' || !/^[a-f0-9]+$/.test(data.info) || data.info.length !== INFO_SIZE * 2) return json({error:'Invalid network info'},400);
        if (data.filters !== undefined) {
          if (!Array.isArray(data.filters) || data.filters.length > 32 || !data.filters.every(f => /^[a-f0-9]{12}$/.test(f))) return json({error:'Invalid filters'},400);
          this.room.filters = data.filters;
        }
        if (data.addresses !== undefined) {
          if (!Array.isArray(data.addresses) || data.addresses.length > MAX_NODES ||
              !data.addresses.every(a => a && validIp(a.ip) && /^[a-f0-9]{12}$/.test(a.mac))) return json({error:'Invalid addresses'},400);
          this.room.addresses = data.addresses;
          // The host takes the address listed for its own MAC, if one is.
          const own = this.room.addresses.find(a => a.mac === encode(nodeMac(member.actor)));
          if (own && !this.room.members.some((m, i) => m && i !== 0 && m.ip === own.ip)) member.ip = own.ip;
        }
        mergeInfo(data.info, this.room); // Validates before anything changes.
        this.room.hostInfo = data.info;
        await this.refreshInfo(); await this.commit();
        return json({ ok: true, rev: this.room.rev, info: this.room.info });
      }
      if (action === 'reject' && request.method === 'POST') {
        if (node !== 0) return json({ error: 'Only the host rejects players' }, 403);
        const data = await body(request, 200);
        const target = Number(data.node);
        if (!Number.isInteger(target) || target < 1 || target >= MAX_NODES || !this.room.members[target]) return json({error:'No such player'},404);
        await this.remove(target, REASON.rejected); await this.commit(); await this.schedule();
        return json({ ok: true });
      }
      if (action === 'leave' && request.method === 'POST') {
        if (node === 0) await this.close(REASON.destroyed);
        else { await this.remove(node, REASON.user); await this.commit(); await this.schedule(); }
        return json({ ok: true });
      }
      return json({ error: 'Not found' }, 404);
    } catch { return json({ error: 'Invalid request' }, 400); }
  }
  async admit(node, identity, name, version) {
    const used = new Set(this.room.members.filter(Boolean).map(m => m.actor));
    // A player's actor id, and so its node MAC, is the same in every room, as a console's MAC is: the game
    // reconnects to a new host by a whitelist of the previous members' MACs. It is a one-way hash of the
    // identity fingerprint, never any byte of a bearer token. A clash inside one room falls back to random.
    let actor = parseInt((await hash('wondershot-node-mac:' + identity)).slice(0, 8), 16) >>> 0;
    while (!actor || used.has(actor)) actor = crypto.getRandomValues(new Uint32Array(1))[0];
    const member = { token: randomToken(), actor, identity, name: cleanName(name), version, epoch: ++this.room.epochs[node], seen: Date.now() };
    member.ip = this.addressFor(actor);
    this.room.members[node] = member;
    return member;
  }
  // The address listed for this MAC in the host's AddressEntry list, else the lowest address no member holds
  // and no entry reserves for someone else.
  addressFor(actor) {
    const mac = encode(nodeMac(actor)), addresses = this.room.addresses || [];
    const taken = new Set(this.room.members.filter(Boolean).map(m => m.ip));
    const listed = addresses.find(a => a.mac === mac);
    if (listed && !taken.has(listed.ip)) return listed.ip;
    const reserved = new Set(addresses.map(a => a.ip));
    for (let ip = BASE_IP; ip < BASE_IP + 254; ++ip) if (!taken.has(ip) && !reserved.has(ip)) return ip;
    return BASE_IP;
  }
  async join(joining) {
    // Only wrong passwords count, six a minute per room as in protocol 2: guessing is no faster, and
    // players joining or rejoining with the right one are never held back.
    const now = Date.now();
    if (!this.room.failures || now - this.room.failures.since >= 60000) this.room.failures = {since:now, count:0};
    if (this.room.failures.count >= 6) return json({error:'Too many admission attempts'}, 429);
    if (!HEX64.test(joining.admission || '') || await hash(this.room.salt + joining.admission) !== this.room.admission) {
      ++this.room.failures.count; await this.save(); // Stored: a hibernating room must not forget them.
      return json({error:'Room admission denied'}, 403);
    }
    if (!HEX64.test(joining.identity || '')) return json({error:'Missing player identity'}, 400);
    if (!this.room.info) return json({ error: 'Room is not ready', reason: 'missing' }, 409);
    // One seat per persistent player identity: a copied profile cannot appear twice.
    if (this.room.members.some(m => m && m.identity === joining.identity)) return json({ error: 'This player identity is already in the room', reason: 'duplicate' }, 409);
    const info = decode(this.room.info);
    const policy = info[0x62];
    const version = Number(joining.version);
    const hostVersion = new DataView(info.buffer).getInt16(NODE + 0x2e, true);
    if (!Number.isInteger(version) || version < -32768 || version > 32767) return json({error:'Invalid version'}, 400);
    if (version !== hostVersion) return json({ error: 'Game version differs', reason: version < hostVersion ? 'older' : 'newer' }, 409);
    let slot = -1;
    for (let node = 1; node < this.room.capacity; ++node) if (!this.room.members[node]) { slot = node; break; }
    if (slot < 0) return json({ error: 'Room is full', reason: 'full' }, 409);
    // Station accept policy (nn::ldn::AcceptPolicy): 1 rejects everyone; 2 and 3 apply the host's MAC list.
    // The list names MACs the service gave out, which the slot about to be used decides.
    if (policy === 1) return json({ error: 'Room is not accepting players', reason: 'closed' }, 409);
    const member = await this.admit(slot, joining.identity, joining.name, version);
    const mac = encode(nodeMac(member.actor));
    if ((policy === 2 && this.room.filters.includes(mac)) || (policy === 3 && !this.room.filters.includes(mac))) {
      this.room.members[slot] = null;
      return json({ error: 'Room is not accepting players', reason: 'closed' }, 409);
    }
    await this.refreshInfo(); await this.commit(); await this.schedule();
    return json({ token: member.token, node: slot, actor: member.actor, capacity: this.room.capacity });
  }
  async iceServers(node) {
    let iceServers = [{ urls: ['stun:stun.cloudflare.com:3478'] }];
    const turn = this.env.TURN_ENABLED === 'true';
    if (turn) {
      if (!this.env.TURN_KEY_ID || !this.env.TURN_API_TOKEN) return json({ error: 'TURN is not configured' }, 503);
      // One credential per member serves all of its peer connections.
      if (!this.ice[node] || this.ice[node].expires < Date.now()) {
        const budget = await this.env.DIRECTORY.getByName('wonder-sw2').fetch(new Request('https://directory/permit', {method:'POST', body:JSON.stringify({kind:'turn'})}));
        if (!budget.ok) return json({error:'Online service capacity reached'}, 429);
        const response = await fetch(`https://rtc.live.cloudflare.com/v1/turn/keys/${this.env.TURN_KEY_ID}/credentials/generate-ice-servers`, {
          method: 'POST', redirect: 'manual', headers: { Authorization: `Bearer ${this.env.TURN_API_TOKEN}`, 'Content-Type': 'application/json' },
          body: JSON.stringify({ ttl: 21600 })
        });
        if (!response.ok) return json({ error: 'TURN credentials unavailable' }, 503);
        this.ice[node] = { expires: Date.now() + TTL - 60000, servers: (await response.json()).iceServers };
      }
      iceServers = this.ice[node].servers;
    }
    return json({ node, actor: this.room.members[node].actor, iceServers, turn });
  }
  async signal(from, data) {
    if (!Array.isArray(data.signals) || data.signals.length < 1 || data.signals.length > 16) return json({error:'Invalid signals'}, 400);
    const accepted = [];
    for (const s of data.signals) {
      const to = Number(s?.to);
      if (!Number.isInteger(to) || to < 0 || to >= MAX_NODES || to === from) return json({error:'Invalid signal target'}, 400);
      // A signal for a member who left, or for an older pairing, is dropped: the sender learns of the change
      // from its next poll and starts again.
      if (!this.room.members[to] || s.pair !== this.pairEpoch(from, to)) continue;
      // The offerer may rebuild a failed connection a few times within one pairing; each try is an attempt.
      const attempt = s.attempt;
      if (!Number.isInteger(attempt) || attempt < 0 || attempt > 7) return json({error:'Invalid attempt'}, 400);
      let safe;
      if (s.type === 'description') {
        // The lower node always offers, so two members never both make an offer for one pair.
        const kind = from < to ? 'offer' : 'answer';
        if (s.kind !== kind || typeof s.sdp !== 'string' || s.sdp.length > 12000 ||
            this.room.signals.some(x => x.from === from && x.to === to && x.pair === s.pair && x.data.attempt === attempt && x.data.type === 'description'))
          return json({error:'Invalid description'}, 400);
        safe = { type: 'description', attempt, kind, sdp: s.sdp };
      } else if (s.type === 'candidate') {
        if (typeof s.candidate !== 'string' || s.candidate.length > 1024 || typeof s.mid !== 'string' || s.mid.length > 16)
          return json({error:'Invalid candidate'}, 400);
        safe = { type: 'candidate', attempt, candidate: s.candidate, mid: s.mid };
      } else return json({error:'Invalid signal'}, 400);
      // A new attempt replaces the previous one's signals in this direction.
      this.room.signals = this.room.signals.filter(x => !(x.from === from && x.to === to && x.pair === s.pair && x.data.attempt < attempt));
      if (this.room.signals.filter(x => x.from === from && x.to === to).length >= SIGNALS_PER_DIRECTION ||
          this.room.signals.length >= SIGNALS_TOTAL) return json({ error: 'Signaling limit reached' }, 429);
      accepted.push({ id: ++this.room.sequence, from, to, pair: s.pair, data: safe });
    }
    this.room.signals.push(...accepted);
    // Old pairings' signals are useless once both ends have moved on.
    this.room.signals = this.room.signals.filter(x => this.room.members[x.from] && this.room.members[x.to] && x.pair === this.pairEpoch(x.from, x.to));
    await this.save();
    for (const {id, from, to, pair, data} of accepted) this.sendTo(to, { type: 'signals', signals: [{ id, from, pair, ...data }] });
    return json({ ok: true, accepted: accepted.length });
  }
  // A member's socket message: its own signals (billed at 20:1 against requests; pushes back are free).
  async webSocketMessage(socket, message) {
    await this.ready;
    const attached = socket.deserializeAttachment() || {};
    const member = this.room?.members[attached.node];
    if (!member || member.token !== attached.token) { try { socket.close(1008, 'Not in the room'); } catch { /* Closed. */ } return; }
    try {
      if (typeof message !== 'string' || message.length > 64000) throw new Error('Invalid message');
      const data = JSON.parse(message);
      if (data?.type !== 'signals') throw new Error('Invalid message');
      const response = await this.signal(attached.node, data);
      if (response.status !== 200) socket.send(JSON.stringify({ type: 'error', status: response.status }));
    } catch { try { socket.send(JSON.stringify({ type: 'error', status: 400 })); } catch { /* Closed. */ } }
  }
  // A dropped socket starts its member's grace period; reconnecting within it keeps the seat.
  async webSocketClose(socket) {
    await this.ready;
    const attached = socket.deserializeAttachment() || {};
    const member = this.room?.members[attached.node];
    if (!member || member.token !== attached.token) return;
    member.seen = Date.now();
    await this.save(); await this.schedule(socket);
  }
  async webSocketError(socket) { await this.webSocketClose(socket); }
  async alarm() {
    await this.ready;
    if (!this.room) return;
    const now = Date.now();
    // A member is present while it holds a socket or has polled recently.
    const silent = (node, timeout) => !this.socketsFor(node).length && now - this.room.members[node].seen > timeout;
    if (now >= this.room.expires || silent(0, HOST_TIMEOUT)) { await this.close(REASON.destroyed); return; }
    let changed = false;
    for (let node = 1; node < MAX_NODES; ++node)
      if (this.room.members[node] && silent(node, STATION_TIMEOUT)) { await this.remove(node, REASON.lost); changed = true; }
    if (changed) await this.commit();
    await this.schedule();
  }
}

// Routes /v2/... requests. Returns null for a path this protocol does not own.
export async function routeV2(request, env, url, randomCode) {
  const directoryName = env.PRIVATE_TEST === 'false' ? 'wonder-sw2-public-v2' : 'wonder-sw2-private-v2';
  if (url.pathname === '/v2/rooms' && request.method === 'GET') {
    if (!env.DIRECTORY) return json({ rooms: [] });
    return env.DIRECTORY.getByName(directoryName).fetch(new Request('https://directory/list'));
  }
  if (url.pathname === '/v2/rooms' && request.method === 'POST') {
    let initial;
    try { initial = await body(request, 1000); }
    catch { return json({ error: 'Invalid request' }, 400); }
    if (!HEX64.test(initial.admission || '') || !HEX64.test(initial.identity || '')) return json({error:'Missing admission proof or identity'},400);
    if (!env.DIRECTORY || !env.ROOMS_V2) return json({error:'Service unavailable'},503);
    const budget = await env.DIRECTORY.getByName('wonder-sw2').fetch(new Request('https://directory/permit',{method:'POST',body:JSON.stringify({kind:'create'})}));
    if (!budget.ok) return json({error:'Online service capacity reached'},429);
    const code = randomCode();
    const room = env.ROOMS_V2.get(env.ROOMS_V2.idFromName(code));
    const response = await room.fetch(new Request('https://room/create', { method: 'POST',
      body: JSON.stringify({ code, identity: initial.identity, admission: initial.admission, capacity: initial.capacity }) }));
    return json({ code, ...await response.json() }, response.status);
  }
  const match = url.pathname.match(/^\/v2\/rooms\/([0-9a-f]{32})\/(join|ice|poll|socket|signals|info|reject|leave)$/);
  if (!match) return null;
  if (!env.ROOMS_V2) return json({error:'Service unavailable'},503);
  const room = env.ROOMS_V2.get(env.ROOMS_V2.idFromName(match[1]));
  return room.fetch(new Request(`https://room/${match[2]}${url.search}`, request));
}
