#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""两枚同源码产物的**字节区域对账**：把"陈旧判据红了"定性成「只改了测试」还是「生产码变了」。

立项（前言 ㉕ / ㉙，台账 b86 §11、b140 §12.3）：`build-freshness` 只判"源码 mtime 晚于产物"，
它红的时候说不出**为什么**红。改测试码会让源码比 exe 新 ⇒ 权威轮被拦，而这一次并不需要先重跑
40 分钟的浏览器套件；改生产码则必须重跑。两边在 mtime 面上逐字节同形。b86 用一次性探针回答过
这个问题（实测 28 字节 / 7 个区间，全部落在 PE TimeDateStamp、内嵌 `build_ts=` 串、RSDS/PDB 的
GUID+age 与几处指向时间戳的指针上，`.text` 一字节未变），b140 又用同一把尺量过一次——**同一把尺
每批临时重做一遍**就是前言 ㉙ 立案的形状，所以这里做成常驻工具。

判据方向（与 ㉕ 那条"宁可多要求一次重构建"同取向）：
  * 全部差异都能归进"易变字段表" ⇒ 生产码字节未变（exit 0，可沿用上一轮浏览器读数）；
  * 有任何一处归不进（含 `.text` 有差异）⇒ 生产码变了（exit 1，权威轮必须在新字节上重跑）；
  * 输入坏了（不是 PE / 长度不同 / 读不到）⇒ 拒绝判据（exit 2，UNRUN），**不得**读成"没有差异"。
"""

from __future__ import annotations

import argparse
import io
import os
import struct
import sys

VOLATILE = "volatile"
PRODUCTION = "production"

# 差异区间的分类名 → 归属。加一类之前先问"它为什么每次构建都变"；答不出就不许进表。
CLASS_OWNER = {
    "pe_time_date_stamp": VOLATILE,
    "pe_checksum": VOLATILE,
    "codeview_guid_age": VOLATILE,
    "embedded_build_timestamp": VOLATILE,
    "pointer_to_timestamp": VOLATILE,
    "code_section_changed": PRODUCTION,
    "unclassified": PRODUCTION,
}

ASCII_DIGITS = b"0123456789"


def _u16(buf, off):
    return struct.unpack_from("<H", buf, off)[0]


def _u32(buf, off):
    return struct.unpack_from("<I", buf, off)[0]


class PeLayout:
    """只解析这一族判据用得上的四个字段，不做完整 PE 读取器。"""

    def __init__(self, buf: bytes):
        if len(buf) < 0x40 or buf[:2] != b"MZ":
            raise ValueError("不是 DOS/PE 头（前两个字节不是 MZ）")
        self.pe_off = _u32(buf, 0x3C)
        if self.pe_off + 24 > len(buf) or buf[self.pe_off : self.pe_off + 4] != b"PE\x00\x00":
            raise ValueError("PE 签名缺失或 e_lfanew 越界")
        self.coff = self.pe_off + 4
        self.size_of_optional = _u16(buf, self.coff + 16)
        self.opt = self.coff + 20
        if self.opt + 16 > len(buf):
            raise ValueError("optional header 越界")
        self.magic = _u16(buf, self.opt)
        if self.magic not in (0x10B, 0x20B):
            raise ValueError("optional header magic 不是 PE32/PE32+")
        self.sections_off = self.opt + self.size_of_optional
        self.num_sections = _u16(buf, self.coff + 2)

    def time_stamp_range(self):
        return (self.coff + 4, self.coff + 8)

    def checksum_range(self):
        # CheckSum 在 optional header 内固定偏移 64（PE32 与 PE32+ 同）。
        return (self.opt + 64, self.opt + 68)

    def sections(self, buf: bytes):
        out = []
        for i in range(self.num_sections):
            base = self.sections_off + i * 40
            if base + 40 > len(buf):
                break
            name = buf[base : base + 8].rstrip(b"\x00").decode("ascii", "replace")
            # IMAGE_SECTION_HEADER 的字段序是 VirtualSize(+8) / VirtualAddress(+12) /
            # SizeOfRawData(+16) / PointerToRawData(+20)——把 16/20 读反会得到"指针=16、大小=1536"
            # 这种荒谬值，而**只有当差异恰好落在被算歪的节区间里**才会暴露（本工具第一轮就是这么撞出来的）。
            raw_size = _u32(buf, base + 16)
            raw_ptr = _u32(buf, base + 20)
            va = _u32(buf, base + 12)
            out.append((name, raw_ptr, raw_size, va))
        return out

    def section_at(self, buf: bytes, offset: int):
        for name, ptr, size, _va in self.sections(buf):
            if size and ptr <= offset < ptr + size:
                return name
        return ""

    def rva_to_file(self, buf: bytes, rva: int):
        secs = self.sections(buf)
        # 用"包含该 RVA 的那个 section"的指针平移；顺序无关，取 VirtualAddress 最大且 <= rva 的一节。
        best = None
        for name, ptr, _size, va in secs:
            if va and (best is None or va > best[3]):
                if va <= rva:
                    best = (name, ptr, _size, va)
        if best is None:
            return None
        return best[1] + (rva - best[3])


def codeview_windows(buf: bytes):
    """所有 `RSDS` 记录里 GUID+age 那 20 字节的文件区间（Age 每次构建都进一位，GUID 每次链接都换）。"""
    out = []
    start = 0
    while True:
        idx = buf.find(b"RSDS", start)
        if idx < 0:
            break
        # CV_INFO_PDB70: Signature(4) + Guid(16) + Age(4) + PdbFileName(z)
        begin, end = idx + 4, idx + 24
        if end <= len(buf):
            out.append((begin, end))
        start = idx + 4
    return out


def timestamp_spans(buf: bytes):
    """产物里**以 ASCII 数字为骨架**的时间戳串（`build_ts=2026-11-02T09:30:43` 这类）。

    取"连续 14 位以上数字"作为一条串，允许中间夹 `-`、`:`、`T`、`.`、空格——判据只认这一形状，
    不做正则全文扫描，否则 `.text` 里的立即数会被误认成"时间戳"。
    """
    spans = []
    run = []
    for i, ch in enumerate(buf):
        if ch in ASCII_DIGITS or ch in b"-:T. ":
            run.append(i)
        else:
            if len(run) >= 14:
                spans.append((run[0], run[-1] + 1))
            run = []
    if len(run) >= 14:
        spans.append((run[0], run[-1] + 1))
    return spans


def digits_of(buf: bytes, span) -> bytes:
    return bytes(c for c in buf[span[0] : span[1]] if c in ASCII_DIGITS)


def is_timestamp_span(buf: bytes, span) -> bool:
    """数字骨架必须形如 YYYYMMDDHHMMSS（± 秒的小数），否则不算时间戳。"""
    d = digits_of(buf, span)
    return len(d) >= 14 and d[:2] == b"20"


def regions_between(a: bytes, b: bytes):
    """逐字节找差异区间（合并相邻差异）。两侧长度必须相同——长度不同说明产物结构换了，
    那种"差异"没法逐区间定性，只能拒绝判据（前言 ②：判据源坏了必须响亮失败）。"""
    if len(a) != len(b):
        raise ValueError(
            "两枚产物长度不同（%d vs %d）⇒ 结构换了（连文件大小都对不上，不属「只改了测试」那一型）："
            "本尺无法逐区间定性，且**旧的那枚上的浏览器轮读数不得充当最终字节的权威读数**，"
            "需要的动作是在新的这枚产物上重跑 main / deep / a11y / actgate" % (len(a), len(b))
        )
    regions = []
    i = 0
    n = len(a)
    while i < n:
        if a[i] != b[i]:
            j = i
            while j < n and a[j] != b[j]:
                j += 1
            # 允许区间内夹不超过 8 个相同字节，把"同一个字段被拆开"并成一条
            k = j
            while k < n and a[k] == b[k]:
                m = k
                while m < n and a[m] == b[m]:
                    m += 1
                if m - k <= 8 and m < n and a[m] != b[m]:
                    k = m
                else:
                    break
            regions.append((i, k))
            i = k
        else:
            i += 1
    return regions


def classify(a: bytes, b: bytes, start: int, end: int, layout: PeLayout, cv, ts):
    """返回 (类名, 一句证据)。归不进任何一类一律 `unclassified`（方向：判成"生产码变了"）。"""
    hit = [name for name, ptr, size, _va in layout.sections(a) if size and ptr < end and start < ptr + size]
    if ".text" in hit:
        return "code_section_changed", "落在 .text 代码段（重叠节：%s）" % ",".join(sorted(hit))
    tr = layout.time_stamp_range()
    if start >= tr[0] and end <= tr[1]:
        return "pe_time_date_stamp", "COFF TimeDateStamp [%d,%d)" % tr
    cr = layout.checksum_range()
    if start >= cr[0] and end <= cr[1]:
        return "pe_checksum", "optional header CheckSum [%d,%d)" % cr
    for lo, hi in cv:
        if start >= lo and end <= hi:
            return "codeview_guid_age", "RSDS 记录内 GUID+age [%d,%d)" % (lo, hi)
    for lo, hi in ts:
        if start >= lo and end <= hi:
            return "embedded_build_timestamp", "内嵌时间戳串 [%d,%d)" % (lo, hi)
    # 指向时间戳的指针：地址表的偏移是 4 字节对齐的，但**改动本身往往只碰到低位一两个字节**
    # （0x2035 → 0x2039 只有一个字节不同），所以区间长度取 "<=4" 而不是"==4"——按"整枚 dword 都变了"
    # 去找，结构上永远打不中（前言 ㉖ 那条"变异必须算准它相对阈值的位置"在分类器这一侧的形态）。
    # 方向上仍然 fail-closed：落点必须**两侧都**指在同一条时间戳骨架内且 RVA 真的动了；
    # 生产码若变了，`.text` 或某个归不进表的区间会一起红，单靠这一类洗不掉。
    if end - start <= 4 and start % 4 == 0 and start + 4 <= len(a):
        va = _u32(a, start)
        vb = _u32(b, start)
        if va != vb:
            hits = []
            for val in (va, vb):
                fo = layout.rva_to_file(a, val) if val else None
                hits.append(any(lo <= fo < hi for lo, hi in ts) if fo is not None else False)
            if all(hits):
                return "pointer_to_timestamp", "RVA 0x%x→0x%x 两侧都落进内嵌时间戳" % (va, vb)
    return "unclassified", "归不进易变字段表（section=%s）" % (",".join(sorted(hit)) or "?")


def compare(path_a: str, path_b: str):
    a = io.open(path_a, "rb").read()
    b = io.open(path_b, "rb").read()
    layout = PeLayout(a)
    # 两侧各自解析自己的布局，但表偏移取 A 的（同一份构建脚本产的两枚，布局同形；
    # 若 B 的偏移不同，说明链接器换了版本 ⇒ 这本身就是"生产码/构建链变了"的信号）。
    layout_b = PeLayout(b)
    if (layout.pe_off, layout.size_of_optional, layout.num_sections) != (
        layout_b.pe_off,
        layout_b.size_of_optional,
        layout_b.num_sections,
    ):
        raise ValueError("两枚产物的头结构不同（e_lfanew / optional 大小 / 节数）⇒ 构建链换了，本尺不适用")
    cv = codeview_windows(a)
    ts = [s for s in timestamp_spans(a) if is_timestamp_span(a, s)]
    rows = []
    for start, end in regions_between(a, b):
        kind, why = classify(a, b, start, end, layout, cv, ts)
        rows.append((start, end, kind, why, a[start:end], b[start:end]))
    total = sum(end - start for start, end, *_ in rows)
    counts = {}
    for _s, _e, kind, *_ in rows:
        counts[kind] = counts.get(kind, 0) + 1
    production = [k for k in counts if CLASS_OWNER[k] == PRODUCTION]
    return rows, total, counts, production


def render(path_a, path_b, rows, total, counts, production, limit=40):
    out = []
    out.append("A = %s" % path_a)
    out.append("B = %s" % path_b)
    out.append("差异区间 %d 处 / 合计 %d 字节" % (len(rows), total))
    for kind in sorted(counts):
        out.append("  %-28s %d 处  （%s）" % (kind, counts[kind], CLASS_OWNER[kind]))
    for idx, (start, end, kind, why, ba, bb) in enumerate(rows[:limit]):
        out.append(
            "  #%02d [0x%x,0x%x) %d 字节 %s | before=%s after=%s"
            % (idx, start, end, end - start, kind, ba[:16].hex(), bb[:16].hex())
        )
    if len(rows) > limit:
        out.append("  …（其余 %d 处未展开，但已计入上面各类计数）" % (len(rows) - limit))
    if production:
        out.append("[结论] 生产码字节有变化：%s ⇒ 权威轮必须在重建后的新字节上重跑（㊲）。" % ", ".join(sorted(production)))
    elif rows:
        out.append("[结论] 全部差异落在易变字段表内 ⇒ 生产码字节未变，浏览器轮次读数可沿用（仍需重构建把陈旧判据喂平）。")
    else:
        out.append("[结论] 两枚产物逐字节相同。")
    return "\n".join(out)


# --------------------------------------------------------------------------- 自检


def _synthetic_pe(payload: bytes, stamp: int = 0x65432100, text_pad: int = 16) -> bytes:
    """造一枚最小 PE：MZ + 对齐 + PE 头 + 两节（`.text` 与 `.rdata`），`.rdata` 里放 RSDS 与时间戳。

    所有偏移都由本函数自己算，判据读的是**它产出的形状**（前言 ㉓：夹具形状必须等于产出形状）。
    """
    rdata_file = 0x400
    text_file = 0x600
    cv_len = 24  # RSDS(4) + GUID(16) + Age(4)
    body_len = 20 + len(payload)  # 前置填充 16 + 指针 4 + payload 本体
    buf = bytearray(text_file + text_pad + 16)
    buf[0:2] = b"MZ"
    pe_off = 0x80
    struct.pack_into("<I", buf, 0x3C, pe_off)
    buf[pe_off : pe_off + 4] = b"PE\x00\x00"
    coff = pe_off + 4
    struct.pack_into("<H", buf, coff + 0, 0x8664)  # Machine
    struct.pack_into("<H", buf, coff + 2, 2)  # NumberOfSections
    struct.pack_into("<I", buf, coff + 4, stamp)  # TimeDateStamp
    struct.pack_into("<H", buf, coff + 16, 240)  # SizeOfOptionalHeader
    opt = coff + 20
    struct.pack_into("<H", buf, opt, 0x20B)  # PE32+
    struct.pack_into("<I", buf, opt + 64, 0x11223344)  # CheckSum
    sections = opt + 240
    payload_off = rdata_file + cv_len
    # .text（空壳，用来验"代码段有差异必须判生产码变了"）
    buf[sections : sections + 8] = b".text\x00\x00\x00"
    struct.pack_into("<I", buf, sections + 8, text_pad)
    struct.pack_into("<I", buf, sections + 12, 0x1000)
    struct.pack_into("<I", buf, sections + 16, text_pad)
    struct.pack_into("<I", buf, sections + 20, text_file)
    # .rdata（RSDS + 时间戳）
    sh2 = sections + 40
    buf[sh2 : sh2 + 8] = b".rdata\x00\x00"
    struct.pack_into("<I", buf, sh2 + 8, cv_len + body_len)
    struct.pack_into("<I", buf, sh2 + 12, 0x2000)
    struct.pack_into("<I", buf, sh2 + 16, cv_len + body_len)
    struct.pack_into("<I", buf, sh2 + 20, rdata_file)
    cv = rdata_file
    buf[cv : cv + 4] = b"RSDS"
    buf[cv + 4 : cv + 20] = bytes(range(16))
    struct.pack_into("<I", buf, cv + 20, 7)
    # 前置 16 字节填充 + 一枚指向时间戳的指针（RVA），然后才是 payload 本体
    # （指针必须放在字符串**之外**：塞进串里会把数字骨架打断，ts_spans 就空了——
    #   那是夹具形状不等于产出形状的那一条（前言 ㉓）在本工具上的自曝。）
    pre = bytes(16) + struct.pack("<I", 0x2000 + cv_len + 20 + _ts_offset_in(payload))
    body = pre + payload
    buf[payload_off : payload_off + len(body)] = body
    buf[text_file : text_file + text_pad] = b"\xcc" * text_pad
    return bytes(buf)


TS_TEXT = b"build_ts=20261102T093043.838 extra filler"


def _ts_offset_in(payload: bytes) -> int:
    """时间戳骨架在 payload 内的起点（数字段的首个位置）。"""
    for i, ch in enumerate(payload):
        if ch in ASCII_DIGITS:
            return i
    return 0



def _put(path, data):
    with io.open(path, "wb") as fh:
        fh.write(data)


def selftest() -> int:
    import tempfile

    legs = []

    def expect(name, cond, detail=""):
        legs.append((name, bool(cond), detail))

    base = _synthetic_pe(TS_TEXT)
    ts_spans = [s for s in timestamp_spans(base) if is_timestamp_span(base, s)]
    cv_windows = codeview_windows(base)
    # payload 里那枚指针的位置 = .rdata 的文件起点 + 64（RSDS 记录）+ 16（前置填充）
    layout = PeLayout(base)
    rdata = [s for s in layout.sections(base) if s[0] == ".rdata"][0]
    payload_file = rdata[1] + 24 + 16
    ptr_expect = struct.unpack_from("<I", base, payload_file)[0]

    def variant(mutate):
        buf = bytearray(base)
        mutate(buf)
        return bytes(buf)

    def run(a, b):
        rows, total, counts, production = compare_bytes(a, b)
        return rows, total, counts, production

    # ① 同一枚输入 ⇒ 0 区间、结论"未变"（正控：本尺不得凭空造差异）
    rows, total, counts, prod = run(base, base)
    expect("① 相同输入必须 0 区间且 total=0", rows == [] and total == 0, "rows=%d total=%d" % (len(rows), total))
    expect("①b 0 区间时生产码判定为空", prod == [], str(prod))

    # ② TimeDateStamp
    ts_range = layout.time_stamp_range()
    v = variant(lambda b: struct.pack_into("<I", b, ts_range[0], 0x99999999))
    rows, total, counts, prod = run(base, v)
    expect("② 改 TimeDateStamp 必须归 pe_time_date_stamp", list(counts) == ["pe_time_date_stamp"], str(list(counts)))
    expect("②b 且结论=生产码未变", prod == [] and total == 4, "prod=%s total=%d" % (prod, total))

    # ③ CheckSum
    ckr = layout.checksum_range()
    v = variant(lambda b: struct.pack_into("<I", b, ckr[0], 0))
    rows, total, counts, prod = run(base, v)
    expect("③ 改 CheckSum 必须归 pe_checksum", list(counts) == ["pe_checksum"], str(list(counts)))

    # ④ RSDS 的 GUID+age
    lo, hi = cv_windows[0]
    v = variant(lambda b: b.__setitem__(slice(lo, hi), bytes(20)))
    rows, total, counts, prod = run(base, v)
    expect("④ GUID+age 必须归 codeview_guid_age", list(counts) == ["codeview_guid_age"], str(list(counts)))
    expect("④b 结论=生产码未变", prod == [], str(prod))

    # ⑤ 内嵌时间戳串
    s0, s1 = ts_spans[0]
    v = variant(lambda b: b.__setitem__(slice(s0, s0 + 2), b"21"))
    rows, total, counts, prod = run(base, v)
    expect("⑤ 时间戳数字必须归 embedded_build_timestamp", list(counts) == ["embedded_build_timestamp"], str(list(counts)))

    # ⑥ 指向时间戳的指针（RVA 变一位）
    v = variant(lambda b: struct.pack_into("<I", b, payload_file, ptr_expect + 0))
    rows, total, counts, prod = run(base, v)
    expect("⑥a 指针不变 ⇒ 0 区间（正控：这一腿必须真在面上）", rows == [], str(len(rows)))
    v = variant(lambda b: struct.pack_into("<I", b, payload_file, ptr_expect + 4))
    rows, total, counts, prod = run(base, v)
    expect("⑥ 指针必须归 pointer_to_timestamp", list(counts) == ["pointer_to_timestamp"], str(list(counts)))

    # ⑦ `.text` 有任何差异 ⇒ 判生产码变了（反向腿：易变表不得把代码段洗白）
    text = [s for s in layout.sections(base) if s[0] == ".text"][0]
    v = variant(lambda b: b.__setitem__(text[1], 0x90))
    rows, total, counts, prod = run(base, v)
    expect("⑦ .text 改一字节必须判生产码变了", prod == ["code_section_changed"], str(prod))

    # ⑧ 归不进表的位置 ⇒ unclassified ⇒ 判生产码变了（fail-closed 的方向腿）
    pdata_off = rdata[1] + 24 + 16 + 4  # payload 里一个既非指针也非数字的字节
    v = variant(lambda b: b.__setitem__(pdata_off, (b[pdata_off] + 1) % 256))
    rows, total, counts, prod = run(base, v)
    expect("⑧ 非表内字节必须 unclassified 且判变了", "unclassified" in counts and prod, "%s %s" % (counts, prod))

    # ⑨ 计数与标签同源：各区间长度之和 == total（区间合并后仍守恒）
    rows, total, counts, prod = run(base, variant(lambda b: struct.pack_into("<I", b, ts_range[0], 7) or b.__setitem__(text[1], 0x90)))
    expect("⑨ Σ区间长度 == total", total == sum(e - s for s, e, *_ in rows), "total=%d" % total)
    expect("⑨b 两类同现时 .text 一类必须进判定", set(prod) == {"code_section_changed"}, str(prod))
    expect("⑨c 区间计数 == 各类计数之和", len(rows) == sum(counts.values()), "%s vs %d" % (counts, len(rows)))

    # ⑩ 输入坏了必须抛，而不是"0 区间 ⇒ 未变"
    bad = bytearray(base)
    bad[0:2] = b"XX"
    raised = ""
    try:
        compare_bytes(bytes(bad), base)
    except Exception as exc:  # noqa: BLE001
        raised = str(exc)
    expect("⑩ 非 PE 输入必须抛（不得读成没有差异）", "PE" in raised or "MZ" in raised, raised)

    # ⑪ 长度不同 ⇒ 抛（结构换了没法逐区间定性），且文案必须自带需要的动作
    raised = ""
    try:
        compare_bytes(base, base + b"\x00")
    except Exception as exc:  # noqa: BLE001
        raised = str(exc)
    expect(
        "⑪ 长度不同必须抛，并写明「旧的读数不作数 + 在新产物上重跑」",
        "长度不同" in raised and "权威读数" in raised and "重跑" in raised,
        raised,
    )

    # ⑫ 真实文件通道：把合成体落盘两次走 compare()，钉住"读盘/落盘"这条腿不是死代码
    with tempfile.TemporaryDirectory() as td:
        pa = os.path.join(td, "a.exe")
        pb = os.path.join(td, "b.exe")
        _put(pa, base)
        _put(pb, variant(lambda b: struct.pack_into("<I", b, ts_range[0], 0x12345678)))
        rows, total, counts, prod = compare(pa, pb)
        expect("⑫ 落盘读入与内存读入同结论", list(counts) == ["pe_time_date_stamp"] and prod == [], "%s %s" % (counts, prod))
        text_out = render(pa, pb, rows, total, counts, prod)
        expect("⑫b 结论文案点名易变类", "pe_time_date_stamp" in text_out and "生产码字节未变" in text_out, text_out[-60:])

    failed = [name for name, ok, detail in legs if not ok]
    detail_bits = []
    for name, ok, detail in legs:
        if not ok:
            detail_bits.append("%s ⇒ %s" % (name, detail or "<无详情>"))
    print("SYNTH_%s %d 条双向" % ("OK" if not failed else "FAIL", len(legs)))
    for line in detail_bits:
        print("  ✘ %s" % line)
    return 0 if not failed else 1


def compare_bytes(a: bytes, b: bytes):
    """与 compare() 同一套判定，只是输入来自内存（自检用，两条路不得各写一份）。"""
    layout = PeLayout(a)
    layout_b = PeLayout(b)
    if (layout.pe_off, layout.size_of_optional, layout.num_sections) != (
        layout_b.pe_off,
        layout_b.size_of_optional,
        layout_b.num_sections,
    ):
        raise ValueError("两枚产物的头结构不同（e_lfanew / optional 大小 / 节数）⇒ 构建链换了，本尺不适用")
    cv = codeview_windows(a)
    ts = [s for s in timestamp_spans(a) if is_timestamp_span(a, s)]
    rows = []
    for start, end in regions_between(a, b):
        kind, why = classify(a, b, start, end, layout, cv, ts)
        rows.append((start, end, kind, why, a[start:end], b[start:end]))
    total = sum(end - start for start, end, *_ in rows)
    counts = {}
    for _s, _e, kind, *_ in rows:
        counts[kind] = counts.get(kind, 0) + 1
    production = sorted({k for k in counts if CLASS_OWNER[k] == PRODUCTION})
    return rows, total, counts, production


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="两枚同源码产物的字节区域对账（易变字段 vs 生产码）")
    ap.add_argument("path_a", nargs="?")
    ap.add_argument("path_b", nargs="?")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.path_a or not args.path_b:
        print("[FATAL] 本体要两个产物路径（重建前的备份 + 重建后的 exe）")
        return 2
    try:
        rows, total, counts, production = compare(args.path_a, args.path_b)
    except Exception as exc:  # noqa: BLE001
        print("[FATAL] 判据输入坏了：%s" % exc)
        return 2
    print(render(args.path_a, args.path_b, rows, total, counts, production))
    return 0 if not production else 1


if __name__ == "__main__":
    sys.exit(main())
