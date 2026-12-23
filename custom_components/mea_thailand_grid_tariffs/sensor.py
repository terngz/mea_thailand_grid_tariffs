"""Sensor platform สำหรับ MEA Thailand Grid Tariffs."""
from __future__ import annotations

from collections.abc import Set as AbstractSet
from datetime import time, timedelta
import logging
import os

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.helpers.update_coordinator import CoordinatorEntity
import homeassistant.util.dt as dt_util

from .const import (
    CONF_FEED_IN,
    CONF_SUB_TARIFF,
    DOMAIN,
    ENTITY_ID_BASE,
    FEED_IN_UNIT_PRICE,
    INTEGRATION_NAME,
    sub_tariff_id_slug,
    sub_tariff_label,
)
from .coordinator import MeaTariffCoordinator, _is_tou_sub_tariff


_LOGGER = logging.getLogger(__name__)
CURRENCY = "THB"


def _tariff_type_name(block_key: str) -> str:
    """ชื่อประเภท tariff แบบอ่านออก (ใช้แทน prefix 'Residential' ที่ hardcode ไว้เดิม)."""
    return "Small General Service" if str(block_key).startswith("sb") else "Residential"


def _sub_code_label(block_key: str) -> str:
    """แปลง block key เป็นหมายเลขอัตราใช้แสดงผล (เช่น sb_212 -> '2.1.2 (Under 12 kV)')."""
    labels = {
        "le150": "1.1",
        "gt150": "1.2",
        "tou_131": "1.3.1 (12-24 kV)",
        "tou_132": "1.3.2 (Under 12 kV)",
        "sb_211": "2.1.1 (12-24 kV)",
        "sb_212": "2.1.2 (Under 12 kV)",
        "sb_tou_221": "2.2.1 TOU (12-24 kV)",
        "sb_tou_222": "2.2.2 TOU (Under 12 kV)",
    }
    return labels.get(str(block_key), str(block_key))


def _tou_status_at(now, holidays: AbstractSet[str]) -> str:
    """Return the TOU On/Off-Peak status at a given local datetime.

    ใช้ datetime object (ไม่ใช่ฟังก์ชันจาก HA) เพื่อให้ทดสอบได้ด้วย freezegun."""
    date_str = now.strftime("%Y-%m-%d")

    # 1. เช็กวันหยุดราชการจากไฟล์
    if date_str in holidays:
        return "Off Peak"

    # 2. เช็กวันเสาร์ (5) / อาทิตย์ (6)
    if now.weekday() in (5, 6):
        return "Off Peak"

    # 3. เช็กเวลา จันทร์ - ศุกร์ (09:00 - 22:00 น. คือ On Peak)
    start_peak = time(9, 0, 0)
    end_peak = time(22, 0, 0)
    current_time = now.time()

    if start_peak <= current_time < end_peak:
        return "On Peak"

    return "Off Peak"


def _day_type_at(now, holidays: AbstractSet[str]) -> str:
    """Return the TOU day type: Holiday, Weekend, or Weekday.

    ลำดับความสำคัญเหมือน _tou_status_at (Holiday > Weekend > Weekday)."""
    date_str = now.strftime("%Y-%m-%d")
    if date_str in holidays:
        return "Holiday"
    if now.weekday() in (5, 6):
        return "Weekend"
    return "Weekday"


def _is_feed_in_enabled(entry: ConfigEntry) -> bool:
    """คืน True ถ้า entry นี้เปิดใช้ sensor Feed-in Unit Price (data หรือ options)."""
    return bool(entry.options.get(CONF_FEED_IN, entry.data.get(CONF_FEED_IN, False)))


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, add_entities: AddEntitiesCallback
) -> None:
    """ตั้งค่า Sensor Entities จาก Config Entry."""
    coordinator: MeaTariffCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = []

    target_sub = str(entry.data.get(CONF_SUB_TARIFF, "gt150")).strip().lower()
    integration_folder = os.path.dirname(__file__)

    if coordinator.data and "blocks" in coordinator.data:
        for block in coordinator.data["blocks"]:
            b_key = str(getattr(block, "key", "")).strip().lower()

            # จับคู่ block key กับ sub_tariff ที่เลือกไว้ — ใช้ exact match เป็นหลัก
            # (รองรับทั้ง Type 1 บ้านอยู่อาศัย และ Type 2 กิจการขนาดเล็ก)
            match = False
            if not target_sub:
                match = True
            elif target_sub == b_key:
                match = True
            else:
                # กัน sub_tariff ของ Type 2 ไม่ให้ไปจับคู่กับ block ของ Type 1 โดยบังเอิญ
                # เช่น "sb_tou_222" ไม่ควร match "tou_132" ผ่าน substring "tou"
                t2 = target_sub.startswith("sb")
                b2 = b_key.startswith("sb")
                if t2 == b2:
                    match = target_sub in b_key or b_key in target_sub

            if not match:
                continue

            # 1. ตารางแบบ Tier (1.1 / 1.2)
            tiers = getattr(block, "tiers", [])
            for idx in range(1, len(tiers) + 1):
                entities.append(MeaRateSensor(coordinator, entry, block.key, idx))

            # 2. ตารางแบบ TOU (1.3.1 / 1.3.2)
            if getattr(block, "on_peak", None) is not None:
                entities.append(MeaTouRateSensor(coordinator, entry, block.key, "on_peak"))
            if getattr(block, "off_peak", None) is not None:
                entities.append(MeaTouRateSensor(coordinator, entry, block.key, "off_peak"))

            # เพิ่ม Sensor สถานะ/ประเภทวัน TOU เมื่อ tariff เป็น TOU (ใช้ helper กลางจาก coordinator)
            if _is_tou_sub_tariff(target_sub) or _is_tou_sub_tariff(b_key):
                entities.append(MeaTouStatusSensor(coordinator, entry, block.key, integration_folder))
                entities.append(MeaTouDayTypeSensor(coordinator, entry, block.key, integration_folder))

            # 3. ค่าบริการ
            if getattr(block, "service_charge", None) is not None:
                entities.append(MeaServiceChargeSensor(coordinator, entry, block.key))

    # 4. ค่า Ft Rate
    entities.append(MeaFtSensor(coordinator, entry))

    # 5. Feed-in Unit Price (ตัวเลือกเสริม — เปิดผ่าน config flow / options flow)
    if _is_feed_in_enabled(entry):
        entities.append(MeaFeedInSensor(coordinator, entry))

    add_entities(entities)


class MeaBase(CoordinatorEntity[MeaTariffCoordinator], SensorEntity):
    """Base class สำหรับ MEA Tariff Sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: MeaTariffCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self.entry = entry

        # เก็บ slug ของ sub_tariff ไว้ใช้ซ้ำ (ใช้สร้าง object_id / device name ให้ตรงกันทุกจุด)
        self._sub_tariff = str(entry.data.get(CONF_SUB_TARIFF, "")).strip().lower()
        self._id_slug = sub_tariff_id_slug(self._sub_tariff)

        # ชื่อ Device: เลือกไทย/อังกฤษตามภาษาที่ตั้งไว้ใน Home Assistant
        language = getattr(coordinator.hass.config, "language", None)
        device_name = f"MEA {sub_tariff_label(self._sub_tariff, language)}"

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer="@terngz",
            model=f"{INTEGRATION_NAME} — MEA Thailand Grid Tariffs",
            name=device_name,
            configuration_url="https://github.com/terngz/mea_thailand_grid_tariffs",
        )

    def _block(self, key: str):
        if not self.coordinator.data or "blocks" not in self.coordinator.data:
            return None
        for b in self.coordinator.data["blocks"]:
            if getattr(b, "key", None) == key:
                return b
        return None


class MeaRateSensor(MeaBase):
    """อัตราค่าพลังงานรายขั้น (บาท/kWh) สำหรับประเภท 1.1 / 1.2."""

    _attr_native_unit_of_measurement = f"{CURRENCY}/kWh"
    _attr_icon = "mdi:cash-multiple"
    _attr_suggested_display_precision = 4

    def __init__(self, coordinator: MeaTariffCoordinator, entry: ConfigEntry, block_key: str, index: int) -> None:
        super().__init__(coordinator, entry)
        self._key, self._index = block_key, index
        self._attr_unique_id = f"{entry.entry_id}_{block_key}_tier{index}"

        self._type_name = _tariff_type_name(block_key)
        self._sub_code_label = _sub_code_label(block_key)

        b = self._block(block_key)
        range_str = f"tier{index}"
        if b and hasattr(b, "tiers") and len(b.tiers) >= index:
            t = b.tiers[index - 1]
            if getattr(t, "start", None) is not None:
                end_label = f"{int(t.end)}" if getattr(t, "end", None) is not None else "onward"
                range_str = f"tier{index}_{int(t.start)}_{end_label}"

        self.entity_id = f"sensor.{ENTITY_ID_BASE}_{self._id_slug}_{range_str}"

    @property
    def name(self) -> str | None:
        b = self._block(self._key)
        if b and hasattr(b, "tiers") and len(b.tiers) >= self._index:
            t = b.tiers[self._index - 1]
            if getattr(t, "start", None) is not None:
                end_str = f"{int(t.end)}" if getattr(t, "end", None) is not None else "onwards"
                return f"{self._type_name} {self._sub_code_label} Tier {self._index} ({int(t.start)}-{end_str} kWh)"
            return f"{self._type_name} {self._sub_code_label} Tier {self._index} ({getattr(t, 'label', '')})"
        return f"{self._type_name} {self._sub_code_label} Tier {self._index}"

    @property
    def native_value(self):
        b = self._block(self._key)
        if b and hasattr(b, "tiers") and len(b.tiers) >= self._index:
            return getattr(b.tiers[self._index - 1], "rate", None)
        return None


class MeaTouRateSensor(MeaBase):
    """อัตราค่าพลังงาน TOU On Peak / Off Peak (บาท/kWh)."""

    _attr_native_unit_of_measurement = f"{CURRENCY}/kWh"
    _attr_icon = "mdi:clock-outline"
    _attr_suggested_display_precision = 4

    def __init__(self, coordinator: MeaTariffCoordinator, entry: ConfigEntry, block_key: str, peak_type: str) -> None:
        super().__init__(coordinator, entry)
        self._key, self._peak_type = block_key, peak_type
        self._attr_unique_id = f"{entry.entry_id}_{block_key}_{peak_type}"

        self._type_name = _tariff_type_name(block_key)
        self._label = _sub_code_label(block_key)

        self.entity_id = f"sensor.{ENTITY_ID_BASE}_{self._id_slug}_{peak_type}"
        self._attr_name = f"{self._type_name} {self._label} {peak_type.replace('_', ' ').title()}"

    @property
    def native_value(self):
        b = self._block(self._key)
        if not b:
            return None
        return getattr(b, self._peak_type, None)


class MeaTouTimeBase(MeaBase):
    """Base class สำหรับ sensor ที่ขึ้นกับช่วงเวลา TOU (Status / Day Type).

    ดูแลการ schedule ให้รีเฟรชเองตามเวลาจริง (09:00 / 22:00 / เที่ยงคืน) โดยไม่ต้องพึ่ง
    รอบสแกนของ coordinator (ซึ่งถี่แค่ทุก 30 วัน) — subclass ต้อง implement _value_at()."""

    _attr_icon = "mdi:clock-check-outline"

    def __init__(self, coordinator: MeaTariffCoordinator, entry: ConfigEntry, block_key: str, folder_path: str,
                 unique_suffix: str, entity_suffix: str, name: str) -> None:
        super().__init__(coordinator, entry)
        self._key = block_key
        self._folder_path = folder_path
        self._attr_unique_id = f"{entry.entry_id}_{block_key}_{unique_suffix}"
        self.entity_id = f"sensor.{ENTITY_ID_BASE}_{self._id_slug}_{entity_suffix}"
        self._attr_name = name
        self._unsub_timer = None

    def _value_at(self, now, holidays: AbstractSet[str]) -> str:
        raise NotImplementedError

    @property
    def native_value(self) -> str:
        now = dt_util.now()
        holidays = (
            self.coordinator.data.get("holidays", frozenset())
            if self.coordinator.data
            else frozenset()
        )
        return self._value_at(now, holidays)

    def _next_change(self, now):
        """Next local datetime at which the answer can change.

        จุดที่เป็นไปได้ที่ค่าจะเปลี่ยน: 09:00, 22:00 (วันนี้/พรุ่งนี้) และเที่ยงคืน
        (สำคัญสำหรับวันหยุด/เสาร์-อาทิตย์เปลี่ยนเป็นวันทำงาน)."""
        candidates = []
        for hour in (9, 22):
            for day_offset in (0, 1):
                candidate = (
                    now.replace(hour=hour, minute=0, second=0, microsecond=0)
                    + timedelta(days=day_offset)
                )
                if candidate > now:
                    candidates.append(candidate)
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        candidates.append(midnight)
        return min(candidates)

    def _remove_timer(self) -> None:
        if self._unsub_timer is not None:
            self._unsub_timer()
            self._unsub_timer = None

    def _schedule_next(self) -> None:
        self._remove_timer()
        next_time = self._next_change(dt_util.now())
        self._unsub_timer = async_track_point_in_time(
            self.hass, self._async_refresh, next_time
        )
        _LOGGER.debug(
            "%s: next TOU refresh scheduled at %s",
            self.entity_id, next_time,
        )

    async def _async_refresh(self, _now) -> None:
        now = dt_util.now()
        if self.coordinator.should_check_holidays(now):
            self.hass.async_create_task(self.coordinator.async_refresh_holidays())
        self.async_write_ha_state()
        self._schedule_next()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._schedule_next()

    async def async_will_remove_from_hass(self) -> None:
        self._remove_timer()
        await super().async_will_remove_from_hass()


class MeaTouStatusSensor(MeaTouTimeBase):
    """Sensor บอกสถานะช่วงเวลา TOU (On Peak / Off Peak)."""

    def __init__(self, coordinator: MeaTariffCoordinator, entry: ConfigEntry, block_key: str, folder_path: str) -> None:
        super().__init__(
            coordinator, entry, block_key, folder_path,
            unique_suffix="tou_time_status", entity_suffix="tou_time_status",
            name="TOU Time Status",
        )

    def _value_at(self, now, holidays: AbstractSet[str]) -> str:
        return _tou_status_at(now, holidays)


class MeaTouDayTypeSensor(MeaTouTimeBase):
    """Sensor บอกประเภทวัน TOU (Holiday / Weekend / Weekday)."""

    def __init__(self, coordinator: MeaTariffCoordinator, entry: ConfigEntry, block_key: str, folder_path: str) -> None:
        super().__init__(
            coordinator, entry, block_key, folder_path,
            unique_suffix="tou_day_type", entity_suffix="tou_day_type",
            name="TOU Day Type",
        )

    def _value_at(self, now, holidays: AbstractSet[str]) -> str:
        return _day_type_at(now, holidays)

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data or {}
        holidays = data.get("holidays", frozenset())
        holiday_names = data.get("holiday_names", {})
        date_str = dt_util.now().strftime("%Y-%m-%d")
        holiday_name = holiday_names.get(date_str) if date_str in holidays else None
        return {
            "holiday_name": holiday_name,
            "holiday_source": data.get("holiday_source"),
            "holiday_years": list(data.get("holiday_years", ())),
            "holidays_count": len(holidays),
            "holidays_updated_at": data.get("holidays_updated_at"),
        }


class MeaServiceChargeSensor(MeaBase):
    """ค่าบริการรายเดือน."""

    _attr_native_unit_of_measurement = CURRENCY
    _attr_icon = "mdi:receipt-text-outline"

    def __init__(self, coordinator: MeaTariffCoordinator, entry: ConfigEntry, block_key: str) -> None:
        super().__init__(coordinator, entry)
        self._key = block_key
        self._attr_unique_id = f"{entry.entry_id}_{block_key}_service_charge"

        self._type_name = _tariff_type_name(block_key)
        label = _sub_code_label(block_key)

        self.entity_id = f"sensor.{ENTITY_ID_BASE}_{self._id_slug}_service_charge"
        self._attr_name = f"{self._type_name} {label} Service Charge"

    @property
    def native_value(self):
        b = self._block(self._key)
        return getattr(b, "service_charge", None) if b else None


class MeaFtSensor(MeaBase):
    """ค่า Ft ปัจจุบัน (บาท/kWh)."""

    _attr_native_unit_of_measurement = f"{CURRENCY}/kWh"
    _attr_icon = "mdi:chart-line-variant"
    _attr_suggested_display_precision = 4

    def __init__(self, coordinator, entry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_ft"
        self._attr_name = "Ft rate"
        self.entity_id = f"sensor.{ENTITY_ID_BASE}_{self._id_slug}_ft_rate"

    @property
    def native_value(self):
        if not self.coordinator.data:
            return None
        return self.coordinator.data.get("ft")

    @property
    def extra_state_attributes(self):
        if not self.coordinator.data:
            return {}
        ft = self.coordinator.data.get("ft")
        return {"satang_per_unit": round(ft * 100, 2) if ft is not None else None}


class MeaFeedInSensor(MeaBase):
    """ราคารับซื้อไฟฟ้า (Feed-in) คงที่ สำหรับผู้ขายไฟฟ้า (บาท/kWh)."""

    _attr_native_unit_of_measurement = f"{CURRENCY}/kWh"
    _attr_icon = "mdi:transmission-tower-export"
    _attr_suggested_display_precision = 3

    def __init__(self, coordinator, entry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_feed_in"
        self._attr_name = "Feed-in Unit Price"
        self.entity_id = f"sensor.{ENTITY_ID_BASE}_{self._id_slug}_feed_in"

    @property
    def native_value(self):
        return FEED_IN_UNIT_PRICE