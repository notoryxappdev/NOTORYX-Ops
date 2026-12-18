"""Find the names of hashtag channels the station hears but has no key for.

A hashtag channel's key is made from its name, so a name can be tested: derive the key, and see
whether it really authenticates a stored packet. The one-byte hash alone proves nothing (256 values),
so a name only counts when the packet's 2-byte tag checks out too. Private channels use a random key
and can never be found this way.
"""

from __future__ import annotations

import hmac
import re
import time

from . import decoder
from .channels import _mac, channel_hash, hashtag_key
from .store import Store

_WORDS = """
test testing tests test1 test2 testing123 ping pong echo radio radiocheck signal range rangetest
chat general main lobby lounge talk random offtopic chatter hello welcome newbies intro help support
questions faq info news announce announcements updates events meetups meetup local regional
emergency sos alert alerts warning warnings weather wx storm storms skywarn fire wildfire flood
earthquake quake tsunami hurricane tornado snow ice outage power traffic roads road transit
ham hams hamradio amateur cq dx ares races emcomm prepper preppers prep survival offgrid
sar rescue search firstaid medical security neighborhood watch community town city county
mesh meshcore meshtastic lora repeater repeaters repeater-ops sysop sysops admin admins ops operators
nodes node companion companions room rooms roomserver bbs bot bots robot bridge mqtt telemetry
sensors sensor wardrive wardriving coverage map mapping trace routes routing firmware flash dev devs
developers hardware antenna antennas build builds solar battery diy makers maker tech technology
hiking hikers hike trail trails camping camp outdoors backcountry mountain mountains ski skiing snowboard
climbing bike bikes biking cycling mtb running run boating boat sailing marine fishing hunting
overland offroad 4x4 jeep moto motorcycle riders drone drones fpv aviation pilots rv vanlife
trade trading market marketplace forsale swap jobs gaming games music movies food coffee beer pets dogs
cats photos art memes jokes fun humor trivia quiz sports football soccer baseball hockey basketball
politics crypto bitcoin stocks linux python coding programming security privacy infosec hackers
family friends kids school college campus students church work office home house garage farm ranch
north south east west central downtown uptown valley coast coastal bay island islands lake river
usa canada mexico uk england scotland wales ireland france germany deutschland spain espana italy
italia netherlands nederland belgium switzerland schweiz austria poland polska sweden norway denmark
finland czech australia newzealand nz japan brazil europe eu
"""

_US_STATES = """
alabama alaska arizona arkansas california colorado connecticut delaware florida georgia hawaii idaho
illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts michigan minnesota
mississippi missouri montana nebraska nevada newhampshire newjersey newmexico newyork northcarolina
northdakota ohio oklahoma oregon pennsylvania rhodeisland southcarolina southdakota tennessee texas
utah vermont virginia washington westvirginia wisconsin wyoming
al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nc nd
oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy dc
"""

_CITIES = """
nyc newyorkcity la losangeles sf sanfrancisco bayarea seattle portland pdx denver boulder phoenix
tucson vegas lasvegas saltlake slc dallas dfw houston austin sanantonio chicago detroit cleveland
columbus cincinnati pittsburgh philly philadelphia boston baltimore atlanta miami orlando tampa
charlotte raleigh nashville memphis neworleans stlouis kansascity minneapolis twincities milwaukee
indianapolis louisville sacramento sandiego socal norcal pnw newengland midwest longisland
london manchester birmingham berlin hamburg munich paris amsterdam rotterdam brussels vienna zurich
madrid barcelona rome milan stockholm oslo copenhagen helsinki warsaw prague dublin toronto vancouver
montreal calgary ottawa sydney melbourne brisbane perth auckland wellington
"""

#: Names tried without being asked. All lower case, with the leading "#".
BUILT_IN: tuple[str, ...] = tuple(dict.fromkeys(f"#{w}" for w in (_WORDS + _US_STATES + _CITIES).split()))

_NAME = re.compile(r"^#[^\s#]{1,30}$")
RECHECK_S = 600.0
SAMPLE = 12


def clean_name(raw: str) -> str | None:
    """A typed guess as a hashtag channel name, or None when it cannot be one."""
    name = raw.strip()
    if not name:
        return None
    if not name.startswith("#"):
        name = "#" + name
    return name if _NAME.match(name) else None


def variants(name: str) -> list[str]:
    """The spellings worth trying for one guess. Channel names are case sensitive on the air."""
    body = name[1:]
    return list(dict.fromkeys(["#" + body, "#" + body.lower(), "#" + body.upper(), "#" + body.capitalize()]))


class NameFinder:
    """Tests names against stored packets and remembers what it found."""

    def __init__(self, store: Store):
        self.store = store
        self.found: dict[str, dict] = {}  # channel hash -> {"name", "packets"}
        self._checked: dict[str, float] = {}  # channel hash -> when the built-in list was last tried
        self._index: dict[str, list[str]] | None = None

    def _built_in(self) -> dict[str, list[str]]:
        if self._index is None:
            idx: dict[str, list[str]] = {}
            for name in BUILT_IN:
                idx.setdefault(channel_hash(hashtag_key(name)), []).append(name)
            self._index = idx
        return self._index

    def _payloads(self, ch_hash: str) -> list[bytes]:
        rows = self.store.q(
            "SELECT raw FROM packets WHERE channel_hash = ? GROUP BY hash ORDER BY MAX(received_at) DESC LIMIT ?",
            (ch_hash, SAMPLE))
        out = []
        for r in rows:
            try:
                p = bytes.fromhex(decoder.decode(r["raw"]).payload)
            except (ValueError, decoder.DecodeError):
                continue
            if len(p) >= 19 and (len(p) - 3) % 16 == 0:
                out.append(p)
        return out

    def _test(self, ch_hash: str, names: list[str]) -> dict | None:
        names = [n for n in names if channel_hash(hashtag_key(n)) == ch_hash]
        if not names:
            return None
        payloads = self._payloads(ch_hash)
        best = None
        for name in names:
            key = hashtag_key(name)
            hits = sum(1 for p in payloads if hmac.compare_digest(_mac(key, p[3:]), p[1:3]))
            if hits and (best is None or hits > best["packets"]):
                best = {"name": name, "packets": hits}
        return best

    def check(self, hashes: list[str], known: set[str]) -> dict[str, dict]:
        """Names for these unknown hashes, from the built-in list. Cheap to call often."""
        now = time.time()
        for h in list(self.found):
            if h in known:
                del self.found[h]
        for h in hashes:
            if h in self.found or now - self._checked.get(h, 0) < RECHECK_S:
                continue
            self._checked[h] = now
            hit = self._test(h, self._built_in().get(h, []))
            if hit:
                self.found[h] = hit
        return {h: self.found[h] for h in hashes if h in self.found}

    def guess(self, raw_names: list[str], hashes: list[str]) -> list[dict]:
        """Try names the user typed against these unknown hashes."""
        names: list[str] = []
        for raw in raw_names:
            name = clean_name(raw)
            if name:
                names.extend(variants(name))
        out = []
        for h in hashes:
            hit = self._test(h, names)
            if hit:
                self.found[h] = hit
                out.append({"hash": h, **hit})
        return out
