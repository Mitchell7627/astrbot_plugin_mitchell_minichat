"""Public package assets and the AstrBot plugin-page contract."""
from pathlib import Path
from types import SimpleNamespace
import secrets
import struct

import yaml

ROOT = Path(__file__).resolve().parents[1]


async def test_view_icon():
    meta = yaml.safe_load((ROOT / "metadata.yaml").read_text(encoding="utf8"))
    view, = meta["views"]
    assert view["name"] == "mini" and view["target"] == "plugin_page"
    icon = ROOT / view["icon"]
    for file, size in [(ROOT / "logo.png", 512), (icon, 96)]:
        data = file.read_bytes()
        assert data.startswith(b"\x89PNG\r\n\x1a\n")
        assert struct.unpack(">II", data[16:24]) == (size, size)
        assert b"eXIf" not in data
    assert icon.name in (icon.parent / "index.html").read_text(encoding="utf8")
    from astrbot.dashboard.services.plugin_page_service import PluginPageService

    plugin = SimpleNamespace(name=meta["name"], activated=True, root_dir_name=ROOT.name, reserved=False)
    manager = SimpleNamespace(
        plugin_store_path=ROOT.parent, context=SimpleNamespace(get_all_stars=lambda: [plugin])
    )
    svc = PluginPageService(manager, config={"dashboard": {"jwt_secret": secrets.token_hex(32)}})
    assert (await svc.get_plugin_page(plugin, "mini")).name == "mini"
    if hasattr(svc, "get_plugin_page_icon"):
        from astrbot.core.message.interactive_ui import ViewSpec

        plugin.views = [ViewSpec.model_validate(view)]
        page = await svc.serialize_plugin_page(plugin, "mini")
        token = page["icon_url"].rsplit("/", 1)[1]
        assert svc.get_plugin_page_icon(plugin.name, "mini", token) == (icon, "image/png")
