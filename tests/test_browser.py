"""Real Chromium check; run with MINICHAT_CHROMIUM=/path/to/chromium if needed."""

import os
import shutil
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock
from urllib.parse import urlparse

import pytest
from playwright.async_api import async_playwright, expect


async def test_task_page_diagnostics_and_delivery_states(plugin, umo, monkeypatch, clock):
    executable = os.environ.get("MINICHAT_CHROMIUM") or shutil.which("chromium")
    r = plugin.runner
    r.update_from_message(umo, "我正在洗澡")
    r.update_from_message(umo, "我要吹头")
    r.started = True
    r._trace_schedule(
        umo, "sample", [{"reason": "sample", "minutes": 20}], next_at=1234567890
    )
    monkeypatch.setattr(r, "_generate", AsyncMock(return_value="你好。再见。"))
    monkeypatch.setattr(r, "_append_assistant_history", AsyncMock())
    monkeypatch.setattr(r, "_finish_cycle", lambda u: None)
    monkeypatch.setattr(r, "should_remind_sleep", lambda u: False)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    await plugin.panel_http.start(port=port)
    try:
        async with async_playwright() as pw:
            executable = executable or pw.chromium.executable_path
            if not Path(executable).exists():
                pytest.skip(
                    "Chromium missing; run python -m playwright install chromium"
                )
            browser = await pw.chromium.launch(executable_path=executable)
            try:
                page = await browser.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))

                async def local_only(route):
                    if urlparse(route.request.url).hostname == "127.0.0.1":
                        await route.continue_()
                    else:
                        await route.abort()

                await page.route("**/*", local_only)
                await page.goto(f"http://127.0.0.1:{port}/")
                await expect(page.locator("#today")).to_contain_text("她记住的习惯")
                await page.set_viewport_size({"width":375,"height":812})
                await page.locator('[data-act="larger"]').click()
                await expect(page.locator("html")).to_have_class("large")
                assert await page.evaluate("document.querySelector('.main').scrollWidth <= innerWidth+1")
                if os.environ.get("MINI_SHOTS"):
                    await page.screenshot(path=os.environ["MINI_SHOTS"]+"/phone.png")
                await page.locator('[data-act="larger"]').click()
                await page.set_viewport_size({"width":1220,"height":870})
                if os.environ.get("MINI_SHOTS"):
                    await page.screenshot(path=os.environ["MINI_SHOTS"]+"/home.png")
                theme = page.locator("#theme")
                await expect(page.locator("#today .positions, #today [data-op=away], [data-act=due-only]")).to_have_count(0)
                await page.emulate_media(color_scheme="light", reduced_motion="no-preference")
                await theme.click()
                await page.wait_for_function("document.documentElement.dataset.theme === 'dark'")
                if await page.evaluate("!!document.startViewTransition"):
                    await page.wait_for_function("document.documentElement.style.getPropertyValue('--pour').startsWith('path')")
                    if os.environ.get("MINI_SHOTS"):
                        await page.wait_for_timeout(670)
                        await page.screenshot(path=os.environ["MINI_SHOTS"]+"/pour.png")
                await page.wait_for_function("!document.documentElement.dataset.pouring")
                if os.environ.get("MINI_SHOTS"):
                    await page.screenshot(path=os.environ["MINI_SHOTS"]+"/night.png")
                await page.reload()
                await expect(theme).to_have_attribute("aria-pressed", "true")
                await page.locator('[data-focus="appointments"]').click()
                await expect(page.locator("#appointments")).to_be_in_viewport()
                for name, value in [("enable_appointment", True), ("appointment_lead_enabled", False),
                                    ("appointment_followup_enabled", False)]:
                    await page.locator('#appointments [data-path="'+name+'"]').set_checked(value)
                await expect(page.locator("#reminder-example")).to_contain_text("只在 12:00 提醒一次")
                scroll = await page.locator(".main").evaluate("e=>e.scrollTop")
                if os.environ.get("MINI_SHOTS"):
                    await page.wait_for_timeout(250)
                    await page.screenshot(path=os.environ["MINI_SHOTS"]+"/reminders.png")
                await theme.click()
                await page.wait_for_function("document.documentElement.dataset.theme === 'light' && !document.documentElement.dataset.pouring")
                assert abs(await page.locator(".main").evaluate("e=>e.scrollTop") - scroll) <= 1
                await expect(page.locator("#appointments [data-path=appointment_lead_enabled]")).not_to_be_checked()
                await page.emulate_media(reduced_motion="reduce")
                await theme.click()
                await expect(theme).to_have_attribute("aria-pressed", "true")
                assert not await page.evaluate("document.documentElement.hasAttribute('data-pouring')")
                await theme.click()
                await page.locator('[data-tab="tasks"]').click()
                await expect(page.locator(".positions button")).to_have_count(3)
                for width in (320, 375, 768):
                    await page.set_viewport_size({"width":width,"height":844})
                    assert await page.evaluate("document.querySelector('.main').scrollWidth <= innerWidth+1")
                await page.set_viewport_size({"width":1220,"height":870})
                for op in ("together", "away", "clear-away"):
                    await page.locator('.positions [data-op="'+op+'"]').click()
                    selected = op if op != "clear-away" else "clear-together"
                    await expect(page.locator('.positions [data-op="'+selected+'"]')).to_have_attribute("aria-pressed","true")
                if os.environ.get("MINI_SHOTS"):
                    await expect(page.locator("#toasts .toast")).to_have_count(0, timeout=12000)
                    await page.screenshot(path=os.environ["MINI_SHOTS"]+"/tasks.png")
                await page.reload()
                await expect(page.locator("#today")).to_contain_text("她记住的习惯")
                await page.locator('[data-tab="tasks"]').click()
                await page.locator('#task-list details').filter(
                    has=page.locator("summary", has_text="最近判定")
                ).locator("summary").click()
                stop_row = page.locator("#task-list .log-row").filter(has_text="结束·吹头")
                await expect(stop_row.locator(".badge")).to_have_text("已记录")
                await expect(stop_row).to_contain_text("按结束信号执行")
                await stop_row.locator('[data-op="undo"]').click()
                await expect(stop_row).to_contain_text("已撤销")
                assert plugin.store.get(umo, "active_event")["name"] == "shower"
                # 取消记录也必须显示已应用，面板撤销恢复原约定。
                r.update_from_message(umo, "我下午三点开会")
                original = r._appointments(umo)
                r.update_from_message(umo, "下午三点的那个安排取消掉")
                assert not r._appointments(umo)
                await page.reload()
                await page.locator('[data-tab="tasks"]').click()
                await page.locator('#task-list details').filter(
                    has=page.locator("summary", has_text="最近判定")
                ).locator("summary").click()
                cancel_row = page.locator("#task-list .log-row").filter(has_text="取消 1 条匹配约定")
                await expect(cancel_row.locator(".badge")).to_have_text("已记录")
                await cancel_row.locator('[data-op="undo"]').click()
                await expect(cancel_row).to_contain_text("已撤销")
                assert r._appointments(umo) == original
                r._clear_appointment(umo)  # 下一阶段单独检查最近一条跨日约定的日期显示。
                r.update_from_message(umo, "我明天下午四点下课")
                await page.reload()
                await page.locator('[data-tab="tasks"]').click()
                expected = datetime.fromtimestamp(r._appointments(umo)[0]["at"], timezone(timedelta(hours=8)))
                await expect(page.locator("#task-list")).to_contain_text(
                    expected.strftime("%Y-%m-%d %H:%M"), timeout=15000
                )
                await expect(page.locator("#task-list")).to_contain_text("排程原因")
                await (
                    page.locator("#task-list details")
                    .filter(has=page.locator("summary", has_text="排程原因"))
                    .locator("summary")
                    .click()
                )
                await expect(page.locator("#task-list")).to_contain_text(
                    "按频率采样：20.0 分钟"
                )
                send = page.locator('#task-list [data-op="send"]')
                plugin.context.send_message.side_effect = [True, False]
                await send.click()
                await expect(
                    page.locator(".toast").filter(has_text="部分发送：1/2 段")
                ).to_be_visible()
                plugin.context.send_message.side_effect = [False]
                await send.click()
                await expect(
                    page.locator(".toast").filter(has_text="没有发出")
                ).to_be_visible()
                plugin.context.send_message.side_effect = None
                monkeypatch.setattr(r, "should_remind_sleep", lambda u: True)
                monkeypatch.setattr(r, "mark_sleep_reminded", lambda u: None)
                await send.click()
                await expect(
                    page.locator(".toast").filter(has_text="已发送，未回复计数")
                ).to_be_visible()
                r.proactive_review.add({"evidence":{"presence":"unknown","activity":"eating","elapsed":9,"remaining":21,"preference":"kiss","preference_days":6,"persona_loaded":True}, "at": clock.now, "umo": umo, "route": "topic", "model": "model_follow_up",
                                         "summary": "想接刚才的话题，问一个新问题。",
                                         "outline": "RECENT/QUESTION",
                                         "reason": "proactive_filtered", "checks": ["reply_received"],
                                         "generated_segments": 2, "filtered_segments": 0, "split_segments": 0,
                                         "planned_segments": 0, "delivered_segments": 0})
                await page.locator('[data-act="review-open"]').click()
                row = page.locator("#review-list .review-row").first
                await expect(row).to_contain_text("已提供角色提示词")
                await expect(row).to_contain_text("亲亲")
                if os.environ.get("MINI_SHOTS"):
                    await page.screenshot(path=os.environ["MINI_SHOTS"]+"/review.png")
                await expect(row).to_contain_text("未发送")
                await expect(row).to_contain_text("有自然的新话可接")
                await expect(row.locator(".review-summary")).to_contain_text("最近的对话可以接着聊，想问一句新的。")
                await expect(row).to_contain_text("你已经回过")
                await expect(row).to_contain_text("生成 2 段 → 核对后 0 段 → 分段后 0 段")
                await page.locator('[data-act="review-refresh"]').click()
                await expect(row).to_contain_text("核对后没有可发送内容")
                plugin.engine_cfg["enable_sleep_reminder"] = True
                clock.now = datetime(2026, 11, 2, 21, 59).timestamp()
                r.update_from_message(umo, "凌晨一点半催我睡觉")
                await page.reload()
                await page.locator('[data-tab="tasks"]').click()
                await expect(page.locator("#task-list")).to_contain_text("定点催睡")
                await expect(page.locator("#task-list")).to_contain_text("2026-11-03 01:30")
                assert not errors
                await page.screenshot(
                    path=str(plugin.data_dir / "minichat-task-page.png"), full_page=True
                )
            finally:
                await browser.close()
    finally:
        await plugin.panel_http.stop()
