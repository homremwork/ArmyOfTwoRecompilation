"""Check the exact -O2 x64 SEH call boundary in our own LLVM-MinGW output."""
import re
from struct import iter_unpack, unpack_from


def check_scope(pe, link_map):
    # LLD's GNU-style map uses RVAs, independent of load address and stripping.
    symbols = {name: int(addr, 16) for addr, name in re.findall(
        r"^([0-9a-fA-F]+) +\w+ +\d+ +(\w+)$", link_map, re.M)}
    guard = symbols["ao2_guarded_read"]
    read = symbols["ao2_page_read"]
    filt = symbols["__filt_ao2_guarded_read"]

    # PE32+ exception directory and section table. Only inspect the locally
    # built image already checked by llvm-readobj, never arbitrary PE files.
    header, = unpack_from("<I", pe, 0x3c)
    count, = unpack_from("<H", pe, header + 6)
    size, = unpack_from("<H", pe, header + 20)
    optional = header + 24
    table, length = unpack_from("<II", pe, optional + 112 + 8 * 3)
    sections = [unpack_from("<III", pe, optional + size + 40 * i + 12) for i in range(count)]

    def offset(rva):
        for start, length, pos in sections:
            if start <= rva < start + length:
                return pos + rva - start
        raise RuntimeError(f"unmapped RVA {rva:#x}")

    entries = iter_unpack("<III", pe[offset(table):offset(table) + length])
    rows = [(end, info) for start, end, info in entries if start == guard]
    if len(rows) != 1:
        raise RuntimeError("guard lacks a unique x64 RUNTIME_FUNCTION")
    end, info = rows[0]
    pos = offset(info)
    version_flags, _, codes = unpack_from("<BBB", pe, pos)
    if version_flags & 0x2f != 0x09:  # version 1, EHANDLER, no CHAININFO
        raise RuntimeError("guard lacks a direct exception handler")
    # UNWIND_CODE slots are 2 bytes each, with DWORD alignment before the
    # handler RVA. __C_specific_handler consumes the following scope table.
    data = pos + 4 + 4 * ((codes + 1) // 2)
    handler, scopes, first, last, check, resume = unpack_from("<6I", pe, data)
    if scopes != 1 or check != filt or not guard <= first < last <= resume < end:
        raise RuntimeError("guard scope, filter or recovery address mismatch")

    # The pinned linker emits a RIP-relative jump to the unbound IAT entry.
    op, delta = unpack_from("<2si", pe, offset(handler))
    if op != b"\xff\x25":
        raise RuntimeError("unexpected handler thunk")
    name, = unpack_from("<Q", pe, offset(handler + 6 + delta))
    if not pe.startswith(b"__C_specific_handler\0", offset(name) + 2):
        raise RuntimeError("wrong SEH handler import")

    # The protected region must contain the CALL and the return address
    # used while unwinding from the leaf. Expect MOVZX EAX, byte [RCX]; RET.
    opcode, delta = unpack_from("<Bi", pe, offset(first))
    if opcode != 0xe8 or first + 5 + delta != read or first + 5 >= last:
        raise RuntimeError("page-read call or return address outside guard")
    if not pe.startswith(b"\x0f\xb6\x01\xc3", offset(read)):
        raise RuntimeError("expected one-byte read and return in leaf")
    print(f"PASS SEH scope [{first:#x},{last:#x}), read {read:#x}, "
          f"filter {filt:#x}, recovery {resume:#x}, __C_specific_handler", flush=True)
