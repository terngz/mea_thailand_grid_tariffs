"""Parser แบบ stdlib ล้วน — ดึงค่าด้วย Direct Regex เพื่อความแม่นยำสูงสุด 100%."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from datetime import date, datetime

_LOGGER = logging.getLogger(__name__)

NUM = re.compile(r"(-?\d[\d,]*\.?\d*)")
RANGE = re.compile(r"หน่วยที่\s*(\d[\d,]*)\s*[–\-—]\s*(\d[\d,]*)")
RANGE_OPEN = re.compile(r"หน่วยที่\s*(\d[\d,]*)\s*เป็นต้นไป")

HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "strong", "b", "p", "div", "span"}
SKIP_TAGS = {"script", "style", "noscript"}


def _clean(text: str) -> str:
    return " ".join(text.split())


def _f(text: str) -> float | None:
    m = NUM.search(text.replace(",", ""))
    return float(m.group(1)) if m else None


class _TableCollector(HTMLParser):
    """เก็บทุก <table> สำหรับตารางปกติ 1.1 / 1.2."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[dict] = []
        self._heading = ""
        self._head_buf: list[str] = []
        self._in_heading = False
        self._skip_depth = 0
        self._table: dict | None = None
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "br" and self._cell is not None:
            self._cell.append(" ")
            return

        if tag == "table":
            self._table = {"heading": self._heading, "rows": []}
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag in HEADING_TAGS and self._table is None:
            self._in_heading = True
            self._head_buf = []

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._cell is not None:
            self._cell.append(data)
        elif self._in_heading:
            self._head_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return

        if tag in ("td", "th") and self._cell is not None:
            self._row.append(_clean("".join(self._cell)))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if any(self._row):
                self._table["rows"].append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None
        elif tag in HEADING_TAGS and self._in_heading:
            text = _clean("".join(self._head_buf))
            if text and len(text) < 200:
                self._heading = text
            self._in_heading = False
            self._head_buf = []


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in SKIP_TAGS:
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS:
            self._skip = max(0, self._skip - 1)

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)

    @property
    def text(self) -> str:
        return _clean(" ".join(self.parts))


@dataclass
class Tier:
    label: str
    start: int | None = None
    end: int | None = None
    rate: float | None = None


@dataclass
class RateBlock:
    key: str
    title: str
    tiers: list[Tier] = field(default_factory=list)
    service_charge: float | None = None
    extras: dict[str, float] = field(default_factory=dict)
    on_peak: float | None = None
    off_peak: float | None = None


def parse_tariff_page(html: str) -> list[RateBlock]:
    blocks: list[RateBlock] = []

    clean_html = re.sub(r"\s+", " ", html)

    # --- ตรวจจับประเภทจากเนื้อหาของหน้า (ปลอดภัยกว่า: ไม่อิงไฟล์ URL) ---
    if "2.1.1" in clean_html or "2.2.1" in clean_html:
        return _parse_type2(html)

    # --- Step 1: Direct Regex ดึงตาราง TOU (1.3.1 และ 1.3.2) แน่นอน 100% ---

    # ค้นหาแถว 1.3.1
    m_131 = re.search(r"1\.3\.1[^\d]*12\s*[\-–—]\s*24.*?(\d+\.\d+).*?(\d+\.\d+).*?(\d+\.\d+)", clean_html)
    if m_131:
        blocks.append(
            RateBlock(
                key="tou_131",
                title="1.3.1 แรงดัน 12 – 24 กิโลโวลต์",
                on_peak=float(m_131.group(1)),
                off_peak=float(m_131.group(2)),
                service_charge=float(m_131.group(3)),
            )
        )

    # ค้นหาแถว 1.3.2
    m_132 = re.search(r"1\.3\.2[^\d]*ต่ำกว่า\s*12.*?(\d+\.\d+).*?(\d+\.\d+).*?(\d+\.\d+)", clean_html)
    if m_132:
        blocks.append(
            RateBlock(
                key="tou_132",
                title="1.3.2 แรงดันต่ำกว่า 12 กิโลโวลต์",
                on_peak=float(m_132.group(1)),
                off_peak=float(m_132.group(2)),
                service_charge=float(m_132.group(3)),
            )
        )

    # --- Step 2: ดึงตารางปกติ (1.1 / 1.2) ---
    collector = _TableCollector()
    try:
        collector.feed(html)
        collector.close()
    except Exception:
        pass

    for idx, table in enumerate(collector.tables):
        title = table["heading"] or f"table{idx}"
        
        if "ไม่เกิน 150" in title:
            base_key = "le150"
        elif "เกินกว่า 150" in title:
            base_key = "gt150"
        else:
            continue

        block = RateBlock(key=base_key, title=title)
        for cells in table["rows"]:
            cells = [c for c in cells if c]
            if len(cells) < 2:
                continue
            label, value = cells[0], _f(cells[-1])
            if value is None:
                continue

            if "ค่าบริการ" in label:
                block.service_charge = value
                continue

            tier = Tier(label=label, rate=value)
            if (m := RANGE.search(label)):
                tier.start = int(m.group(1).replace(",", ""))
                tier.end = int(m.group(2).replace(",", ""))
            elif (m := RANGE_OPEN.search(label)):
                tier.start, tier.end = int(m.group(1).replace(",", "")), None

            if tier.start is not None or "หน่วยละ" in " ".join(cells):
                block.tiers.append(tier)

        if block.tiers or block.service_charge is not None:
            blocks.append(block)

    return blocks


def _parse_type2(html: str) -> list[RateBlock]:
    """Parse หน้าประเภท 2 (กิจการขนาดเล็ก) — ตารางปกติ 2.1.x + ตาราง TOU 2.2.x."""
    blocks: list[RateBlock] = []

    collector = _TableCollector()
    try:
        collector.feed(html)
        collector.close()
    except Exception:
        return blocks

    for table in collector.tables:
        current: RateBlock | None = None  # block ปกติที่กำลังเติม tier/service
        for row in table["rows"]:
            cells = [c for c in row if c]
            if not cells:
                continue
            label = cells[0]
            values = [_f(c) for c in cells[1:]]

            # --- ตาราง TOU 2.2.1 / 2.2.2 (4 คอลัมน์) ---
            if "2.2.1" in label:
                b = RateBlock(
                    key="sb_tou_221",
                    title="2.2.1 กิจการขนาดเล็ก แรงดัน 12 – 24 กิโลโวลต์",
                    on_peak=values[0] if len(values) > 0 else None,
                    off_peak=values[1] if len(values) > 1 else None,
                    service_charge=values[2] if len(values) > 2 else None,
                )
                blocks.append(b)
                current = b
                continue
            if "2.2.2" in label:
                b = RateBlock(
                    key="sb_tou_222",
                    title="2.2.2 กิจการขนาดเล็ก แรงดันต่ำกว่า 12 กิโลโวลต์",
                    on_peak=values[0] if len(values) > 0 else None,
                    off_peak=values[1] if len(values) > 1 else None,
                    service_charge=values[2] if len(values) > 2 else None,
                )
                blocks.append(b)
                current = b
                continue

            # --- ตารางปกติ 2.1.1 / 2.1.2 ---
            if "2.1.1" in label:
                b = RateBlock(
                    key="sb_211",
                    title="2.1.1 กิจการขนาดเล็ก แรงดัน 12 - 24 กิโลโวลต์",
                    service_charge=_f(cells[-1]),
                )
                if len(values) > 0 and values[0] is not None:
                    b.tiers.append(
                        Tier(label="อัตราเดียว", start=None, end=None, rate=values[0])
                    )
                blocks.append(b)
                current = b
                continue
            if "2.1.2" in label:
                b = RateBlock(
                    key="sb_212",
                    title="2.1.2 กิจการขนาดเล็ก แรงดันต่ำกว่า 12 กิโลโวลต์",
                    service_charge=_f(cells[-1]),
                )
                blocks.append(b)
                current = b
                continue

            # --- แถว tier ในตารางปกติ 2.1.x (รองรับไทยและอังกฤษ) ---
            if current is not None and current.key not in ("sb_tou_221", "sb_tou_222"):
                rate = values[-1] if values and values[-1] is not None else None
                if rate is not None:
                    tier = Tier(label=label, rate=rate)
                    # ไทย: "150 หน่วยแรก (หน่วยที่ 1 – 150)"
                    if (m := RANGE.search(label)):
                        tier.start = int(m.group(1).replace(",", ""))
                        tier.end = int(m.group(2).replace(",", ""))
                    elif (m := RANGE_OPEN.search(label)):
                        tier.start, tier.end = (
                            int(m.group(1).replace(",", "")),
                            None,
                        )
                    # อังกฤษ: "First 150 kWh (1st - 150th)" / "Over 400 kWh"
                    elif (m := re.search(r"\((\d{1,3})(?:st|nd|rd|th)\s*[–\-—]\s*(\d{1,3})(?:st|nd|rd|th)\)", label)):
                        tier.start = int(m.group(1))
                        tier.end = int(m.group(2))
                    elif (m := re.search(r"\(up from (\d{1,3})(?:st|nd|rd|th)\)", label)):
                        tier.start = int(m.group(1))
                        tier.end = None
                    # ยอมรับทุกรายการที่มีอัตรา (อยู่ในกรอบของ block 2.1.x อยู่แล้ว)
                    current.tiers.append(tier)

    # ปรับ service_charge ของ 2.1.1 ให้ถูกต้อง (ไปอยู่บน block 2.1.1 ไม่ใช่ 2.1.2)
    # — ด้านบนเราจัดการในแต่ละแถวแล้ว
    return blocks


def parse_ft(html: str) -> float | None:
    # --- Strategy 1: แกะจากตารางสถิติ (stat-ft-table) ---
    try:
        collector = _TableCollector()
        collector.feed(html)
        collector.close()

        for table in collector.tables:
            for row in table["rows"]:
                # แถวแรกของปีล่าสุดจะมีคอลัมน์แรกเป็นปี พ.ศ. (เช่น 2569, 2568)
                if row and len(row) >= 2 and row[0].strip().isdigit() and int(row[0].strip()) > 2500:
                    current_month = datetime.now().month  # เดือนปัจจุบัน (1 - 12)
                    
                    # ลองดึงค่าตามเดือนปัจจุบันก่อน (index = current_month)
                    if len(row) > current_month:
                        val_str = row[current_month].strip().replace(",", "")
                        if val_str and val_str != "-":
                            try:
                                return round(float(val_str) / 100, 6)
                            except ValueError:
                                pass
                    
                    # ถ้าเดือนปัจจุบันไม่มีข้อมูล ให้ถอยหาคอลัมน์ล่าสุดที่มีตัวเลขในแถวนั้น
                    for cell in reversed(row[1:]):
                        cell_clean = cell.strip().replace(",", "")
                        if cell_clean and cell_clean != "-":
                            try:
                                return round(float(cell_clean) / 100, 6)
                            except ValueError:
                                continue
    except Exception as err:
        _LOGGER.debug("Parse ft table error: %s", err)

    # --- Strategy 2: Fallback ด้วย Text Extractor แบบเดิม ---
    extractor = _TextExtractor()
    try:
        extractor.feed(html)
        extractor.close()
    except Exception:
        pass
    text = extractor.text

    m = re.search(r"(-?\d+(?:\.\d+)?)\s*สตางค์", text)
    if m:
        v = float(m.group(1))
        return round(v / 100, 6) if abs(v) > 1 else v

    m = re.search(r"(-?\d+\.\d{2,4})\s*บาท", text)
    if m:
        return float(m.group(1))

    return None


# --- TOU Off-Peak Holidays Parser -----------------------------------------

_THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")

_THAI_MONTHS: dict[str, int] = {
    "มกราคม": 1,
    "กุมภาพันธ์": 2,
    "มีนาคม": 3,
    "เมษายน": 4,
    "พฤษภาคม": 5,
    "มิถุนายน": 6,
    "กรกฎาคม": 7,
    "สิงหาคม": 8,
    "กันยายน": 9,
    "ตุลาคม": 10,
    "พฤศจิกายน": 11,
    "ธันวาคม": 12,
    "ม.ค.": 1,
    "ม.ค": 1,
    "ก.พ.": 2,
    "ก.พ": 2,
    "มี.ค.": 3,
    "มี.ค": 3,
    "เม.ย.": 4,
    "เม.ย": 4,
    "พ.ค.": 5,
    "พ.ค": 5,
    "มิ.ย.": 6,
    "มิ.ย": 6,
    "ก.ค.": 7,
    "ก.ค": 7,
    "ส.ค.": 8,
    "ส.ค": 8,
    "ก.ย.": 9,
    "ก.ย": 9,
    "ต.ค.": 10,
    "ต.ค": 10,
    "พ.ย.": 11,
    "พ.ย": 11,
    "ธ.ค.": 12,
    "ธ.ค": 12,
}

_EN_MONTHS: dict[str, int] = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
    "sept": 9,
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

_MONTH_MAP: dict[str, int] = {**_THAI_MONTHS, **_EN_MONTHS}

_THAI_MONTH_ALT = "|".join(
    re.escape(m) for m in sorted(_THAI_MONTHS, key=len, reverse=True)
)
_EN_MONTH_ALT = "|".join(
    re.escape(m) for m in sorted(_EN_MONTHS, key=len, reverse=True)
)
_MONTH_PATTERN = (
    rf"(?:{_THAI_MONTH_ALT}|(?<![A-Za-z])(?:{_EN_MONTH_ALT})\.?(?![A-Za-z]))"
)

_DAY_PART = r"\d{1,2}(?:\s*(?:[-–—]|ถึง)\s*\d{1,2})?"
_DAYS_EXPR = rf"{_DAY_PART}(?:\s*(?:,|และ|&)\s*{_DAY_PART})*"
_CELL_DATE_RE = re.compile(
    rf"(?<!\d)(?P<days>{_DAYS_EXPR})\s*(?P<month>{_MONTH_PATTERN})",
    re.IGNORECASE,
)

_HEADER_YEAR_RE = re.compile(
    r"^(?:ปี\s*)?(?:พ\.?\s*ศ\.?\s*|ค\.?\s*ศ\.?\s*|B\.?\s*E\.?\s*|A\.?\s*D\.?\s*)?(\d{4})$",
    re.IGNORECASE,
)


@dataclass
class ParsedHolidays:
    dates: frozenset[str] = field(default_factory=frozenset)
    names: dict[str, str] = field(default_factory=dict)
    years: tuple[int, ...] = ()


def _normalize_digits(text: str) -> str:
    return text.translate(_THAI_DIGITS)


def _extract_header_year(cell: str) -> int | None:
    cleaned = _clean(_normalize_digits(cell))
    m = _HEADER_YEAR_RE.match(cleaned)
    if not m:
        return None
    year = int(m.group(1))
    if 2400 <= year <= 2700:
        return year - 543
    if 2000 <= year <= 2100:
        return year
    return None


def _parse_dates_in_cell(cell_text: str, year: int) -> list[str]:
    cleaned = _clean(_normalize_digits(cell_text))
    if not cleaned or cleaned in {"-", "–", "—"}:
        return []

    results: list[str] = []
    for match in _CELL_DATE_RE.finditer(cleaned):
        month_raw = match.group("month").strip()
        month = _MONTH_MAP.get(month_raw)
        if month is None:
            month = _MONTH_MAP.get(month_raw.lower().rstrip("."))
        if month is None:
            continue

        days_str = match.group("days")
        for part in re.split(r"\s*(?:,|และ|&)\s*", days_str):
            part = part.strip()
            if not part:
                continue
            range_match = re.fullmatch(
                r"(\d{1,2})\s*(?:[-–—]|ถึง)\s*(\d{1,2})", part
            )
            if range_match:
                start_day = int(range_match.group(1))
                end_day = int(range_match.group(2))
                if not (1 <= start_day <= end_day <= 31):
                    continue
                day_nums = range(start_day, end_day + 1)
            elif part.isdigit():
                day_nums = (int(part),)
            else:
                continue

            for day_num in day_nums:
                try:
                    results.append(date(year, month, day_num).isoformat())
                except ValueError:
                    continue

    return results


def _select_name_column(header_row: list[str], first_year_col: int) -> int | None:
    if first_year_col <= 0:
        return None
    for idx in range(first_year_col):
        cell_lower = _clean(header_row[idx]).lower()
        if any(
            kw in cell_lower
            for kw in ("วันหยุด", "holiday", "รายการ", "ชื่อ")
        ):
            return idx
    if first_year_col >= 2:
        col0 = _clean(header_row[0]).lower()
        if any(kw in col0 for kw in ("ลำดับ", "no", "#")):
            return 1
    return first_year_col - 1


def parse_holidays(html: str) -> ParsedHolidays:
    """Parse MEA TOU Off-Peak public holidays table into CE dates, names, and years."""
    if not html:
        return ParsedHolidays()

    collector = _TableCollector()
    try:
        collector.feed(html)
        collector.close()
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Parse holidays HTML error: %s", err)
        return ParsedHolidays()

    dates: set[str] = set()
    names: dict[str, str] = {}
    years_with_dates: set[int] = set()

    for table in collector.tables:
        rows = table.get("rows", [])
        header_idx: int | None = None
        year_cols: dict[int, int] = {}

        for r_idx, row in enumerate(rows):
            found: dict[int, int] = {}
            for c_idx, cell in enumerate(row):
                ce_year = _extract_header_year(cell)
                if ce_year is not None:
                    found[c_idx] = ce_year
            if found:
                header_idx = r_idx
                year_cols = found
                break

        if header_idx is None or not year_cols:
            continue

        name_col = _select_name_column(rows[header_idx], min(year_cols))

        for row in rows[header_idx + 1 :]:
            holiday_name = ""
            if name_col is not None and name_col < len(row):
                holiday_name = _clean(row[name_col])

            for col_idx, ce_year in year_cols.items():
                if col_idx >= len(row):
                    continue
                parsed_dates = _parse_dates_in_cell(row[col_idx], ce_year)
                for iso_date in parsed_dates:
                    dates.add(iso_date)
                    years_with_dates.add(ce_year)
                    if holiday_name:
                        names.setdefault(iso_date, holiday_name)

    return ParsedHolidays(
        dates=frozenset(dates),
        names=names,
        years=tuple(sorted(years_with_dates)),
    )