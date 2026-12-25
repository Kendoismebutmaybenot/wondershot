"""AI graphs (.ainb) of the Switch 1 game in the Switch 2 Edition's version of the format.

Version 0x408 knows one type of value more than 0x407. It stands before the others in the table of a graph's own values, so what comes
after it moves by one row, and the expressions' types from there on are numbered one higher. Of the program's steps a few ask for
something more (MORE) or are no more (strange()). Everything else is the same.
"""

import struct

from mod_formats import FormatError, checked
from mod_merge import digest

OLD, NEW = 0x407, 0x408
HEAD, COMMAND, NODE, ATTACHMENT = 0x74, 24, 0x3C, 16
# The header's offsets: values, texts, enums, constants, transitions, inputs and outputs, several inputs, attachments (2), expressions,
# replacements, conditions, modules and the rest
OFFSETS = (*range(0x20, 0x60, 4), 0x68, 0x6C, 0x70)
TYPES, PLUGS, ROW, NEW_ROW, NEW_TYPE = 6, 10, 8, 2, 4

# Lists that got new entries: a step's fixed number, from which one on it is higher, and by how much
MOVED = {("ASTriggerEventQuery", "TrigEventID"): (1, 1), ("ASHoldEventQuery", "HoldEventID"): (1, 1),
         ("ChangeMainRigidBodyCollisionQuality", "Quality"): (5, 1), ("RequestOverlayMessage", "MessageType"): (11, 2)}


def u32(d, at):
    return struct.unpack_from("<I", d, at)[0]


# Steps that ask for one thing more in the Switch 2 Edition: a yes or no, before the others of that type, and what the game's own
# graphs say for it
MORE = {"setHDRumbleSelect": ("isInvalidTico", bytes.fromhex("ffff00000000800100000000")),
        "RequestAddScore": ("IsNeedRewardCoin", bytes.fromhex("ffff00000000800101000000"))}
FLAG, INPUT, SETTING = 1, 16, 12   # (that type's number, and how long an input and a fixed setting of it are)
# Steps with a fixed yes or no more, and what the game's own graphs say for it where they stayed the same: no, or yes for those in YES
SETTINGS = {
    "CalcPlayerCount": ("IsRequestZankiDownUI",), "CheckNearPlayer": ("IsExcludeAssistTico",),
    "CheckNearPlayerIncludeBackGroundArea": ("IsExcludeAssistTico",), "CheckNextGoTo": ("IsMorphAttractionNextGoto",),
    "ConnectActorZSync": ("IsUpdateCheck",), "GetCarryActor": ("IsUpdate",), "GetInputActorSubLayerEntity": ("IsUpdate",),
    "GetLocalPlayerNum": ("IsIncludeAssistTico",), "GetModelBindActor": ("IsOutputInvalidActorIfBindActorIsNotCalcState",),
    "GetSensorHitAllPlayers": ("IsExceptTico",), "IsExecuteRace": ("CheckEntryLocalPlayer",),
    "IsFriendMatchSetting": ("IsCheckUpdate",), "IsPlayerOnThisActorGround": ("IsIncludeAssistTico",),
    "IsPlayerRide": ("IsIncludeAssistTico",), "IsWonderMode": ("IsIgnoreKoopalings",), "MoveParbolic": ("IsEntity",),
    "MoveRightLeft_or_UpDownFly": ("OnNoClear",), "PlayerCalcMaxVelocity": ("IsForceNoDash",), "PlayerCalcPow": ("IsForceNoDash",),
    "PlayerCalcVelocity.module": ("IsForceNonDash", "IsNoChangeDir"), "PlayerCommonJump.module": ("IsNoChangeDir", "OffPlayAS"),
    "PlayerDisableMoveAndPauseEvent.module": ("ForceNoStopAround",), "PlayerSetGravityScale": ("IsSetGravityImmediate",),
    "RequestAddComboScoreOnlyPopCoin": ("IsSmallScoreDisplay",), "RequestDamageReactionChildActorAll": ("NeedNotifyDamage",),
    "RequestPlayerFaceVisibility": ("IsAutoSetCheeksTensionBB",), "RequestPlayerSetImpossibleRevival": ("IsShabonSetting",),
    "ScreenInCheckFromPosition": ("OnDebugDisplay",), "SearchAndEmitPlayerSystem": ("IsReEmitWhenFailEmit",),
    "SendMessageChildActorAll": ("WhenUpdate",), "SendMessageInsideAreaPlayer": ("IsOnlySendTico",),
    "SetEnableAutoSoundAnimSync": ("IsResultSuccess",), "ShapeCast": ("IsIgnoreReverseNormal",),
    "ShapeCastLayerSetup": ("IsIgnoreReverseNormal",), "StartManualSoundAnimSync": ("IsResultSuccess",),
}
YES = {"GetLocalPlayerNum", "RequestAddComboScoreOnlyPopCoin", "RequestDamageReactionChildActorAll",
       "RequestPlayerSetImpossibleRevival"}


def text(d, at):
    return d[at:d.index(b"\0", at)].decode("utf-8", "replace")


def offsets(d):
    """Where the file has offsets from its start"""
    commands, nodes, _, attachments = struct.unpack_from("<4I", d, 0xC)
    out, first = {h for h in OFFSETS if u32(d, h)}, HEAD + COMMAND * commands
    for i in range(nodes):
        at = first + NODE * i + 0x14
        out.add(at)
        plugs = u32(d, at) + 24 * TYPES   # (constants, inputs, outputs: a first one and a number of each type)
        many = sum(d[plugs + 2 * k] for k in range(PLUGS))
        out.update(plugs + 2 * PLUGS + 4 * k for k in range(many))
    out.update(first + NODE * nodes + ATTACHMENT * i + 4 for i in range(attachments))
    out.update(u32(d, 0x2C) + 4 * k for k in range(TYPES))
    out.update(u32(d, 0x34) + 4 * k for k in range(2 * TYPES))
    at = u32(d, 0x30)
    if at < u32(d, 0x4C):   # (transitions: a list of places, then what is there)
        out.update(range(at, u32(d, at), 4))
    return out


def expressions(d, at):
    """Number the types anew, in the commands' results and arguments and in each instruction"""
    if d[at:at + 8] != b"EXB \2\0\0\0":
        raise FormatError("expressions of an unknown version")
    commands, code, end = struct.unpack_from("<3I", d, at + 24)
    for i in range(u32(d, at + commands)):
        for p in (at + commands + 4 + 28 * i + 24, at + commands + 4 + 28 * i + 26):
            kind, = struct.unpack_from("<H", d, p)
            struct.pack_into("<H", d, p, kind + (kind >= NEW_TYPE))
    for p in range(at + code + 5, at + end, 8):
        d[p] += d[p] >= NEW_TYPE
    d[at + 4] = 3


def with_flag(d, node, name, value, *, fixed=False):
    """A graph with one input, or one fixed setting, more for one of its steps, in the order of their names"""
    commands, nodes = struct.unpack_from("<2I", d, 0xC)
    head, row, size, place = (0x2C, 4, SETTING, 8 * FLAG) if fixed else (0x34, 8, INPUT, 8 * TYPES + 16 * FLAG)
    bodies = [u32(d, HEAD + COMMAND * commands + NODE * i + 0x14) + place for i in range(nodes)]
    table, texts = u32(d, head) + row * FLAG, u32(d, 0x24)
    first, count = struct.unpack_from("<2I", d, bodies[node])
    to = first + sum(text(d, texts + u32(d, u32(d, table) + size * k)) < name for k in range(first, first + count)) * fixed
    cut, out = u32(d, table) + size * to, bytearray(d)
    for p in offsets(d):
        v = u32(d, p)
        if v > cut or v == cut and not u32(d, head) <= p <= table:
            struct.pack_into("<I", out, p, v + size)
    struct.pack_into("<I", out, bodies[node] + 4, count + 1)
    for at in bodies[node + 1:]:
        struct.pack_into("<I", out, at, u32(d, at) + 1)
    out[cut:cut] = struct.pack("<I", len(d) - texts) + value
    return bytes(out) + name.encode() + b"\0"


def with_more(d):
    """A Switch 1 graph whose steps have what the Switch 2 Edition's ask for (MORE, SETTINGS)"""
    commands, nodes = struct.unpack_from("<2I", d, 0xC)
    for i in range(nodes):
        at = HEAD + COMMAND * commands + NODE * i
        if struct.unpack_from("<H", d, at)[0]:
            continue
        step = text(d, u32(d, 0x24) + u32(d, at + 8))
        for name in SETTINGS.get(step, ()):
            first, count = struct.unpack_from("<2I", d, u32(d, HEAD + COMMAND * commands + NODE * i + 0x14) + 8 * FLAG)
            have = u32(d, u32(d, 0x2C) + 4 * FLAG)
            if name not in (text(d, u32(d, 0x24) + u32(d, have + SETTING * k)) for k in range(first, first + count)):
                d = with_flag(d, i, name, struct.pack("<2I", 0, step in YES), fixed=True)
        more = MORE.get(step)
        if not more:
            continue
        first, count = struct.unpack_from("<2I", d, u32(d, at + 0x14) + 8 * TYPES + 16 * FLAG)
        have = u32(d, u32(d, 0x34) + 8 * FLAG)
        if more[0] not in (text(d, u32(d, 0x24) + u32(d, have + INPUT * k)) for k in range(first, first + count)):
            d = with_flag(d, i, *more)
    return d


def renumber(d, out):
    """MOVED, in out, whose steps are where they are in d"""
    commands, nodes = struct.unpack_from("<2I", d, 0xC)
    texts, have = u32(d, 0x24), u32(d, u32(d, 0x2C))   # (whole numbers: the first type)
    moved = {step for step, _ in MOVED}
    for i in range(nodes):
        at = HEAD + COMMAND * commands + NODE * i
        step = text(d, texts + u32(d, at + 8))
        if struct.unpack_from("<H", d, at)[0] or step not in moved:
            continue
        first, count = struct.unpack_from("<2I", d, u32(d, at + 0x14))
        for p in range(have + SETTING * first, have + SETTING * (first + count), SETTING):
            start, more = MOVED.get((step, text(d, texts + u32(d, p))), (0, 0))
            source, value = struct.unpack_from("<Ii", d, p + 4)
            if more and not source and value >= start:   # (source: one of the graph's own values instead)
                struct.pack_into("<i", out, p + 8, value + more)


@checked
def to_switch2(data):
    """The graph for the Switch 2 Edition. The same data when it is one already"""
    if data[:4] != b"AIB " or u32(data, 4) not in (OLD, NEW):
        raise FormatError("an AI graph of an unknown version")
    if u32(data, 4) == NEW:
        return data
    data = with_more(data)
    out = bytearray(data)
    renumber(data, out)
    cut = u32(data, 0x20) + ROW * NEW_ROW
    for p in offsets(data):
        v = u32(data, p)
        if v > len(data):
            raise FormatError("damaged AI graph")
        if v >= cut:
            struct.pack_into("<I", out, p, v + ROW)
    if u32(data, 0x44):
        expressions(out, u32(data, 0x44))
    _, index, place, _ = struct.unpack_from("<4H", data, cut)
    out[cut:cut] = struct.pack("<4H", 0, index, place, 0)
    struct.pack_into("<I", out, 4, NEW)
    return bytes(out)


@checked
def steps(d):
    """[(name, hash of its numbers of constants, inputs and outputs of each type)] of a graph's steps, of either version"""
    commands, nodes = struct.unpack_from("<2I", d, 0xC)
    out = []
    for i in range(nodes):
        at = HEAD + COMMAND * commands + NODE * i
        name, body = u32(d, 0x24) + u32(d, at + 8), u32(d, at + 0x14)
        if struct.unpack_from("<H", d, at)[0] == 0:   # (the others are the engine's own: selectors and such)
            out.append((text(d, name), digest(bytes(d[body + 8 * k + 4] for k in range(3 * TYPES)))))
    return out


def reference(ref, old, new):
    """Add the steps of the Switch 1's graphs that no graph of the Switch 2's has like this: made for another program"""
    new = set(new)
    for name, shape in set(old) - new:
        if name not in {n for n, s in set(old) & new}:
            ref.add("AI%step/" + name, shape)


def strange(ref, data):
    """The first step of a Switch 1 graph that the Switch 2 Edition does not have like this, or None"""
    return next((n for n, shape in steps(with_more(data)) if shape in (ref.at("AI%step/" + n) or ())), None)
