"""Sensor entities for HearthCycle, backed by /api/v1/stats/overview."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
import logging
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_BASE_URL, DOMAIN
from .coordinator import HearthCycleDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)


def _as_date(value: Any) -> date | None:
    """HearthCycle sends dates as ISO strings; a date sensor needs a real date."""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


@dataclass(frozen=True, kw_only=True)
class HearthCycleSensorEntityDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any]], Any]


SENSOR_DESCRIPTIONS: tuple[HearthCycleSensorEntityDescription, ...] = (
    HearthCycleSensorEntityDescription(
        key="current_cycle_day",
        translation_key="current_cycle_day",
        icon="mdi:calendar-clock",
        value_fn=lambda d: d.get("current_cycle_day"),
    ),
    HearthCycleSensorEntityDescription(
        key="current_phase",
        translation_key="current_phase",
        icon="mdi:progress-clock",
        device_class="enum",
        options=["menstrual", "follicular", "ovulation", "luteal", "unknown"],
        value_fn=lambda d: d.get("current_phase"),
    ),
    HearthCycleSensorEntityDescription(
        key="current_fertility",
        translation_key="current_fertility",
        icon="mdi:egg",
        device_class="enum",
        options=["fertile", "outside_estimated_window", "unknown"],
        value_fn=lambda d: d.get("current_fertility"),
    ),
    HearthCycleSensorEntityDescription(
        key="next_period_start",
        translation_key="next_period_start",
        icon="mdi:calendar-arrow-right",
        device_class="date",
        value_fn=lambda d: _as_date(d.get("next_period_start")),
    ),
    HearthCycleSensorEntityDescription(
        key="ovulation_date",
        translation_key="ovulation_date",
        icon="mdi:calendar-star",
        device_class="date",
        value_fn=lambda d: _as_date(d.get("ovulation_date")),
    ),
    HearthCycleSensorEntityDescription(
        key="fertility_window_start",
        translation_key="fertility_window_start",
        icon="mdi:calendar-start",
        device_class="date",
        entity_registry_enabled_default=False,
        value_fn=lambda d: _as_date(d.get("fertility_window_start")),
    ),
    HearthCycleSensorEntityDescription(
        key="fertility_window_end",
        translation_key="fertility_window_end",
        icon="mdi:calendar-end",
        device_class="date",
        entity_registry_enabled_default=False,
        value_fn=lambda d: _as_date(d.get("fertility_window_end")),
    ),
    HearthCycleSensorEntityDescription(
        key="average_cycle_length",
        translation_key="average_cycle_length",
        icon="mdi:chart-bell-curve",
        native_unit_of_measurement="d",
        state_class="measurement",
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.get("average_cycle_length"),
    ),
    HearthCycleSensorEntityDescription(
        key="luteal_phase",
        translation_key="luteal_phase",
        icon="mdi:calendar-minus",
        native_unit_of_measurement="d",
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.get("luteal_phase"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: HearthCycleDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id][
        "coordinator"
    ]
    async_add_entities(
        HearthCycleSensor(coordinator, entry, description)
        for description in SENSOR_DESCRIPTIONS
    )


class HearthCycleSensor(CoordinatorEntity[HearthCycleDataUpdateCoordinator], SensorEntity):
    """A single stats field from /api/v1/stats/overview."""

    entity_description: HearthCycleSensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: HearthCycleDataUpdateCoordinator,
        entry: ConfigEntry,
        description: HearthCycleSensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="HearthCycle",
            configuration_url=entry.data.get(CONF_BASE_URL),
        )

    @property
    def native_value(self) -> Any:
        overview = (self.coordinator.data or {}).get("overview") or {}
        value = self.entity_description.value_fn(overview)
        options = self.entity_description.options
        if options is not None and value not in options:
            # A value this version doesn't know (a newer HearthCycle) reads as
            # unknown instead of making Home Assistant drop the entity.
            if value is not None:
                _LOGGER.debug("Unexpected %s value from HearthCycle: %r", self.entity_description.key, value)
            return None
        return value
