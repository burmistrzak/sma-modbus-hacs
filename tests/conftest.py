"""Run against Home Assistant Core with temporary storage and no network."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from homeassistant import bootstrap, config_entries, loader
from homeassistant.core import HomeAssistant


@pytest.fixture
async def hass(tmp_path: Path) -> AsyncIterator[HomeAssistant]:
    """Load real config entries, registries and platforms in an isolated instance."""
    (tmp_path / "custom_components").symlink_to(
        Path(__file__).resolve().parents[1] / "custom_components",
        target_is_directory=True,
    )
    instance = HomeAssistant(str(tmp_path))
    loader.async_setup(instance)
    instance.config.skip_pip = True
    instance.config_entries = config_entries.ConfigEntries(instance, {})
    await loader.async_get_custom_components(instance)
    assert await bootstrap.async_load_base_functionality(instance)
    try:
        yield instance
    finally:
        await instance.async_block_till_done()
        await instance.async_stop(force=True)
