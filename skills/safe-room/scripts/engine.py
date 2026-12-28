#!/usr/bin/env python3
"""
Clean-slate tri-jurisdiction (SG / HK / CN) bilingual legal desensitization engine
and lossless OOXML (.docx) masker & restorer for Lawrence Safe Rooms.

Zero resident memory: runs on-demand per handoff/restore command and exits cleanly.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import zipfile
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from lxml import etree

# ---------------------------------------------------------------------------
# 1. Mathematical Checksums (SG NRIC, SG UEN, HKID, CN USCC, CN Resident ID)
# ---------------------------------------------------------------------------


def validate_sg_nric(raw: str) -> bool:
    s = raw.strip().upper()
    if not re.match(r"^[STFGM]\d{7}[A-Z]$", s):
        return False
    weights = [2, 7, 6, 5, 4, 3, 2]
    total = sum(int(s[i + 1]) * weights[i] for i in range(7))
    if s[0] in ("T", "G"):
        total += 4
    elif s[0] == "M":
        total += 3
    rem = total % 11
    if s[0] in ("S", "T"):
        table = "JZIHGFEDCBA"
    elif s[0] == "M":
        table = "XWUTRQPNJLK"
    else:
        table = "XWUTRQPNMLK"
    return s[8] == table[rem]


def validate_sg_uen(raw: str) -> bool:
    s = raw.strip().upper()
    if re.match(r"^\d{9}[A-Z]$", s) and re.match(r"^(19|20)\d{2}", s):
        weights = [10, 8, 6, 4, 9, 7, 5, 3, 1]
        total = sum(int(s[i]) * weights[i] for i in range(9))
        return s[9] == "ZKCMDNERGWH"[total % 11]
    if re.match(r"^[TSR]\d{2}[A-Z]{2}\d{4}[A-Z]$", s):
        alpha = "ABCDEFGHJKLMNPQRSTUVWX0123456789"
        weights = [4, 3, 5, 3, 10, 2, 2, 5, 7]
        total = 0
        for i in range(9):
            idx = alpha.find(s[i])
            if idx < 0:
                return False
            total += idx * weights[i]
        check_idx = ((total - 5) % 11 + 11) % 11
        return s[9] == alpha[check_idx]
    return False


def validate_hkid(raw: str) -> bool:
    s = raw.strip().upper().replace("（", "(").replace("）", ")")
    m = re.match(r"^([A-Z]{1,2})(\d{6})\(([0-9A])\)$", s)
    if not m:
        return False
    prefix, digits, chk = m.group(1), m.group(2), m.group(3)
    check_val = 10 if chk == "A" else int(chk)
    if len(prefix) == 1:
        total = 36 * 9 + (ord(prefix[0]) - 55) * 8
    else:
        total = (ord(prefix[0]) - 55) * 9 + (ord(prefix[1]) - 55) * 8
    for i in range(6):
        total += int(digits[i]) * (7 - i)
    total += check_val
    return total % 11 == 0


def validate_cn_uscc(raw: str) -> bool:
    s = raw.strip().upper()
    if not re.match(r"^[0-9A-HJ-NPQRTUWXY]{18}$", s):
        return False
    chars = "0123456789ABCDEFGHJKLMNPQRTUWXY"
    weights = [1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28]
    total = sum(chars.index(s[i]) * weights[i] for i in range(17))
    expected = chars[(31 - (total % 31)) % 31]
    return s[17] == expected


def validate_cn_resident_id(raw: str) -> bool:
    s = raw.strip().upper()
    if not re.match(r"^[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[0-9X]$", s):
        return False
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    check_map = "10X98765432"
    total = sum(int(s[i]) * weights[i] for i in range(17))
    return s[17] == check_map[total % 11]


# ---------------------------------------------------------------------------
# 2. 1:1 Traditional/Simplified & Fullwidth Canonical Folding + Aho-Corasick
# ---------------------------------------------------------------------------

TRAD_TO_SIMP: Dict[str, str] = {
    "滙": "汇", "匯": "汇", "豐": "丰", "銀": "银", "陳": "陈", "偉": "伟", "頂": "顶",
    "環": "环", "投": "投", "資": "资", "國": "国", "際": "际", "華": "华", "遠": "远",
    "號": "号", "碼": "码", "證": "证", "業": "业", "記": "记", "東": "东", "灣": "湾",
    "龍": "龙", "門": "门", "廈": "厦", "樓": "楼", "張": "张", "黃": "黄", "許": "许",
    "鄭": "郑", "謝": "谢", "劉": "刘", "楊": "杨", "趙": "赵", "吳": "吴", "葉": "叶",
    "羅": "罗", "蘇": "苏", "盧": "卢", "蔣": "蒋", "鄧": "邓", "蕭": "萧", "賴": "赖",
    "鍾": "钟", "譚": "谭", "鄒": "邹", "馮": "冯", "歐": "欧", "陽": "阳", "馬": "马",
    "諸": "诸", "律": "师", "師": "师", "處": "处", "託": "托", "擔": "担", "責": "责",
    "償": "偿", "違": "违", "約": "约", "條": "条", "協": "协", "議": "议", "買": "买",
    "賣": "卖", "貸": "贷", "幣": "币", "實": "实", "際": "际", "總": "总", "監": "监",
    "執": "执", "團": "团", "創": "创", "興": "兴", "發": "发", "達": "达", "聯": "联",
    "網": "网", "絡": "络", "電": "电", "訊": "讯", "醫": "医", "藥": "药", "製": "制",
    "勝": "胜", "利": "利", "萬": "万", "億": "亿", "圓": "圆", "區": "区", "縣": "县",
    "鎮": "镇", "鄉": "乡", "島": "岛", "港": "港", "澳": "澳", "臺": "台", "亞": "亚",
}
# Fix accidental mapping typo above ("律": "律")
TRAD_TO_SIMP["律"] = "律"


def is_cjk(ch: str) -> bool:
    c = ord(ch)
    return 0x4E00 <= c <= 0x9FFF


def fold_char_1to1(ch: str) -> str:
    code = ord(ch)
    if 0xFF01 <= code <= 0xFF5E:
        return chr(code - 0xFEE0).lower()
    if code == 0x3000:
        return " "
    if ch in ("“", "”", "「", "」", "『", "』"):
        return '"'
    if ch in ("‘", "’"):
        return "'"
    if ch in TRAD_TO_SIMP:
        return TRAD_TO_SIMP[ch]
    return ch.lower()


def fold_string_1to1(s: str) -> str:
    return "".join(fold_char_1to1(c) for c in s)


class AhoCorasick:
    def __init__(self) -> None:
        self.next: List[Dict[str, int]] = [{}]
        self.fail: List[int] = [0]
        self.outs: List[List[Tuple[int, str, bool]]] = [[]]

    def add(self, pattern: str, token: str, is_latin: bool) -> None:
        if not pattern:
            return
        u = 0
        for ch in pattern:
            v = self.next[u].get(ch)
            if v is None:
                v = len(self.next)
                self.next.append({})
                self.fail.append(0)
                self.outs.append([])
                self.next[u][ch] = v
            u = v
        self.outs[u].append((len(pattern), token, is_latin))

    def build(self) -> None:
        q: deque[int] = deque()
        for v in self.next[0].values():
            self.fail[v] = 0
            q.append(v)
        while q:
            u = q.popleft()
            for ch, v in self.next[u].items():
                f = self.fail[u]
                while f > 0 and ch not in self.next[f]:
                    f = self.fail[f]
                nf = self.next[f].get(ch, 0)
                self.fail[v] = nf
                if self.outs[nf]:
                    self.outs[v] = self.outs[v] + self.outs[nf]
                q.append(v)

    def search(self, text: str) -> List[Tuple[int, int, str, bool]]:
        hits: List[Tuple[int, int, str, bool]] = []
        u = 0
        for i, ch in enumerate(text):
            while u > 0 and ch not in self.next[u]:
                u = self.fail[u]
            u = self.next[u].get(ch, 0)
            for plen, token, is_latin in self.outs[u]:
                hits.append((i - plen + 1, i + 1, token, is_latin))
        return hits


# ---------------------------------------------------------------------------
# 3. Legal Vocabulary Guards & MatterVault
# ---------------------------------------------------------------------------

LEGAL_ROLE_WORDS: Set[str] = {
    "vendor", "vendors", "purchaser", "purchasers", "seller", "sellers",
    "buyer", "buyers", "borrower", "borrowers", "lender", "lenders",
    "guarantor", "guarantors", "company", "target", "target company",
    "group", "group companies", "agreement", "facility", "agent",
    "chargor", "chargee", "claimant", "defendant", "plaintiff", "respondent",
    "receiving party", "disclosing party", "party", "parties", "shares",
    "sale shares", "completion", "closing", "losses", "claim", "claims",
    "indemnified party", "indemnifying party", "landlord", "tenant",
    "employer", "contractor", "subcontractor", "licensor", "licensee",
    "甲方", "乙方", "丙方", "丁方", "买方", "卖方", "收购方", "转让方", "受让方",
    "借款人", "贷款人", "担保人", "保证人", "目标公司", "标的公司", "本公司",
    "公司", "集团", "本协议", "本合同", "各方", "双方", "一方", "披露方", "接收方",
    "发包人", "承包人", "分包人", "总包方", "分包方", "出租人", "承租人",
}

GENERIC_DESCRIPTOR_WORDS: Set[str] = {
    "holdings", "holding", "investments", "investment", "capital", "trading",
    "international", "partners", "partner", "group", "enterprise", "enterprises",
    "technology", "technologies", "management", "services", "pacific", "china",
    "asia", "global", "standard", "eastern", "western", "northern", "southern",
    "hong", "kong", "singapore", "shenzhen", "shanghai", "beijing", "bank",
    "digital", "industrial", "commercial", "development", "properties", "property",
    "ventures", "solutions", "consulting", "logistics", "marine", "energy",
}

PUBLIC_LEGAL_ALLOWLIST: Set[str] = {
    "singapore", "hong kong", "high court", "high court of singapore",
    "court of appeal", "district court", "siac", "hkiac", "cietac",
    "singapore international arbitration centre",
    "hong kong international arbitration centre",
    "companies act", "companies ordinance", "contracts (rights of third parties) act",
    "acra", "hkex", "sgx", "mas", "monetary authority of singapore",
    "inland revenue authority of singapore", "hong kong special administrative region",
    "republic of singapore", "people's republic of china",
    "香港国际仲裁中心", "新加坡国际仲裁中心", "中国国际经济贸易仲裁委员会",
    "香港特别行政区", "中华人民共和国", "新加坡共和国",
}

CJK_NON_NAME_WORDS: Set[str] = {
    "买方", "卖方", "甲方", "乙方", "丙方", "代表", "本人", "签字", "盖章", "签署",
    "同意", "承担", "责任", "公司", "银行", "协议", "合同", "条款", "违约", "赔偿",
    "连带", "保证", "担保", "董事", "股东", "个人", "全部", "上限", "金额", "币种",
    "日期", "地址", "电话", "邮箱", "账户", "账号", "香港", "深圳", "上海", "北京",
}

TOKEN_PATTERN = re.compile(
    r"(?:\[|【)\s*((?:ORG|PER|ID|LOC|TEL|MAIL|BANK|CODE)_\d+(?:_[A-Z0-9]+)*)\s*(?:\]|】)"
)


def resolve_non_overlapping(
    spans: List[Tuple[int, int, str]]
) -> List[Tuple[int, int, str]]:
    # Sort by start asc, then length desc (longest match wins)
    spans_sorted = sorted(spans, key=lambda x: (x[0], -(x[1] - x[0])))
    kept: List[Tuple[int, int, str]] = []
    for s in spans_sorted:
        if s[0] >= s[1]:
            continue
        if kept and s[0] < kept[-1][1]:
            continue
        kept.append(s)
    return kept


@dataclass
class SurfaceEntry:
    text: str
    canonical: str
    token: str
    tag: str = ""


@dataclass
class EntityGroup:
    id: str
    kind: str
    n: int
    role: Optional[str] = None
    surfaces: List[SurfaceEntry] = field(default_factory=list)


class MatterVault:
    def __init__(self, matter_id: str) -> None:
        self.matter_id = matter_id
        self.seq: Dict[str, int] = {
            "ORG": 0, "PER": 0, "ID": 0, "LOC": 0, "TEL": 0, "MAIL": 0, "BANK": 0, "CODE": 0
        }
        self.entities: List[EntityGroup] = []
        self.token_to_original: Dict[str, str] = {}
        self.canonical_to_group: Dict[str, EntityGroup] = {}
        self.ambiguous_candidates: Dict[str, int] = {}
        self.ignored_candidates: Set[str] = set()
        self._ac1: Optional[AhoCorasick] = None
        self._ac_cjk: Optional[AhoCorasick] = None
        self._dirty: bool = True

    def register_group(
        self,
        kind: str,
        surfaces: List[Dict[str, str]],
        role: Optional[str] = None,
    ) -> Optional[EntityGroup]:
        valid_surfaces = []
        for s in surfaces:
            clean = re.sub(r"\s+", " ", s.get("text", "")).strip()
            if len(clean) < 2:
                continue
            can = fold_string_1to1(clean)
            if can in LEGAL_ROLE_WORDS or can in PUBLIC_LEGAL_ALLOWLIST or can in self.ignored_candidates:
                continue
            valid_surfaces.append((clean, can, s.get("tag", "")))
        if not valid_surfaces:
            return None

        group: Optional[EntityGroup] = None
        for _, can, _ in valid_surfaces:
            if can in self.canonical_to_group:
                group = self.canonical_to_group[can]
                break

        if group is None:
            self.seq[kind] = self.seq.get(kind, 0) + 1
            n = self.seq[kind]
            group = EntityGroup(id=f"{kind}_{n}", kind=kind, n=n, role=role)
            self.entities.append(group)
        elif role and not group.role:
            group.role = role

        for clean, can, tag in valid_surfaces:
            if can in self.canonical_to_group:
                continue
            suffix = f"_{tag}" if tag else ""
            token = f"[{group.id}{suffix}]"
            if token in self.token_to_original and self.token_to_original[token] != clean:
                idx = 2
                while f"[{group.id}{suffix}_{idx}]" in self.token_to_original:
                    idx += 1
                token = f"[{group.id}{suffix}_{idx}]"
            entry = SurfaceEntry(text=clean, canonical=can, token=token, tag=tag)
            group.surfaces.append(entry)
            self.token_to_original[token] = clean
            self.canonical_to_group[can] = group
            self._dirty = True
        return group

    def _rebuild(self) -> None:
        if not self._dirty:
            return
        ac1 = AhoCorasick()
        ac_cjk = AhoCorasick()
        for g in self.entities:
            for s in g.surfaces:
                is_latin = bool(re.match(r"^[a-z0-9]", s.canonical))
                ac1.add(s.canonical, s.token, is_latin)
                cjk_only = "".join(ch for ch in s.canonical if is_cjk(ch))
                no_space = re.sub(r"\s+", "", s.canonical)
                if len(cjk_only) >= 2 and len(cjk_only) == len(no_space):
                    ac_cjk.add(cjk_only, s.token, False)
        ac1.build()
        ac_cjk.build()
        self._ac1 = ac1
        self._ac_cjk = ac_cjk
        self._dirty = False

    def match_spans(self, text: str) -> List[Tuple[int, int, str]]:
        if not text:
            return []
        self._rebuild()
        assert self._ac1 is not None and self._ac_cjk is not None
        folded = fold_string_1to1(text)

        # Protect already-masked tokens [ORG_1] from re-matching inside brackets
        existing_tokens: List[Tuple[int, int]] = [
            (m.start(), m.end()) for m in TOKEN_PATTERN.finditer(text)
        ]

        def overlaps_existing(st: int, ed: int) -> bool:
            for ts, te in existing_tokens:
                if st < te and ed > ts:
                    return True
            return False

        raw_hits: List[Tuple[int, int, str]] = []
        for start, end, token, is_latin in self._ac1.search(folded):
            if overlaps_existing(start, end):
                continue
            if is_latin:
                prev_ch = folded[start - 1] if start > 0 else " "
                next_ch = folded[end] if end < len(folded) else " "
                if prev_ch.isalnum() or next_ch.isalnum():
                    continue
            raw_hits.append((start, end, token))

        # Stream 2: spaced CJK signature blocks (e.g. "陳  偉  明")
        cjk_chars: List[str] = []
        orig_idx: List[int] = []
        for idx, ch in enumerate(folded):
            if is_cjk(ch):
                cjk_chars.append(ch)
                orig_idx.append(idx)
        if len(cjk_chars) >= 2:
            for c_start, c_end, token, _ in self._ac_cjk.search("".join(cjk_chars)):
                real_start = orig_idx[c_start]
                real_end = orig_idx[c_end - 1] + 1
                if overlaps_existing(real_start, real_end):
                    continue
                slice_str = text[real_start:real_end]
                if re.match(r"^[\u4e00-\u9fff\s]+$", slice_str):
                    raw_hits.append((real_start, real_end, token))

        return resolve_non_overlapping(raw_hits)

    def mask_text(self, text: str) -> str:
        spans = self.match_spans(text)
        if not spans:
            return text
        parts: List[str] = []
        pos = 0
        for st, ed, tok in spans:
            parts.append(text[pos:st])
            parts.append(tok)
            pos = ed
        parts.append(text[pos:])
        return "".join(parts)

    def find_unknown_tokens(self, text: str) -> List[str]:
        unknown: Set[str] = set()
        for m in TOKEN_PATTERN.finditer(text):
            key = f"[{m.group(1)}]"
            if key not in self.token_to_original:
                unknown.add(key)
        return sorted(unknown)

    def restore_text(self, text: str) -> Tuple[str, int]:
        count = 0

        def _repl(m: re.Match) -> str:
            nonlocal count
            key = f"[{m.group(1)}]"
            if key in self.token_to_original:
                count += 1
                return self.token_to_original[key]
            return m.group(0)

        return TOKEN_PATTERN.sub(_repl, text), count

    def summary_counts(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for g in self.entities:
            counts[g.kind] = counts.get(g.kind, 0) + 1
        return counts

    def to_dict(self) -> dict:
        return {
            "matterId": self.matter_id,
            "seq": self.seq,
            "ambiguousCandidates": self.ambiguous_candidates,
            "ignoredCandidates": sorted(self.ignored_candidates),
            "entities": [
                {
                    "id": g.id,
                    "kind": g.kind,
                    "n": g.n,
                    "role": g.role,
                    "surfaces": [
                        {
                            "text": s.text,
                            "canonical": s.canonical,
                            "token": s.token,
                            "tag": s.tag,
                        }
                        for s in g.surfaces
                    ],
                }
                for g in self.entities
            ],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "MatterVault":
        v = cls(data["matterId"])
        v.seq.update(data.get("seq", {}))
        v.ambiguous_candidates = dict(data.get("ambiguousCandidates", {}))
        v.ignored_candidates = set(data.get("ignoredCandidates", []))
        for gd in data.get("entities", []):
            g = EntityGroup(
                id=gd["id"],
                kind=gd["kind"],
                n=gd["n"],
                role=gd.get("role"),
            )
            for sd in gd.get("surfaces", []):
                entry = SurfaceEntry(
                    text=sd["text"],
                    canonical=sd["canonical"],
                    token=sd["token"],
                    tag=sd.get("tag", ""),
                )
                g.surfaces.append(entry)
                v.token_to_original[entry.token] = entry.text
                v.canonical_to_group[entry.canonical] = g
            v.entities.append(g)
        v._dirty = True
        return v


# ---------------------------------------------------------------------------
# 4. Bilingual Entity Seeding (SG / HK / CN Common-Law & Civil-Law Contracts)
# ---------------------------------------------------------------------------

CORP_STOP_PREFIX = re.compile(
    r"^(?:In|For|Of|By|To|Against|Between|And|Or|Under|From|With|At|As|On)\s+"
)


def derive_safe_english_stems(full_name: str, doc_folded: str, vault: MatterVault) -> List[str]:
    stripped = re.sub(
        r"\s*\((?:Hong Kong|HK|Singapore|SG|BVI|Cayman|PRC|China|Shenzhen|Shanghai)\)\s*",
        " ",
        full_name,
        flags=re.IGNORECASE,
    )
    stripped = re.sub(
        r"\b(?:Pte\.?\s*Ltd\.?|Private\s+Limited|Sdn\.?\s*Bhd\.?|Company\s+Limited|Limited|Ltd\.?|LLP|Inc\.?|Corp\.?|PLC|B\.V\.)\b\.?",
        "",
        stripped,
        flags=re.IGNORECASE,
    )
    stripped = re.sub(r"\s+", " ", stripped).strip(" ,.-")
    words = [w for w in stripped.split(" ") if w]
    stems: List[str] = []
    if len(words) >= 2:
        stems.append(stripped)

    core = list(words)
    while len(core) > 1 and core[-1].lower() in GENERIC_DESCRIPTOR_WORDS:
        core.pop()
    # Also check distinctive core after stripping leading geographic words (e.g. "China Pacific" -> "Pacific")
    lead_trimmed = list(core)
    GEO_PREFIXES = {"china", "asia", "hong", "kong", "singapore", "shenzhen", "shanghai", "beijing"}
    while len(lead_trimmed) > 1 and lead_trimmed[0].lower() in GEO_PREFIXES:
        lead_trimmed.pop(0)

    head = core[0] if core else ""
    head_low = head.lower()
    is_distinctive = (
        len(head) >= 4
        and head_low not in GENERIC_DESCRIPTOR_WORDS
        and head_low not in LEGAL_ROLE_WORDS
        and head_low not in PUBLIC_LEGAL_ALLOWLIST
    )
    if is_distinctive:
        stems.append(" ".join(core))
        if len(words) > len(core):
            stems.append(" ".join(words[: len(core) + 1]))
    else:
        cand_word = lead_trimmed[0] if lead_trimmed else head
        cand_low = cand_word.lower()
        if len(cand_word) >= 3 and cand_low not in LEGAL_ROLE_WORDS and cand_low not in GEO_PREFIXES:
            cnt = len(re.findall(rf"(?<![a-z]){re.escape(cand_low)}(?![a-z])", doc_folded))
            if cnt > 0 and cand_word not in vault.ignored_candidates:
                vault.ambiguous_candidates[cand_word] = cnt

    out: List[str] = []
    for st in stems:
        if st != full_name and fold_string_1to1(st) in doc_folded and st not in out:
            out.append(st)
    return out


def derive_safe_chinese_stem(zh_full: str, doc_folded: str) -> Optional[str]:
    stem = re.sub(r"[（(][^）)]+[）)]", "", zh_full)
    stem = re.sub(r"^(?:香港|新加坡|深圳|深圳市|上海|上海市|北京|北京市|广东|广州|中国)", "", stem)
    stem = re.sub(
        r"(?:国际|國際|环球|環球|控股|投资|投資|科技|实业|實業|商贸|管理|咨询|发展|發展|私人|股份|有限责任|有限|集团|集團|公司|银行|銀行|律师事务所|律師事務所)+$",
        "",
        stem,
    )
    if 2 <= len(stem) <= 6:
        can = fold_string_1to1(stem)
        if can not in LEGAL_ROLE_WORDS and can not in CJK_NON_NAME_WORDS and can in doc_folded:
            return stem
    return None


def seed_vault_from_text(doc_text: str, vault: MatterVault) -> None:
    if not doc_text:
        return
    doc_folded = fold_string_1to1(doc_text)

    # 1. Registry & personal IDs with checksum verification
    for m in re.finditer(r"(?<![A-Za-z0-9])([STFGM]\d{7}[A-Z])(?![A-Za-z0-9])", doc_text, re.I):
        if validate_sg_nric(m.group(1)):
            vault.register_group("ID", [{"text": m.group(1)}], role="SG NRIC")

    for m in re.finditer(
        r"(?<![A-Za-z0-9])(\d{9}[A-Z]|[TSR]\d{2}[A-Z]{2}\d{4}[A-Z])(?![A-Za-z0-9])",
        doc_text,
    ):
        if validate_sg_uen(m.group(1)):
            vault.register_group("ID", [{"text": m.group(1)}], role="SG UEN")

    for m in re.finditer(
        r"(?<![A-Za-z0-9])([A-Z]{1,2}\d{6}[\(（][0-9A][\)）])", doc_text, re.I
    ):
        if validate_hkid(m.group(1)):
            vault.register_group("ID", [{"text": m.group(1)}], role="HKID")

    for m in re.finditer(r"(?<![A-Za-z0-9])([0-9A-HJ-NPQRTUWXY]{18})(?![A-Za-z0-9])", doc_text):
        cand = m.group(1)
        if validate_cn_resident_id(cand):
            vault.register_group("ID", [{"text": cand}], role="CN ID")
        elif validate_cn_uscc(cand):
            vault.register_group("ID", [{"text": cand}], role="CN USCC")

    for m in re.finditer(
        r"(?:BRN|CR\s*No\.?|Company\s+No\.?|商業登記證號碼|商业登记证号码|公司註冊編號|注册号)\s*[:：#]?\s*([A-Z0-9-]{7,15})",
        doc_text,
        re.I,
    ):
        vault.register_group("ID", [{"text": m.group(1)}], role="BRN/CR")

    for m in re.finditer(
        r"(?:Passport\s+No\.?|护照号码|護照號碼)\s*[:：#]?\s*([A-Z]{1,2}\d{7,9})",
        doc_text,
        re.I,
    ):
        vault.register_group("ID", [{"text": m.group(1)}], role="Passport")

    # 2. Bank accounts, emails, phone numbers, street addresses
    for m in re.finditer(
        r"(?:Account\s+No\.?|A/C\s+No\.?|银行账号|銀行賬號|账号|賬戶號碼)\s*[:：#]?\s*([0-9]{3,4}[-\s]?[0-9]{4,6}[-\s]?[0-9]{2,6})",
        doc_text,
        re.I,
    ):
        vault.register_group("BANK", [{"text": m.group(1).strip()}], role="Bank Account")

    for m in re.finditer(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", doc_text):
        vault.register_group("MAIL", [{"text": m.group(0)}])

    for m in re.finditer(
        r"(?:\+(?:65|852|86)[\s-]?)?(?:1[3-9]\d[\s-]?\d{4}[\s-]?\d{4}|[235689]\d{3}[\s-]\d{4})\b",
        doc_text,
    ):
        vault.register_group("TEL", [{"text": m.group(0)}])

    # English & Chinese formal postal/office addresses
    for m in re.finditer(
        r"\b(?:\d{1,4}\s+[A-Z][A-Za-z]+\s+(?:Boulevard|Road|Street|Avenue|Place|Drive|Lane|Way|Quay)(?:,\s*#[0-9-]+)?(?:,\s*[A-Z][A-Za-z0-9 ]+(?:Tower|Centre|Center|Building|Plaza)\s*[0-9A-Z]*)?(?:,\s*(?:Singapore\s+\d{6}|Central,\s*Hong\s*Kong|Hong\s*Kong))?)",
        doc_text,
    ):
        if len(m.group(0)) >= 18:
            vault.register_group("LOC", [{"text": m.group(0).strip()}])

    for m in re.finditer(
        r"(?:地址|住所|注册地|註冊地址|Address)\s*[:：]\s*([^\n；;。]{8,65})",
        doc_text,
        re.I,
    ):
        addr = m.group(1).strip(" ,.;，。；")
        if len(addr) >= 8:
            vault.register_group("LOC", [{"text": addr}])

    # 3. English Corporate Entities (+ optional paired Chinese corporate name)
    corp_re = re.compile(
        r"\b([A-Z][A-Za-z0-9&.'-]*(?:\s+(?:[A-Z][A-Za-z0-9&.'-]*|\([A-Za-z ]+\)|and|of)){0,8}\s+"
        r"(?:PTE\.?\s*LTD\.?|Pte\.?\s*Ltd\.?|PRIVATE\s+LIMITED|Private\s+Limited|"
        r"COMPANY\s+LIMITED|Company\s+Limited|SDN\.?\s*BHD\.?|Sdn\.?\s*Bhd\.?|"
        r"LIMITED|Limited|LTD\.?|Ltd\.?|LLP|INC\.?|Inc\.?|CORP\.?|Corp\.?))"
        r"(?:\s*[\(（]([\u4e00-\u9fff（）()]{3,32})[\)）])?"
    )
    for m in corp_re.finditer(doc_text):
        en_full = CORP_STOP_PREFIX.sub("", m.group(1)).strip()
        if en_full.lower() in PUBLIC_LEGAL_ALLOWLIST:
            continue
        surfaces: List[Dict[str, str]] = [{"text": en_full}]
        if m.group(2):
            zh_name = m.group(2).strip()
            surfaces.append({"text": zh_name, "tag": "ZH"})
            zh_stem = derive_safe_chinese_stem(zh_name, doc_folded)
            if zh_stem:
                surfaces.append({"text": zh_stem, "tag": "ZH_SHORT"})
        for st in derive_safe_english_stems(en_full, doc_folded, vault):
            surfaces.append({"text": st, "tag": "SHORT"})

        tail = doc_text[m.end() : m.end() + 240]
        qm = re.search(
            r'\(\s*(?:the\s+|hereinafter\s+referred\s+to\s+as\s+|下称|以下稱|简称|簡稱)?\s*["“「『]([A-Za-z0-9\u4e00-\u9fff ]{2,25})["”」』]\s*\)',
            tail,
            re.I,
        )
        role = None
        if qm:
            q_term = qm.group(1).strip()
            if fold_string_1to1(q_term) in LEGAL_ROLE_WORDS:
                role = q_term
            else:
                surfaces.append({"text": q_term, "tag": "ALIAS"})
        vault.register_group("ORG", surfaces, role=role)

    # 4. Standalone Chinese Corporate Entities (Simplified + Traditional)
    zh_corp_re = re.compile(
        r"([\u4e00-\u9fff]{2,16}(?:[（(][\u4e00-\u9fff]{2,8}[）)])?[\u4e00-\u9fff]{0,12}"
        r"(?:私人有限公司|股份有限公司|有限责任公司|集團有限公司|集团有限公司|有限公司|"
        r"合伙企业[（(]有限合伙[）)]|律师事务所|律師事務所))"
    )
    for m in zh_corp_re.finditer(doc_text):
        zh_full = re.sub(r"^(?:由|与|與|向|和|及|对|對|为|為|指|系|即|包括|甲方|乙方|丙方|买方|卖方|買方|賣方)", "", m.group(1)).strip()
        if len(zh_full) < 5 or fold_string_1to1(zh_full) in LEGAL_ROLE_WORDS:
            continue
        surfaces = [{"text": zh_full}]
        zh_stem = derive_safe_chinese_stem(zh_full, doc_folded)
        if zh_stem:
            surfaces.append({"text": zh_stem, "tag": "SHORT"})
        tail = doc_text[m.end() : m.end() + 100]
        qm = re.search(
            r'[（(]\s*(?:下称|以下稱|以下简称|以下簡稱|简称|簡稱)?\s*["“「『]([\u4e00-\u9fffA-Za-z0-9]{2,15})["”」』]\s*[）)]',
            tail,
        )
        role = None
        if qm:
            q_term = qm.group(1).strip()
            if fold_string_1to1(q_term) in LEGAL_ROLE_WORDS:
                role = q_term
            else:
                surfaces.append({"text": q_term, "tag": "ALIAS"})
        vault.register_group("ORG", surfaces, role=role)

    # 5. Bilingual Person Names
    # 5a. Honorific English + optional Chinese name in parentheses
    hon_re = re.compile(
        r"\b(?:Mr\.?|Ms\.?|Mrs\.?|Dr\.?|Madam)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,4})"
        r"(?:\s*[\(（]([\u4e00-\u9fff]{2,5})[\)）])?"
    )
    for m in hon_re.finditer(doc_text):
        en_person = m.group(1).strip()
        surfaces = [{"text": en_person}]
        en_parts = en_person.split()
        if len(en_parts) >= 3:
            # Also register 2-word given+family prefix (e.g. "David Tan" from "David Tan Wei Ming")
            short_en = f"{en_parts[0]} {en_parts[1]}"
            if fold_string_1to1(short_en) in doc_folded:
                surfaces.append({"text": short_en, "tag": "SHORT"})
        if m.group(2):
            surfaces.append({"text": m.group(2).strip(), "tag": "ZH"})
        vault.register_group("PER", surfaces)

    # 5b. SG / MY patronymics (S/O, D/O, BIN, BINTE) — Capitalized name tokens only so lowercase verbs ("irrevocably") are never swallowed
    pat_re = re.compile(
        r"\b([A-Z][A-Za-z'-]*(?:\s+[A-Z][A-Za-z'-]*){0,2}\s+(?:S/O|D/O|s/o|d/o|BIN|BINTE|bin|binte|A/L|A/P|a/l|a/p)\s+[A-Z][A-Za-z'-]*(?:\s+[A-Z][A-Za-z'-]*){0,2})\b"
    )
    for m in pat_re.finditer(doc_text):
        cleaned = re.sub(r"^(?:And|Or|By|With|Between)\s+", "", m.group(1)).strip()
        if len(cleaned) >= 6:
            vault.register_group("PER", [{"text": cleaned}])

    # 5c. Chinese role-anchored person names
    zh_role_per_re = re.compile(
        r"(?:法定代表人|实际控制人|實際控制人|实控人|實控人|个人担保人|個人擔保人|连带保证人|連帶保證人|"
        r"担保人|擔保人|保证人|保證人|执行董事|董事|授权代表|授權代表|签字人|簽字人|联系人|聯絡人)"
        r"\s*[:：为系指]?\s*([\u4e00-\u9fff]{2,4})"
    )
    for m in zh_role_per_re.finditer(doc_text):
        cand = m.group(1).strip()
        if cand not in CJK_NON_NAME_WORDS and fold_string_1to1(cand) not in LEGAL_ROLE_WORDS:
            vault.register_group("PER", [{"text": cand}])

    for m in re.finditer(r"([\u4e00-\u9fff]{2,3})(?:先生|女士)", doc_text):
        cand = m.group(1).strip()
        if cand not in CJK_NON_NAME_WORDS and fold_string_1to1(cand) not in LEGAL_ROLE_WORDS:
            vault.register_group("PER", [{"text": cand}])

    # 6. Project codenames: mask by default (fail-safe!) rather than leaving unmasked before turn 1
    for m in re.finditer(r"\bProject\s+([A-Z][A-Za-z0-9_-]{2,20})\b", doc_text):
        full_proj = m.group(0).strip()
        vault.register_group("CODE", [{"text": full_proj}], role="项目代号")


# ---------------------------------------------------------------------------
# 5. Lossless OOXML (.docx) Full-Package Extraction, Masking & Restoration
# ---------------------------------------------------------------------------

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
TEXT_TAGS = {f"{{{W_NS}}}t", f"{{{W_NS}}}delText"}
RUN_CONTAINER_TAGS = {
    f"{{{W_NS}}}p",
    f"{{{W_NS}}}ins",
    f"{{{W_NS}}}del",
    f"{{{W_NS}}}hyperlink",
    f"{{{W_NS}}}sdtContent",
}


def _is_word_xml_part(name: str) -> bool:
    return (
        name == "word/document.xml"
        or name.startswith("word/header")
        or name.startswith("word/footer")
        or name in ("word/comments.xml", "word/footnotes.xml", "word/endnotes.xml")
    ) and name.endswith(".xml")


def extract_docx_all_text(docx_path: Path) -> str:
    chunks: List[str] = []
    with zipfile.ZipFile(docx_path, "r") as zf:
        for name in zf.namelist():
            if not _is_word_xml_part(name):
                continue
            root = etree.fromstring(zf.read(name))
            for p in root.iter(f"{{{W_NS}}}p"):
                texts = [t.text for t in p.iter() if t.tag in TEXT_TAGS and t.text]
                if texts:
                    chunks.append("".join(texts))
    full_text = "\n".join(chunks).strip()
    if len(full_text) < 10:
        raise ValueError(
            f"文件 {docx_path.name} 未提取到有效可编辑文本（可能是纯图片扫描件或加密文档），为防漏脱敏已拒绝放行。"
        )
    return full_text


def _collect_text_nodes_in_container(container: etree._Element) -> List[etree._Element]:
    """Collect text nodes inside a container's direct/run descendants without crossing nested containers."""
    nodes: List[etree._Element] = []

    def _walk(el: etree._Element, is_root: bool = False) -> None:
        if not is_root and el.tag in RUN_CONTAINER_TAGS:
            return
        if el.tag in TEXT_TAGS:
            nodes.append(el)
            return
        for child in el:
            _walk(child, False)

    _walk(container, True)
    return nodes


def _apply_replacements_to_nodes(
    t_nodes: List[etree._Element],
    replacements: List[Tuple[int, int, str]],
) -> int:
    """
    Replace character spans [start, end) -> new_text across coalesced <w:t>/<w:delText> runs,
    preserving run formatting (<w:rPr>) on the anchor run.
    """
    if not t_nodes or not replacements:
        return 0

    node_texts = [n.text or "" for n in t_nodes]
    offsets: List[Tuple[int, int]] = []
    cur = 0
    for txt in node_texts:
        offsets.append((cur, cur + len(txt)))
        cur += len(txt)

    # Apply from right to left so earlier offsets never shift
    applied = 0
    for st, ed, rep in reversed(replacements):
        touched: List[int] = [
            idx
            for idx, (ns, ne) in enumerate(offsets)
            if ns < ed and ne > st
        ]
        if not touched:
            continue
        first_idx = touched[0]
        last_idx = touched[-1]
        first_ns, _ = offsets[first_idx]
        last_ns, _ = offsets[last_idx]

        prefix = node_texts[first_idx][: max(0, st - first_ns)]
        suffix = node_texts[last_idx][max(0, ed - last_ns) :]

        if first_idx == last_idx:
            node_texts[first_idx] = prefix + rep + suffix
        else:
            node_texts[first_idx] = prefix + rep
            for mid_idx in touched[1:-1]:
                node_texts[mid_idx] = ""
            node_texts[last_idx] = suffix

        # Recompute offsets after mutation (safe even if subsequent spans are strictly left)
        cur2 = 0
        offsets = []
        for txt in node_texts:
            offsets.append((cur2, cur2 + len(txt)))
            cur2 += len(txt)
        applied += 1

    for idx, n in enumerate(t_nodes):
        new_val = node_texts[idx]
        n.text = new_val
        if new_val.startswith(" ") or new_val.endswith(" "):
            n.set(XML_SPACE, "preserve")

    return applied


def _scrub_doc_props(xml_bytes: bytes, part_name: str) -> bytes:
    try:
        root = etree.fromstring(xml_bytes)
    except Exception:
        return xml_bytes
    scrub_local_names = {
        "creator", "lastModifiedBy", "title", "subject", "description",
        "keywords", "Company", "Manager",
    }
    for el in root.iter():
        local = etree.QName(el).localname if isinstance(el.tag, str) else ""
        if local in scrub_local_names and el.text:
            el.text = "SafeRoom" if local in ("creator", "lastModifiedBy") else ""
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def mask_docx_file(src_path: Path, dst_path: Path, vault: MatterVault) -> int:
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    total_replacements = 0
    with zipfile.ZipFile(src_path, "r") as zin, zipfile.ZipFile(
        dst_path, "w", zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename in ("docProps/core.xml", "docProps/app.xml"):
                zout.writestr(item, _scrub_doc_props(raw, item.filename))
                continue
            if not _is_word_xml_part(item.filename):
                zout.writestr(item, raw)
                continue

            root = etree.fromstring(raw)
            # First pass: direct run containers
            for container in root.iter():
                if container.tag not in RUN_CONTAINER_TAGS:
                    continue
                t_nodes = _collect_text_nodes_in_container(container)
                if not t_nodes:
                    continue
                combined = "".join(n.text or "" for n in t_nodes)
                spans = vault.match_spans(combined)
                if spans:
                    total_replacements += _apply_replacements_to_nodes(t_nodes, spans)

            # Second pass: full-paragraph coalesced sweep (catches entities split across <w:ins>/<w:hyperlink> boundary)
            for p in root.iter(f"{{{W_NS}}}p"):
                all_t = [n for n in p.iter() if n.tag in TEXT_TAGS]
                if not all_t:
                    continue
                combined = "".join(n.text or "" for n in all_t)
                spans = vault.match_spans(combined)
                if spans:
                    total_replacements += _apply_replacements_to_nodes(all_t, spans)

            # Mask comment author attributes in word/comments.xml so reviewer names don't leak!
            if item.filename == "word/comments.xml":
                author_attr = f"{{{W_NS}}}author"
                initials_attr = f"{{{W_NS}}}initials"
                for c_el in root.iter(f"{{{W_NS}}}comment"):
                    if author_attr in c_el.attrib:
                        c_el.attrib[author_attr] = vault.mask_text(c_el.attrib[author_attr])
                    if initials_attr in c_el.attrib:
                        c_el.attrib[initials_attr] = "SR"

            zout.writestr(
                item, etree.tostring(root, xml_declaration=True, encoding="UTF-8")
            )
    return total_replacements


def restore_docx_file(src_path: Path, dst_path: Path, vault: MatterVault) -> Tuple[int, List[str]]:
    """
    Restore all [ORG_x]/[PER_x]/... tokens in a reviewed .docx (including Word comments and redlines).
    Returns (restored_count, unknown_tokens). Refuses to leave unknown tokens silently!
    """
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    restored_count = 0
    unknown_tokens: Set[str] = set()

    with zipfile.ZipFile(src_path, "r") as zin, zipfile.ZipFile(
        dst_path, "w", zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if not _is_word_xml_part(item.filename):
                zout.writestr(item, raw)
                continue

            root = etree.fromstring(raw)

            def _restore_node_group(nodes: List[etree._Element]) -> None:
                nonlocal restored_count
                combined = "".join(n.text or "" for n in nodes)
                if not combined:
                    return
                for unk in vault.find_unknown_tokens(combined):
                    unknown_tokens.add(unk)
                repls: List[Tuple[int, int, str]] = []
                for m in TOKEN_PATTERN.finditer(combined):
                    key = f"[{m.group(1)}]"
                    if key in vault.token_to_original:
                        repls.append((m.start(), m.end(), vault.token_to_original[key]))
                if repls:
                    restored_count += _apply_replacements_to_nodes(nodes, repls)

            for container in root.iter():
                if container.tag in RUN_CONTAINER_TAGS:
                    _restore_node_group(_collect_text_nodes_in_container(container))

            for p in root.iter(f"{{{W_NS}}}p"):
                all_t = [n for n in p.iter() if n.tag in TEXT_TAGS]
                _restore_node_group(all_t)

            if item.filename == "word/comments.xml":
                author_attr = f"{{{W_NS}}}author"
                for c_el in root.iter(f"{{{W_NS}}}comment"):
                    if author_attr in c_el.attrib:
                        restored_author, cnt = vault.restore_text(c_el.attrib[author_attr])
                        c_el.attrib[author_attr] = restored_author
                        restored_count += cnt

            zout.writestr(
                item, etree.tostring(root, xml_declaration=True, encoding="UTF-8")
            )

    if unknown_tokens and dst_path.exists():
        dst_path.unlink(missing_ok=True)
    return restored_count, sorted(unknown_tokens)
