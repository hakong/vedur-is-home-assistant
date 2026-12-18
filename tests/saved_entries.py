"""Load historical standalone entries without shipping obsolete setup forms."""

from homeassistant.config_entries import ConfigEntry


async def add_saved_entry(hass, uid, data, title=None):
    entry = ConfigEntry(
        version=1,
        minor_version=1,
        domain="vedur_is",
        title=title or uid,
        data=data,
        source="user",
        options={},
        unique_id=uid,
        discovery_keys={},
        subentries_data={},
    )
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    return entry
