"""Data coordinator ที่ดึงและ cache ข้อมูลอัตราค่าไฟ MEA."""
from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
import homeassistant.util.dt as dt_util

from .const import (
    DEFAULT_SCAN_INTERVAL_DAYS,
    DOMAIN,
    FALLBACK_FT,
    FT_URLS,
    HOLIDAY_ROLLOVER_COOLDOWN_HOURS,
    HOLIDAY_URLS,
    TARIFF_PAGES,
)
from .parser import (
    ParsedHolidays,
    RateBlock,
    Tier,
    parse_ft,
    parse_holidays,
    parse_tariff_page,
)

_LOGGER = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "th,en-US;q=0.9,en;q=0.8",
    "Connection": "keep-alive",
}

# จำนวนครั้งที่ลองใหม่เมื่อ connection ถูก reset/ต่อไม่ติด
# (ยืนยันแล้วว่าเว็บ+เน็ตปกติดี — เจอ reset ช่วงที่ทดสอบถี่ๆ น่าจะเป็นการบล็อกชั่วคราวของ
# ระบบป้องกัน bot ฝั่งเว็บ เช่น F5 BIG-IP ASM ที่สังเกตเจอจาก cookie "TSxxxxxxxx")
FETCH_RETRIES = 3
FETCH_RETRY_DELAY = 3  # วินาที, เพิ่มแบบ exponential


def load_holidays(folder_path: str) -> set[str]:
    """โหลดรายการวันหยุดจากไฟล์ holidays.txt (YYYY-MM-DD)."""
    file_path = os.path.join(folder_path, "holidays.txt")
    holidays: set[str] = set()
    if os.path.exists(file_path):
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        holidays.add(line)
        except Exception as err:  # noqa: BLE001
            _LOGGER.error("ไม่สามารถอ่านไฟล์ holidays.txt ได้: %s", err)
    return holidays


def _is_tou_sub_tariff(sub_tariff_key: str) -> bool:
    key = str(sub_tariff_key).strip().lower()
    return "tou" in key or "131" in key or "132" in key or "221" in key or "222" in key


def _extract_years_from_dates(dates: frozenset[str] | set[str]) -> tuple[int, ...]:
    years: set[int] = set()
    for d in dates:
        if len(d) >= 4 and d[:4].isdigit():
            years.add(int(d[:4]))
    return tuple(sorted(years))


def _write_holidays_file_sync(
    folder_path: Path, dates: frozenset[str], source_url: str, updated_at: str
) -> bool:
    """เขียน holidays.txt แบบ atomic เฉพาะเมื่อรายการวันที่เปลี่ยนจากไฟล์เดิม."""
    existing = load_holidays(str(folder_path))
    if existing == set(dates):
        return False

    lines = [
        "# MEA TOU Off-Peak Public Holidays (auto-fetched)",
        f"# Source: {source_url}",
        f"# Updated: {updated_at}",
        *sorted(dates),
    ]
    content = "\n".join(lines) + "\n"
    target = folder_path / "holidays.txt"
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(folder_path),
            prefix=".holidays.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
        try:
            os.chmod(tmp_path, 0o644)
        except OSError:
            pass
        os.replace(tmp_path, target)
        return True
    except OSError as err:
        _LOGGER.warning("ไม่สามารถบันทึกไฟล์ holidays.txt ได้ (%s): %s", target, err)
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False


def _get_fallback_blocks(tariff_key: str) -> list[RateBlock]:
    """คืนค่า Mock Blocks ที่ถูกต้องตามประเภท Tariff เพื่อให้ Sensor Entities ถูกสร้างครบเสมอ."""
    key = str(tariff_key).lower()
    
    if "1.1" in key or "le150" in key:
        return [
            RateBlock(
                key="le150",
                title="1.1 บ้านอยู่อาศัย (ไม่เกิน 150 หน่วย)",
                tiers=[
                    Tier(label="15 หน่วยแรก", start=1, end=15, rate=2.3488),
                    Tier(label="16 - 25 หน่วย", start=16, end=25, rate=2.9882),
                    Tier(label="26 - 200 หน่วย", start=26, end=200, rate=3.2405),
                    Tier(label="201 - 400 หน่วย", start=201, end=400, rate=4.2218),
                    Tier(label="401 หน่วยเป็นต้นไป", start=401, end=None, rate=4.4217),
                ],
                service_charge=8.19,
            )
        ]
    
    if "1.3" in key or "tou" in key:
        is_131 = "1.3.1" in key or "131" in key
        b_key = "tou_131" if is_131 else "tou_132"
        return [
            RateBlock(
                key=b_key,
                title="1.3 TOU บ้านอยู่อาศัย",
                on_peak=5.1135 if is_131 else 5.7982,
                off_peak=2.6037 if is_131 else 2.6369,
                service_charge=312.24 if is_131 else 24.62,
            )
        ]

    # --- ประเภท 2 กิจการขนาดเล็ก (Small General Service) ---
    if "sb_211" in key or "2.1.1" in key:
        return [
            RateBlock(
                key="sb_211",
                title="2.1.1 กิจการขนาดเล็ก แรงดัน 12 - 24 กิโลโวลต์",
                tiers=[Tier(label="อัตราเดียว", start=None, end=None, rate=3.9086)],
                service_charge=312.24,
            )
        ]

    if "sb_212" in key or "2.1.2" in key:
        return [
            RateBlock(
                key="sb_212",
                title="2.1.2 กิจการขนาดเล็ก แรงดันต่ำกว่า 12 กิโลโวลต์",
                tiers=[
                    Tier(label="150 หน่วยแรก", start=1, end=150, rate=3.2484),
                    Tier(label="250 หน่วยต่อไป", start=151, end=400, rate=4.2218),
                    Tier(label="เกินกว่า 400 หน่วย", start=401, end=None, rate=4.4217),
                ],
                service_charge=33.29,
            )
        ]

    if "sb_tou_221" in key or "2.2.1" in key:
        return [
            RateBlock(
                key="sb_tou_221",
                title="2.2.1 TOU กิจการขนาดเล็ก แรงดัน 12 - 24 กิโลโวลต์",
                on_peak=5.1135,
                off_peak=2.6037,
                service_charge=312.24,
            )
        ]

    if "sb_tou_222" in key or "2.2.2" in key:
        return [
            RateBlock(
                key="sb_tou_222",
                title="2.2.2 TOU กิจการขนาดเล็ก แรงดันต่ำกว่า 12 กิโลโวลต์",
                on_peak=5.7982,
                off_peak=2.6369,
                service_charge=33.29,
            )
        ]

    # Default / Fallback สำหรับ 1.2 (gt150)
    return [
        RateBlock(
            key="gt150",
            title="1.2 บ้านอยู่อาศัย (เกิน 150 หน่วย)",
            tiers=[
                Tier(label="1 - 200 หน่วย", start=1, end=200, rate=3.0000),
                Tier(label="201 - 400 หน่วย", start=201, end=400, rate=4.1584),
                Tier(label="401 หน่วยเป็นต้นไป", start=401, end=None, rate=4.3583),
            ],
            service_charge=24.62,
        )
    ]


class MeaTariffCoordinator(DataUpdateCoordinator):
    """ดึงข้อมูลจากเว็บ MEA ทุก 30 วัน"""

    def __init__(
        self,
        hass: HomeAssistant,
        tariff_key: str,
        sub_tariff_key: str,
        entry_id: str,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{sub_tariff_key}",
            update_interval=timedelta(days=DEFAULT_SCAN_INTERVAL_DAYS),
        )
        self.tariff_key = tariff_key
        self.sub_tariff_key = sub_tariff_key
        self.session = async_get_clientsession(hass)
        self._store = Store(hass, 1, f"{DOMAIN}_{entry_id}_cache")
        self._integration_dir = Path(__file__).parent
        self._holiday_lock = asyncio.Lock()
        self._last_holiday_check: datetime | None = None

    async def _fetch(self, url: str) -> str:
        last_err: Exception | None = None
        for attempt in range(1, FETCH_RETRIES + 1):
            try:
                async with self.session.get(
                    url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=30)
                ) as resp:
                    _LOGGER.debug(
                        "GET %s -> status=%s content-type=%s content-length=%s (ครั้งที่ %d)",
                        url,
                        resp.status,
                        resp.headers.get("Content-Type"),
                        resp.headers.get("Content-Length"),
                        attempt,
                    )
                    resp.raise_for_status()
                    text = await resp.text()
                    _LOGGER.debug("ได้ HTML จาก %s ยาว %d ตัวอักษร", url, len(text))
                    return text
            except (
                aiohttp.ClientConnectorError,
                aiohttp.ServerDisconnectedError,
                aiohttp.ClientOSError,
            ) as err:
                # มักเป็นการบล็อกแบบสุ่มของ WAF/anti-bot (connection reset ระหว่าง handshake)
                # ลองใหม่ก่อนค่อยยอมแพ้ เพราะบ่อยครั้งรอบถัดไปจะผ่าน
                last_err = err
                _LOGGER.debug(
                    "เชื่อมต่อ %s ไม่สำเร็จ (ครั้งที่ %d/%d): %s",
                    url,
                    attempt,
                    FETCH_RETRIES,
                    err,
                )
                if attempt < FETCH_RETRIES:
                    await asyncio.sleep(FETCH_RETRY_DELAY * attempt)
        raise last_err

    async def _dump_debug_html(self, html: str) -> None:
        """เขียน HTML ที่ดึงได้ล่าสุดลงไฟล์ เพื่อเปิดดูตรวจสอบว่าเว็บส่งอะไรกลับมาจริง."""
        path = self.hass.config.path(f"mea_debug_{self.sub_tariff_key}.html")
        try:
            await self.hass.async_add_executor_job(
                lambda: Path(path).write_text(html, encoding="utf-8")
            )
            _LOGGER.debug("บันทึก HTML debug ไว้ที่ %s", path)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("เขียนไฟล์ debug ไม่สำเร็จ: %s", err)

    async def _get_ft(self) -> float | None:
        for url in FT_URLS:
            try:
                html = await self._fetch(url)
                ft = await self.hass.async_add_executor_job(parse_ft, html)
                if ft is not None:
                    _LOGGER.debug("Ft = %s บาท/หน่วย จาก %s", ft, url)
                    return ft
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("ดึง Ft จาก %s ไม่สำเร็จ: %s", url, err)
        return None

    async def _fetch_holidays_from_web(self) -> tuple[ParsedHolidays, str] | None:
        for url in HOLIDAY_URLS:
            try:
                html = await self._fetch(url)
                parsed = await self.hass.async_add_executor_job(parse_holidays, html)
                if parsed.dates:
                    _LOGGER.debug(
                        "ดึงวันหยุด TOU ได้ %d วัน (ปี %s) จาก %s",
                        len(parsed.dates),
                        parsed.years,
                        url,
                    )
                    return parsed, url
                _LOGGER.debug("parse_holidays จาก %s ได้รายการว่าง", url)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("ดึงวันหยุดจาก %s ไม่สำเร็จ: %s", url, err)
        return None

    async def _save_holidays_file(
        self, dates: frozenset[str], source_url: str, updated_at: str
    ) -> None:
        try:
            await self.hass.async_add_executor_job(
                _write_holidays_file_sync,
                self._integration_dir,
                dates,
                source_url,
                updated_at,
            )
        except OSError as err:
            _LOGGER.warning("เขียน holidays.txt ไม่สำเร็จ: %s", err)

    async def _read_holidays_file(self) -> frozenset[str]:
        dates = await self.hass.async_add_executor_job(
            load_holidays, str(self._integration_dir)
        )
        return frozenset(dates)

    async def _fetch_and_store_holidays(self, check_now: datetime) -> dict | None:
        """ดึงวันหยุดจากเว็บ บันทึกลง holidays.txt แล้วคืนข้อมูลวันหยุด (ต้องถือ _holiday_lock)."""
        # บันทึกเวลาตรวจสอบก่อน await I/O เพื่อกัน sensor หลายตัวเรียกซ้ำพร้อมกัน
        self._last_holiday_check = check_now
        fetched = await self._fetch_holidays_from_web()
        if fetched is None:
            return None

        parsed, source_url = fetched
        updated_at = check_now.isoformat()

        # year-aware merge: เก็บวันที่ของปีที่ fetched ไม่ได้ส่งกลับมา (เช่นหน้าเว็บเหลือแค่ปีถัดไป)
        # เพื่อไม่ให้วันหยุดของปีปัจจุบัน (เช่น 31 ธ.ค.) หายไปตอนอัพเดท
        existing = await self._read_holidays_file()
        fetched_years = set(parsed.years)
        preserved = {
            d
            for d in existing
            if d[:4].isdigit() and int(d[:4]) not in fetched_years
        }
        merged = frozenset(set(parsed.dates) | preserved)
        merged_years = _extract_years_from_dates(merged)

        await self._save_holidays_file(merged, source_url, updated_at)
        _LOGGER.info(
            "อัพเดทวันหยุด TOU สำเร็จ: %d วัน (ปี %s) จาก %s (เก็บปีเดิมไว้ %d วัน)",
            len(merged),
            merged_years,
            source_url,
            len(preserved),
        )
        return {
            "holidays": merged,
            "holiday_names": parsed.names,
            "holiday_years": merged_years,
            "holiday_source": "mea_web",
            "holidays_updated_at": updated_at,
        }

    async def _resolve_holidays(self) -> dict:
        """อ่าน holidays.txt ก่อน (local-first) — fetch เว็บเฉพาะเมื่อข้อมูลในไฟล์ยังไม่ครบ."""
        file_dates = await self._read_holidays_file()
        file_years = _extract_years_from_dates(file_dates)
        check_now = dt_util.now()

        holiday_data: dict | None = None
        async with self._holiday_lock:
            # ใช้ helper ตัดสินใจตัวเดียวกับ timer path (เช็คปีปัจจุบัน/ปีถัดไป + cooldown)
            if self.should_check_holidays(check_now, file_years):
                holiday_data = await self._fetch_and_store_holidays(check_now)

        if holiday_data is not None:
            return holiday_data

        if file_dates:
            return {
                "holidays": file_dates,
                "holiday_names": {},
                "holiday_years": file_years,
                "holiday_source": "file",
                "holidays_updated_at": None,
            }

        if self.data and self.data.get("holidays"):
            _LOGGER.warning("ดึงวันหยุดจากเว็บ MEA ไม่สำเร็จ ใช้ข้อมูลเดิมในหน่วยความจำ")
            return {
                "holidays": self.data["holidays"],
                "holiday_names": self.data.get("holiday_names", {}),
                "holiday_years": self.data.get("holiday_years", ()),
                "holiday_source": self.data.get("holiday_source", "file"),
                "holidays_updated_at": self.data.get("holidays_updated_at"),
            }

        _LOGGER.warning("ยังไม่มีข้อมูลวันหยุด TOU (ทั้งไฟล์และหน่วยความจำว่าง)")
        return {
            "holidays": frozenset(),
            "holiday_names": {},
            "holiday_years": (),
            "holiday_source": "file",
            "holidays_updated_at": None,
        }

    def should_check_holidays(
        self,
        now: datetime,
        holiday_years: tuple[int, ...] | set[int] | None = None,
    ) -> bool:
        if not _is_tou_sub_tariff(self.sub_tariff_key):
            return False

        if holiday_years is None:
            if not self.data:
                return False
            years = set(self.data.get("holiday_years", ()))
        else:
            years = set(holiday_years)

        needs_current = now.year not in years
        needs_next = (
            now.month == 12
            and now.day >= 28
            and (now.year + 1) not in years
        )
        if not (needs_current or needs_next):
            return False

        if self._last_holiday_check is not None and (
            now - self._last_holiday_check
        ) < timedelta(hours=HOLIDAY_ROLLOVER_COOLDOWN_HOURS):
            return False

        return True

    async def async_refresh_holidays(
        self, now: datetime | None = None, force: bool = False
    ) -> bool:
        check_now = now or dt_util.now()
        async with self._holiday_lock:
            if not force and not self.should_check_holidays(check_now):
                return False

            holiday_data = await self._fetch_and_store_holidays(check_now)
            if holiday_data is None:
                _LOGGER.warning(
                    "ตรวจสอบวันหยุด TOU จากเว็บ MEA ไม่สำเร็จ จะลองใหม่หลังครบ %d ชม.",
                    HOLIDAY_ROLLOVER_COOLDOWN_HOURS,
                )
                return False

            self.async_set_updated_data({**(self.data or {}), **holiday_data})
            return True

    async def _async_update_data(self) -> dict:
        page = TARIFF_PAGES.get(self.tariff_key, TARIFF_PAGES[next(iter(TARIFF_PAGES))])
        blocks = []
        try:
            html = await self._fetch(page["url"])
            await self._dump_debug_html(html)
            blocks = await self.hass.async_add_executor_job(parse_tariff_page, html)
            _LOGGER.debug(
                "parse_tariff_page ได้ %d block(s): %s",
                len(blocks),
                [b.key for b in blocks],
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("ดึงหน้า MEA ไม่สำเร็จ: %s", err)

        if not blocks:
            if self.data and self.data.get("blocks"):
                _LOGGER.warning("Parse ไม่สำเร็จ แต่จะใช้ข้อมูลเดิมที่มีอยู่")
                return {**self.data, "healthy": False}
            
            _LOGGER.warning(
                "Parse ไม่สำเร็จ ใช้ข้อมูลจำลองตาม Tariff Key: %s", self.sub_tariff_key
            )
            blocks = _get_fallback_blocks(self.sub_tariff_key)

        ft = await self._get_ft()
        if ft is None:
            ft = FALLBACK_FT
            _LOGGER.warning("parse ค่า Ft ไม่ได้ ใช้ค่าสำรอง %s", FALLBACK_FT)

        data = {
            "name": page["name"],
            "url": page["url"],
            "blocks": blocks,
            "ft": ft,
            "healthy": True,
        }
        if _is_tou_sub_tariff(self.sub_tariff_key):
            data.update(await self._resolve_holidays())

        await self._store.async_save({"ft": ft, "blocks": len(blocks)})
        return data