# game_link.py - talks to the "Weeberfall Dev Tool Link" mod in a running Daggerfall Unity (localhost only).
# One TCP connection, one JSON object per line both ways. The game is the server (127.0.0.1:47630 by default);
# the tool connects and reconnects on its own while the link is on.
import json, queue, socket, threading, time

DEFAULT_PORT = 47630


class LinkClient:
    def __init__(self, port=DEFAULT_PORT):
        self.port = port
        self.inbox = queue.Queue()
        self.sock = None
        self.lock = threading.Lock()
        self.want = False
        self.connected = False
        self._thread = None

    def start(self):
        self.want = True
        if self._thread and self._thread.is_alive(): return
        self._thread = threading.Thread(target=self._run, name="game-link", daemon=True)
        self._thread.start()

    def stop(self):
        self.want = False
        self._close()

    def _close(self):
        with self.lock:
            s, self.sock = self.sock, None
        if s:
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            try: s.close()
            except OSError: pass

    def _run(self):
        while self.want:
            try:
                s = socket.create_connection(("127.0.0.1", self.port), timeout=2)
            except OSError:
                time.sleep(2); continue
            s.settimeout(None)
            with self.lock: self.sock = s
            self.connected = True
            self.inbox.put({"t": "_connected"})
            self.send({"t": "hello", "tool": "DFU Weeberfall Dev Tool"})
            buf = b""
            try:
                while self.want:
                    chunk = s.recv(65536)
                    if not chunk: break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        line = line.strip()
                        if not line: continue
                        try: self.inbox.put(json.loads(line.decode("utf-8", "replace")))
                        except ValueError: pass
            except OSError:
                pass
            self.connected = False
            self._close()
            self.inbox.put({"t": "_disconnected"})
            if self.want: time.sleep(1)

    def send(self, obj):
        data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        with self.lock:
            s = self.sock
            if not s: return False
            try:
                s.sendall(data); return True
            except OSError:
                pass
        self._close(); return False

    def poll(self):
        out = []
        while True:
            try: out.append(self.inbox.get_nowait())
            except queue.Empty: return out


def _int(v, d=-1):
    return v if isinstance(v, int) and not isinstance(v, bool) else d


def record_fits(r, info):
    """(fits, reasons it does not) for an NPCFR record against the game context in info (same rules as FlatReplacer.cs)."""
    why = []
    regions = r.get("Regions")
    if isinstance(regions, list) and regions and regions[0] != -1 and info.get("region") not in regions:
        why.append("region")
    loc = info.get("loc")
    lt = _int(r.get("LocationTypes"), 0)
    if lt not in (0, -1):
        bit = {"Building": 1, "Dungeon": 2}.get(loc, 0)
        if not lt & bit: why.append("location type")
    if loc == "Building":
        if _int(r.get("FactionId")) not in (-1, info.get("bfaction")): why.append("building faction")
        if _int(r.get("BuildingType")) not in (-1, info.get("btype")): why.append("building type")
        q = info.get("quality", 0)
        if not _int(r.get("QualityMin"), 1) <= q <= _int(r.get("QualityMax"), 20): why.append("quality")
    elif _int(r.get("FactionId")) != -1:
        why.append("faction (only in buildings)")
    if _int(r.get("SocialGroup")) not in (-1, info.get("sgroup")): why.append("social group")
    return not why, why


def find_records(files, info):
    """Records that could be the one the game used for the picked NPC, best first.
    files: list of NpcFile-like objects (.records, .source). -> [(fi, ri, fits, reasons)]"""
    ta, tr = _int(info.get("ta")), _int(info.get("tr"))
    ra, rr, por = _int(info.get("ra")), _int(info.get("rr")), _int(info.get("portrait"))
    replaced = bool(info.get("npcfr"))
    out = []
    for fi, f in enumerate(files):
        for ri, r in enumerate(f.records):
            if ta > 0 and (_int(r.get("TextureArchive")), _int(r.get("TextureRecord"))) != (ta, tr): continue
            if replaced:
                if ra > 0 and (_int(r.get("ReplaceTextureArchive")), _int(r.get("ReplaceTextureRecord"))) != (ra, rr): continue
                if por >= 0 and _int(r.get("FlatPortrait")) not in (por,): continue
            if ta <= 0 and not replaced: continue
            fits, why = record_fits(r, info)
            out.append((fi, ri, fits, why))
    def key(x):
        fi, ri, fits, _ = x; r = files[fi].records[ri]
        own = getattr(files[fi], "source", None) in (None, "Patch")
        return (not fits, not own, -_int(r.get("Priority"), 0))
    out.sort(key=key)
    return out


def describe(info):
    """One line for the panel: who, where, which textures."""
    if not info or info.get("none"): return "Nothing"
    s = info.get("name") or info.get("object") or "?"
    if not info.get("static"): return s + " (walking NPC: NPC Flat Replacer only replaces NPCs inside buildings and dungeons)"
    bits = [f"flat {info.get('ta')}.{info.get('tr')}"]
    if info.get("npcfr"): bits.append(f"replaced by {info.get('ra')}.{info.get('rr')}")
    else: bits.append("not replaced")
    if _int(info.get("portrait")) >= 0: bits.append(f"portrait {info.get('portrait')}")
    where = info.get("btypeName") or info.get("loc") or ""
    if info.get("regionName"): where = (where + ", " if where else "") + info["regionName"]
    if info.get("factionName"): bits.append(info["factionName"])
    return f"{s}: " + ", ".join(bits) + (f" ({where})" if where else "")
