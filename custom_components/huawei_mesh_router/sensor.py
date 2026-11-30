"""Support for additional sensors."""

from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Callable, Final

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfDataRate, UnitOfInformation
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .classes import DEVICE_TAG, ConnectedDevice, HuaweiInterfaceType
from .client.classes import MAC_ADDR
from .client.const import CONNECTED_VIA_ID_PRIMARY
from .helpers import (
    generate_entity_id,
    generate_entity_name,
    generate_entity_unique_id,
    get_coordinator,
    get_past_moment,
)
from .options import HuaweiIntegrationOptions
from .update_coordinator import ActiveRoutersWatcher, HuaweiDataUpdateCoordinator

UNITS_CLIENTS: Final = "clients"

_LOGGER = logging.getLogger(__name__)

_FUNCTION_DISPLAYED_NAME_TOTAL_CLIENTS: Final = "total clients"
_FUNCTION_UID_TOTAL_CLIENTS: Final = "sensor_total_clients"

_FUNCTION_DISPLAYED_NAME_CLIENTS: Final = "clients"
_FUNCTION_UID_CLIENTS: Final = "sensor_clients"

_FUNCTION_DISPLAYED_NAME_UPTIME: Final = "uptime"
_FUNCTION_UID_UPTIME: Final = "sensor_uptime"

_FUNCTION_DISPLAYED_NAME_UPLOAD_RATE: Final = "upload rate"
_FUNCTION_UID_UPLOAD_RATE: Final = "sensor_upload_rate"

_FUNCTION_DISPLAYED_NAME_DOWNLOAD_RATE: Final = "download rate"
_FUNCTION_UID_DOWNLOAD_RATE: Final = "sensor_download_rate"

_FUNCTION_DISPLAYED_NAME_WAN_UPLOAD_RATE: Final = "wan upload rate"
_FUNCTION_UID_WAN_UPLOAD_RATE: Final = "sensor_wan_upload_rate"

_FUNCTION_DISPLAYED_NAME_WAN_DOWNLOAD_RATE: Final = "wan download rate"
_FUNCTION_UID_WAN_DOWNLOAD_RATE: Final = "sensor_wan_download_rate"

_FUNCTION_DISPLAYED_NAME_KNOWN_DEVICES: Final = "known devices"
_FUNCTION_UID_KNOWN_DEVICES: Final = "sensor_known_devices"

_FUNCTION_DISPLAYED_NAME_IP_ADDRESS: Final = "ip address"
_FUNCTION_UID_IP_ADDRESS: Final = "sensor_ip_address"

_FUNCTION_DISPLAYED_NAME_MAC_ADDRESS: Final = "mac address"
_FUNCTION_UID_MAC_ADDRESS: Final = "sensor_mac_address"

PERIOD_DAY: Final = "day"
PERIOD_MONTH: Final = "month"

IP_SOURCE_AUTOMATIC: Final = "automatic"
IP_SOURCE_RESERVED: Final = "reserved"

# Bumped when the counter implementation changes in a way that invalidates
# previously restored totals.
COUNTER_VERSION: Final = 2


def map_ip_source(raw_value: str | None) -> str | None:
    """Map the router's AddressSource to automatic/reserved."""
    if not raw_value:
        return None
    value = str(raw_value).strip().lower()
    if value in ("dhcp", "auto", "automatic", "dynamic"):
        return IP_SOURCE_AUTOMATIC
    if "static" in value or "reserv" in value or "manual" in value or "bind" in value:
        return IP_SOURCE_RESERVED
    return value

ENTITY_DOMAIN: Final = "sensor"


# ---------------------------
#   HuaweiSensorEntityDescription
# ---------------------------
@dataclass
class HuaweiSensorEntityDescription(SensorEntityDescription):
    """A class that describes sensor entities."""

    function_name: str | None = None
    function_uid: str | None = None
    device_mac: MAC_ADDR | None = None
    device_name: str | None = None
    name: str | None = None


# ---------------------------
#   HuaweiUptimeSensorEntityDescription
# ---------------------------
@dataclass
class HuaweiUptimeSensorEntityDescription(HuaweiSensorEntityDescription):
    """A class that describes sensor entities."""

    native_unit_of_measurement: str | None = None
    state_class: SensorStateClass | str | None = None
    entity_category: EntityCategory | None = EntityCategory.DIAGNOSTIC
    device_class: str | None = SensorDeviceClass.TIMESTAMP


# ---------------------------
#   HuaweiClientsSensorEntityDescription
# ---------------------------
@dataclass
class HuaweiClientsSensorEntityDescription(HuaweiSensorEntityDescription):
    """A class that describes clients count sensor entities."""

    native_unit_of_measurement: str | None = UNITS_CLIENTS
    state_class: SensorStateClass | str | None = SensorStateClass.MEASUREMENT
    entity_category: EntityCategory | None = EntityCategory.DIAGNOSTIC


# ---------------------------
#   async_setup_entry
# ---------------------------
async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensors for Huawei component."""
    coordinator = get_coordinator(hass, config_entry)

    integration_options = HuaweiIntegrationOptions(config_entry)

    sensors = [
        HuaweiUptimeSensor(
            coordinator,
            HuaweiUptimeSensorEntityDescription(
                key="uptime",
                icon="mdi:timer-outline",
                name=generate_entity_name(
                    _FUNCTION_DISPLAYED_NAME_UPTIME, coordinator.primary_router_name
                ),
                device_mac=None,
                device_name=None,
                function_uid=_FUNCTION_UID_UPTIME,
                function_name=_FUNCTION_DISPLAYED_NAME_UPTIME,
            ),
        ),
        HuaweiConnectedDevicesSensor(
            coordinator,
            HuaweiClientsSensorEntityDescription(
                key="total",
                icon="mdi:account-multiple",
                name=generate_entity_name(
                    _FUNCTION_DISPLAYED_NAME_TOTAL_CLIENTS,
                    coordinator.primary_router_name,
                ),
                device_mac=None,
                device_name=None,
                function_uid=_FUNCTION_UID_TOTAL_CLIENTS,
                function_name=_FUNCTION_DISPLAYED_NAME_TOTAL_CLIENTS,
            ),
            integration_options,
            lambda device: device.is_active,
        ),
    ]

    if integration_options.router_clients_sensors:
        sensors.append(
            HuaweiConnectedDevicesSensor(
                coordinator,
                HuaweiClientsSensorEntityDescription(
                    key="primary",
                    icon="mdi:router-wireless",
                    name=generate_entity_name(
                        _FUNCTION_DISPLAYED_NAME_CLIENTS,
                        coordinator.primary_router_name,
                    ),
                    device_mac=None,
                    device_name=None,
                    function_uid=_FUNCTION_UID_CLIENTS,
                    function_name=_FUNCTION_DISPLAYED_NAME_CLIENTS,
                ),
                integration_options,
                lambda device: device.is_active
                and device.connected_via_id == CONNECTED_VIA_ID_PRIMARY,
            )
        )

    sensors.extend(
        [
            HuaweiWanRateSensor(
                coordinator,
                HuaweiSensorEntityDescription(
                    key="wan_upload_rate",
                    icon="mdi:upload-network",
                    name=generate_entity_name(
                        _FUNCTION_DISPLAYED_NAME_WAN_UPLOAD_RATE,
                        coordinator.primary_router_name,
                    ),
                    device_mac=None,
                    device_name=None,
                    function_uid=_FUNCTION_UID_WAN_UPLOAD_RATE,
                    function_name=_FUNCTION_DISPLAYED_NAME_WAN_UPLOAD_RATE,
                ),
                is_upload=True,
            ),
            HuaweiWanRateSensor(
                coordinator,
                HuaweiSensorEntityDescription(
                    key="wan_download_rate",
                    icon="mdi:download-network",
                    name=generate_entity_name(
                        _FUNCTION_DISPLAYED_NAME_WAN_DOWNLOAD_RATE,
                        coordinator.primary_router_name,
                    ),
                    device_mac=None,
                    device_name=None,
                    function_uid=_FUNCTION_UID_WAN_DOWNLOAD_RATE,
                    function_name=_FUNCTION_DISPLAYED_NAME_WAN_DOWNLOAD_RATE,
                ),
                is_upload=False,
            ),
            HuaweiKnownDevicesSensor(
                coordinator,
                HuaweiSensorEntityDescription(
                    key="known_devices",
                    icon="mdi:devices",
                    name=generate_entity_name(
                        _FUNCTION_DISPLAYED_NAME_KNOWN_DEVICES,
                        coordinator.primary_router_name,
                    ),
                    device_mac=None,
                    device_name=None,
                    function_uid=_FUNCTION_UID_KNOWN_DEVICES,
                    function_name=_FUNCTION_DISPLAYED_NAME_KNOWN_DEVICES,
                ),
            ),
        ]
    )

    async_add_entities(sensors)

    watch_for_client_sensors(coordinator, config_entry, async_add_entities)

    watch_for_additional_routers(
        coordinator, config_entry, integration_options, async_add_entities
    )


# ---------------------------
#   watch_for_additional_routers
# ---------------------------
def watch_for_additional_routers(
    coordinator: HuaweiDataUpdateCoordinator,
    config_entry: ConfigEntry,
    integration_options: HuaweiIntegrationOptions,
    async_add_entities: AddEntitiesCallback,
):
    watcher: ActiveRoutersWatcher = ActiveRoutersWatcher(coordinator)
    known_client_sensors: dict[MAC_ADDR, HuaweiConnectedDevicesSensor] = {}
    known_uptime_sensors: dict[MAC_ADDR, HuaweiUptimeSensor] = {}

    @callback
    def on_router_added(mac: MAC_ADDR, router: ConnectedDevice) -> None:
        """When a new mesh router is detected."""
        new_entities = []

        if integration_options.router_clients_sensors and not known_client_sensors.get(
            mac
        ):
            description = HuaweiClientsSensorEntityDescription(
                key=mac,
                icon="mdi:router-wireless",
                name=generate_entity_name(
                    _FUNCTION_DISPLAYED_NAME_CLIENTS,
                    router.name,
                ),
                device_mac=mac,
                device_name=router.name,
                function_uid=_FUNCTION_UID_CLIENTS,
                function_name=_FUNCTION_DISPLAYED_NAME_CLIENTS,
            )
            entity = HuaweiConnectedDevicesSensor(
                coordinator,
                description,
                integration_options,
                lambda device, via_id=mac: device.is_active
                and device.connected_via_id == via_id,
            )
            known_client_sensors[mac] = entity
            new_entities.append(entity)

        if not known_uptime_sensors.get(mac):
            description = HuaweiUptimeSensorEntityDescription(
                key="uptime",
                icon="mdi:timer-outline",
                name=generate_entity_name(
                    _FUNCTION_DISPLAYED_NAME_UPTIME,
                    router.name,
                ),
                device_mac=mac,
                device_name=router.name,
                function_uid=_FUNCTION_UID_UPTIME,
                function_name=_FUNCTION_DISPLAYED_NAME_UPTIME,
            )
            entity = HuaweiUptimeSensor(coordinator, description)
            known_uptime_sensors[mac] = entity
            new_entities.append(entity)

        if new_entities:
            async_add_entities(new_entities)

    @callback
    def coordinator_updated() -> None:
        """Update the status of the device."""
        watcher.look_for_changes(on_router_added)

    config_entry.async_on_unload(coordinator.async_add_listener(coordinator_updated))
    coordinator_updated()


# ---------------------------
#   HuaweiSensor
# ---------------------------
class HuaweiSensor(CoordinatorEntity[HuaweiDataUpdateCoordinator], SensorEntity):
    entity_description: HuaweiSensorEntityDescription

    def __init__(
        self,
        coordinator: HuaweiDataUpdateCoordinator,
        description: HuaweiSensorEntityDescription,
    ) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_device_info = coordinator.get_device_info(description.device_mac)
        self._attr_unique_id = generate_entity_unique_id(
            coordinator, description.function_uid, description.device_mac
        )
        self.entity_id = generate_entity_id(
            coordinator,
            ENTITY_DOMAIN,
            description.function_name,
            description.device_name,
        )

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return self.coordinator.is_router_online(self.entity_description.device_mac)

    async def async_added_to_hass(self) -> None:
        """Run when entity about to be added to hass."""
        await super().async_added_to_hass()
        self._handle_coordinator_update()
        _LOGGER.debug("%s added to hass", self.name)


# ---------------------------
#   HuaweiUptimeSensor
# ---------------------------
class HuaweiUptimeSensor(HuaweiSensor):
    entity_description: HuaweiUptimeSensorEntityDescription
    _attr_native_value: datetime | None = None

    def __init__(
        self,
        coordinator: HuaweiDataUpdateCoordinator,
        description: HuaweiUptimeSensorEntityDescription,
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, description)
        self._attr_native_value = None
        self._attr_extra_state_attributes = {}

    @callback
    def _handle_coordinator_update(self) -> None:
        router_info = self.coordinator.get_router_info(
            self.entity_description.device_mac
        )
        if not router_info:
            return
        uptime_seconds = router_info.uptime
        self._attr_native_value = get_past_moment(uptime_seconds)
        self._attr_extra_state_attributes["seconds"] = uptime_seconds
        super()._handle_coordinator_update()


# ---------------------------
#   HuaweiConnectedDevicesSensor
# ---------------------------
class HuaweiConnectedDevicesSensor(HuaweiSensor):
    entity_description: HuaweiClientsSensorEntityDescription
    _attr_native_value: int = 0

    def __init__(
        self,
        coordinator: HuaweiDataUpdateCoordinator,
        description: HuaweiClientsSensorEntityDescription,
        integration_options: HuaweiIntegrationOptions,
        devices_predicate: Callable[[ConnectedDevice], bool],
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, description)

        self._integration_options = integration_options
        self._attr_native_value = 0
        self._attr_extra_state_attributes = {}
        self._devices_predicate: Callable[[ConnectedDevice], bool] = devices_predicate

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""

        tags_enabled = self._integration_options.devices_tags

        total_clients: int = 0
        guest_clients: int = 0
        hilink_clients: int = 0
        wireless_clients: int = 0
        lan_clients: int = 0
        wifi_2_4_clients: int = 0
        wifi_5_clients: int = 0

        untagged_clients: int = 0
        tagged_devices: dict[DEVICE_TAG, int] = {}

        if tags_enabled:
            for tag in self.coordinator.tags_map.get_all_tags():
                tagged_devices[tag] = 0

        for device in self.coordinator.connected_devices.values():
            if not self._devices_predicate(device):
                continue

            total_clients += 1

            if device.is_guest:
                guest_clients += 1
            if device.is_hilink:
                hilink_clients += 1

            if device.interface_type == HuaweiInterfaceType.INTERFACE_LAN:
                lan_clients += 1
            elif device.interface_type == HuaweiInterfaceType.INTERFACE_2_4GHZ:
                wireless_clients += 1
                wifi_2_4_clients += 1
            elif device.interface_type == HuaweiInterfaceType.INTERFACE_5GHZ:
                wireless_clients += 1
                wifi_5_clients += 1

            if tags_enabled:
                if device.tags is None or len(device.tags) == 0:
                    untagged_clients += 1
                else:
                    for tag in device.tags:
                        if tag in tagged_devices:
                            tagged_devices[tag] += 1
                        else:
                            tagged_devices[tag] = 1

        self._attr_native_value = total_clients

        self._attr_extra_state_attributes["guest_clients"] = guest_clients
        self._attr_extra_state_attributes["hilink_clients"] = hilink_clients
        self._attr_extra_state_attributes["wireless_clients"] = wireless_clients
        self._attr_extra_state_attributes["lan_clients"] = lan_clients
        self._attr_extra_state_attributes["wifi_2_4_clients"] = wifi_2_4_clients
        self._attr_extra_state_attributes["wifi_5_clients"] = wifi_5_clients

        if tags_enabled:
            for tag, count in tagged_devices.items():
                self._attr_extra_state_attributes[f"tagged_{tag}_clients"] = count
            self._attr_extra_state_attributes[f"untagged_clients"] = untagged_clients

        super()._handle_coordinator_update()


# ---------------------------
#   watch_for_client_rate_sensors
# ---------------------------
def watch_for_client_sensors(
    coordinator: HuaweiDataUpdateCoordinator,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create rate and address sensors for every connected client device."""
    known: dict[MAC_ADDR, list[HuaweiSensor]] = {}

    @callback
    def coordinator_updated() -> None:
        new_entities: list[HuaweiSensor] = []
        for mac, device in coordinator.connected_devices.items():
            if device.is_router or mac in known:
                continue

            entities = [
                HuaweiClientRateSensor(coordinator, mac, device.name, True),
                HuaweiClientRateSensor(coordinator, mac, device.name, False),
                HuaweiClientInfoSensor(coordinator, mac, device.name, True),
                HuaweiClientInfoSensor(coordinator, mac, device.name, False),
                HuaweiClientTrafficSensor(coordinator, mac, device.name, PERIOD_DAY, True),
                HuaweiClientTrafficSensor(coordinator, mac, device.name, PERIOD_DAY, False),
                HuaweiClientTrafficSensor(
                    coordinator, mac, device.name, PERIOD_MONTH, True
                ),
                HuaweiClientTrafficSensor(
                    coordinator, mac, device.name, PERIOD_MONTH, False
                ),
            ]
            known[mac] = entities
            new_entities.extend(entities)

        if new_entities:
            async_add_entities(new_entities)

    config_entry.async_on_unload(coordinator.async_add_listener(coordinator_updated))
    coordinator_updated()


# ---------------------------
#   HuaweiClientRateSensor
# ---------------------------
class HuaweiClientRateSensor(HuaweiSensor):
    """Current upload or download rate of a single client device."""

    _attr_native_unit_of_measurement = UnitOfDataRate.KILOBYTES_PER_SECOND
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_value: float = 0

    def __init__(
        self,
        coordinator: HuaweiDataUpdateCoordinator,
        device_mac: MAC_ADDR,
        device_name: str,
        is_upload: bool,
    ) -> None:
        """Initialize."""
        function_uid = (
            _FUNCTION_UID_UPLOAD_RATE if is_upload else _FUNCTION_UID_DOWNLOAD_RATE
        )
        function_name = (
            _FUNCTION_DISPLAYED_NAME_UPLOAD_RATE
            if is_upload
            else _FUNCTION_DISPLAYED_NAME_DOWNLOAD_RATE
        )
        description = HuaweiSensorEntityDescription(
            key=f"{device_mac}_{function_uid}",
            icon="mdi:upload-network-outline" if is_upload else "mdi:download-network-outline",
            name=generate_entity_name(function_name, device_name),
            device_mac=device_mac,
            device_name=device_name,
            function_uid=function_uid,
            function_name=function_name,
        )
        super().__init__(coordinator, description)
        # A client is not a router, so it needs the client device entry.
        self._attr_device_info = coordinator.get_client_device_info(device_mac)
        self._is_upload = is_upload

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return self.coordinator.is_router_online()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        device = self.coordinator.connected_devices.get(
            self.entity_description.device_mac
        )
        if device is None:
            self._attr_native_value = 0
        elif self._is_upload:
            self._attr_native_value = device.upload_rate_kilobytes_s
        else:
            self._attr_native_value = device.download_rate_kilobytes_s
        super()._handle_coordinator_update()


# ---------------------------
#   HuaweiClientInfoSensor
# ---------------------------
class HuaweiClientInfoSensor(HuaweiSensor):
    """Diagnostic IP or MAC address of a single client device."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_value: str | None = None

    def __init__(
        self,
        coordinator: HuaweiDataUpdateCoordinator,
        device_mac: MAC_ADDR,
        device_name: str,
        is_mac: bool,
    ) -> None:
        """Initialize."""
        function_uid = (
            _FUNCTION_UID_MAC_ADDRESS if is_mac else _FUNCTION_UID_IP_ADDRESS
        )
        function_name = (
            _FUNCTION_DISPLAYED_NAME_MAC_ADDRESS
            if is_mac
            else _FUNCTION_DISPLAYED_NAME_IP_ADDRESS
        )
        description = HuaweiSensorEntityDescription(
            key=f"{device_mac}_{function_uid}",
            icon="mdi:network" if is_mac else "mdi:ip-network",
            name=generate_entity_name(function_name, device_name),
            device_mac=device_mac,
            device_name=device_name,
            function_uid=function_uid,
            function_name=function_name,
        )
        super().__init__(coordinator, description)
        self._attr_device_info = coordinator.get_client_device_info(device_mac)
        self._is_mac = is_mac
        self._attr_extra_state_attributes = {}

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return self.coordinator.is_router_online()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        device = self.coordinator.connected_devices.get(
            self.entity_description.device_mac
        )
        if device is None:
            self._attr_native_value = None
        elif self._is_mac:
            self._attr_native_value = device.mac
        else:
            self._attr_native_value = device.ip_address
            source = map_ip_source(device.ip_source)
            if source:
                self._attr_extra_state_attributes["ip_source"] = source
        super()._handle_coordinator_update()


# ---------------------------
#   HuaweiClientTrafficSensor
# ---------------------------
class HuaweiClientTrafficSensor(HuaweiSensor, RestoreEntity):
    """Bytes a client transferred during the current day or month.

    The router reports only instantaneous rates, so this integrates
    rate x elapsed time between coordinator updates, restores the total
    across restarts, and resets it when the day or month changes.
    """

    _attr_native_unit_of_measurement = UnitOfInformation.BYTES
    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 0
    _attr_native_value: float = 0

    def __init__(
        self,
        coordinator: HuaweiDataUpdateCoordinator,
        device_mac: MAC_ADDR,
        device_name: str,
        period: str,
        is_upload: bool,
    ) -> None:
        """Initialize."""
        self._period = period
        self._is_upload = is_upload
        display_period = "daily" if period == PERIOD_DAY else "monthly"
        direction = "upload" if is_upload else "download"
        function_uid = f"sensor_{period}_{direction}_bytes"
        function_name = f"{display_period} {direction} bytes"
        description = HuaweiSensorEntityDescription(
            key=f"{device_mac}_{function_uid}",
            icon="mdi:upload" if is_upload else "mdi:download",
            name=generate_entity_name(function_name, device_name),
            device_mac=device_mac,
            device_name=device_name,
            function_uid=function_uid,
            function_name=function_name,
        )
        super().__init__(coordinator, description)
        self._attr_device_info = coordinator.get_client_device_info(device_mac)
        self._total = 0.0
        self._bucket: str | None = None
        self._previous_sample: datetime | None = None
        self._previous_rate: float | None = None
        self._previous_bytes: int | None = None
        self._attr_extra_state_attributes = {}
        self._attr_last_reset = None

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return self.coordinator.is_router_online()

    def _bucket_key(self, moment: datetime) -> str:
        local = dt_util.as_local(moment)
        return local.strftime("%Y-%m-%d") if self._period == PERIOD_DAY else local.strftime("%Y-%m")

    def _period_start(self, moment: datetime) -> datetime:
        local = dt_util.as_local(moment)
        if self._period == PERIOD_DAY:
            return local.replace(hour=0, minute=0, second=0, microsecond=0)
        return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    async def async_added_to_hass(self) -> None:
        """Restore the accumulated total and the period it belongs to."""
        last_state = await self.async_get_last_state()
        await super().async_added_to_hass()

        now = dt_util.utcnow()
        bucket = self._bucket_key(now)
        restored = 0.0
        if last_state is not None:
            try:
                restored = float(last_state.state)
            except (TypeError, ValueError):
                restored = 0.0
            if last_state.attributes.get("period") != bucket:
                restored = 0.0
            if last_state.attributes.get("counter_version") != COUNTER_VERSION:
                # Older builds counted by integrating rates and one build could
                # credit a reconnecting device with its lifetime total; start
                # such counters from zero once.
                restored = 0.0

        self._bucket = bucket
        self._total = restored
        self._attr_last_reset = self._period_start(now)
        self._attr_native_value = round(self._total)
        self._attr_extra_state_attributes["period"] = bucket
        self._attr_extra_state_attributes["counter_version"] = COUNTER_VERSION
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        now = dt_util.utcnow()
        bucket = self._bucket_key(now)

        if self._bucket is None:
            self._bucket = bucket
            self._attr_last_reset = self._period_start(now)
        elif bucket != self._bucket:
            # New day or month: start the counter over.
            self._total = 0.0
            self._bucket = bucket
            self._attr_last_reset = self._period_start(now)

        device = self.coordinator.connected_devices.get(
            self.entity_description.device_mac
        )
        current_rate = None
        current_bytes = None
        if device is not None:
            current_rate = (
                float(device.upload_rate_kilobytes_s)
                if self._is_upload
                else float(device.download_rate_kilobytes_s)
            )
            # The router reports cumulative Tx/Rx kilobytes per device; their
            # delta is exact regardless of the polling interval.
            kbytes = device.tx_kbytes if self._is_upload else device.rx_kbytes
            if kbytes is not None:
                current_bytes = kbytes * 1024

        if (
            device is not None
            and device.is_active
            and self._previous_sample is not None
        ):
            if current_bytes is not None and self._previous_bytes is not None:
                delta = current_bytes - self._previous_bytes
                if delta < 0:
                    # The router counter restarted (router reboot or lease reset).
                    delta = current_bytes
                self._total += delta
            elif current_rate is not None and self._previous_rate is not None:
                elapsed = (now - self._previous_sample).total_seconds()
                if 0 < elapsed <= 3600:
                    # Fallback: trapezoidal integration of the sampled rates.
                    average_rate = (self._previous_rate + current_rate) / 2.0
                    self._total += average_rate * 1024.0 * elapsed

        self._previous_sample = now
        if device is None or not device.is_active:
            # The router keeps cumulative counters per connection: re-baseline on
            # the next active sample so a reconnecting device is not credited with
            # everything it transferred since the router booted.
            self._previous_rate = None
            self._previous_bytes = None
        else:
            self._previous_rate = current_rate
            self._previous_bytes = current_bytes
        self._attr_native_value = round(self._total)
        self._attr_extra_state_attributes["period"] = self._bucket
        self._attr_extra_state_attributes["counter_version"] = COUNTER_VERSION
        self._attr_extra_state_attributes["source"] = (
            "router_counter" if self._previous_bytes is not None else "rate_integration"
        )
        super()._handle_coordinator_update()


# ---------------------------
#   HuaweiWanRateSensor
# ---------------------------
class HuaweiWanRateSensor(HuaweiSensor):
    """Current WAN upload or download rate of the primary router."""

    _attr_native_unit_of_measurement = UnitOfDataRate.KILOBYTES_PER_SECOND
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_value: float = 0

    def __init__(
        self,
        coordinator: HuaweiDataUpdateCoordinator,
        description: HuaweiSensorEntityDescription,
        is_upload: bool,
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, description)
        self._is_upload = is_upload

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return self.coordinator.is_router_online()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        wan_info = self.coordinator.get_wan_info()
        if wan_info is None:
            self._attr_native_value = 0
        elif self._is_upload:
            self._attr_native_value = wan_info.upload_rate
        else:
            self._attr_native_value = wan_info.download_rate
        super()._handle_coordinator_update()


# ---------------------------
#   HuaweiKnownDevicesSensor
# ---------------------------
class HuaweiKnownDevicesSensor(HuaweiSensor):
    """Number of client devices known to the mesh, with a compact device list."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "devices"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_value: int = 0

    def __init__(
        self,
        coordinator: HuaweiDataUpdateCoordinator,
        description: HuaweiSensorEntityDescription,
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, description)
        self._attr_native_value = 0
        self._attr_extra_state_attributes = {}

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        devices = [
            device
            for device in self.coordinator.connected_devices.values()
            if not device.is_router
        ]
        self._attr_native_value = len(devices)

        self._attr_extra_state_attributes["active"] = sum(
            1 for device in devices if device.is_active
        )
        self._attr_extra_state_attributes["inactive"] = sum(
            1 for device in devices if not device.is_active
        )
        self._attr_extra_state_attributes["device_list"] = [
            {
                "name": device.name,
                "mac": device.mac,
                "ip": device.ip_address,
                "ip_source": map_ip_source(device.ip_source),
                "active": device.is_active,
                "via": device.connected_via_name,
                "upload": device.upload_rate_kilobytes_s,
                "download": device.download_rate_kilobytes_s,
            }
            for device in sorted(devices, key=lambda item: (item.name or "").lower())
        ]

        super()._handle_coordinator_update()

