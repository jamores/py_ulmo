"""Minimal pcapng reader (stdlib only): UDP payloads of Ethernet/IPv4 captures.

Only what the emulation source needs: Section Header, Interface Description
and Enhanced Packet blocks; every other block type is skipped. Packets that are
not Ethernet + IPv4 + UDP, or are IP fragments, are ignored.
"""
import struct

_SHB, _IDB, _EPB = 0x0A0D0D0A, 0x00000001, 0x00000006
_BYTE_ORDER_MAGIC = 0x1A2B3C4D
_LINKTYPE_ETHERNET = 1
_ETHERTYPE_IPV4 = 0x0800
_IPPROTO_UDP = 17
_OPT_TSRESOL = 9
_ETH_LEN, _IP_MIN_LEN, _UDP_LEN = 14, 20, 8


def _tsresol(options, bo):
    """Seconds per timestamp unit from an IDB's options (default: 1 us)."""
    i = 0
    while i + 4 <= len(options):
        code, length = struct.unpack_from(bo + 'HH', options, i)
        if code == 0:
            break
        if code == _OPT_TSRESOL and length >= 1:
            v = options[i + 4]
            return 2.0 ** -(v & 0x7F) if v & 0x80 else 10.0 ** -v
        i += 4 + (length + 3) // 4 * 4
    return 1e-6


def _udp(frame):
    """(src port, payload) of an Ethernet/IPv4/UDP frame, else None."""
    ip = _ETH_LEN
    if len(frame) < ip + _IP_MIN_LEN or struct.unpack_from('!H', frame, 12)[0] != _ETHERTYPE_IPV4:
        return None
    ihl = (frame[ip] & 0x0F) * 4
    total, frag = struct.unpack_from('!H2xH', frame, ip + 2)
    udp = ip + ihl
    if frame[ip + 9] != _IPPROTO_UDP or frag & 0x3FFF or len(frame) < udp + _UDP_LEN:
        return None  # not UDP, a fragment (MF flag / offset), or truncated
    sport, ulen = struct.unpack_from('!H2xH', frame, udp)
    return sport, frame[udp + _UDP_LEN:min(udp + ulen, ip + total, len(frame))]


def read_udp(path, sport=None):
    """[(timestamp, payload bytes), ...] of the UDP packets in pcapng file `path`.

    sport: keep only packets sent from this UDP port (None = all).
    Raises ValueError if the file is not pcapng; a truncated last block is dropped.
    """
    with open(path, 'rb') as fp:
        data = fp.read()
    out, bo, ifaces, i = [], '<', [], 0
    while i + 12 <= len(data):
        btype = struct.unpack_from('<I', data, i)[0]  # SHB type reads the same in both orders
        if btype == _SHB:
            magic = struct.unpack_from('<I', data, i + 8)[0]
            bo, ifaces = ('<' if magic == _BYTE_ORDER_MAGIC else '>'), []
        elif i == 0:
            raise ValueError('%s: not a pcapng file' % path)
        btype, blen = struct.unpack_from(bo + 'II', data, i)
        if blen < 12 or i + blen > len(data):
            break
        body = data[i + 8:i + blen - 4]
        if btype == _IDB:
            ifaces.append((struct.unpack_from(bo + 'H', body)[0], _tsresol(body[8:], bo)))
        elif btype == _EPB:
            iface, ts_hi, ts_lo, caplen = struct.unpack_from(bo + 'IIII', body)
            linktype, resol = ifaces[iface]
            udp = _udp(body[20:20 + caplen]) if linktype == _LINKTYPE_ETHERNET else None
            if udp is not None and (sport is None or udp[0] == sport):
                out.append((((ts_hi << 32) | ts_lo) * resol, udp[1]))
        i += blen
    return out
