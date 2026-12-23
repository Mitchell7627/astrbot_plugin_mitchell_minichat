"""Real Chromium check; run with MINICHAT_CHROMIUM=/path/to/chromium if needed."""

import os
import shutil
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock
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
                await page.add_init_script("localStorage.setItem('miniLarge','1')")
                plugin.store.set(umo,"next_at",clock.now+20*60)
                r.timers[umo]=Mock(done=lambda:False)
                await page.goto(f"http://127.0.0.1:{port}/")
                await expect(page.locator("#today")).to_contain_text("最近动态")
                await page.set_viewport_size({"width":375,"height":812})
                await expect(page.locator('[data-act="larger"]')).to_have_count(0)
                await expect(page.locator("html")).not_to_have_class("large")
                await expect(page.locator("#theme")).to_be_visible()
                await page.emulate_media(color_scheme="light", reduced_motion="reduce")
                page.set_default_timeout(8000)
                config = page.locator('[data-tab="config"]')
                back = page.locator('[data-back]')
                freq = page.locator('[data-open="prob"]')
                interval = page.locator('#prob [data-path="schedule_settings.min_interval_minutes"]')
                await config.click()
                await expect(freq).to_be_visible()
                if os.environ.get("MINI_SHOTS"):
                    await page.screenshot(path=os.environ["MINI_SHOTS"]+"/index.png")
                await freq.click()
                await page.locator("#curves > summary").click()
                await expect(page.locator("#chart-base .pin-label")).to_have_text("已排程")
                fab = page.get_by_role("button",name="保存频率设置",exact=True)
                await expect(fab).to_be_hidden()
                await interval.fill(str(int(await interval.input_value())+1))
                await expect(fab).to_be_visible()
                await page.keyboard.press("Tab")
                await fab.focus()
                assert await fab.evaluate("""el=>el.offsetWidth===el.offsetHeight &&
                    !el.textContent.trim() && getComputedStyle(el,'::before').content.includes('保存频率设置')""")
                for mode in ("light","dark"):
                    await expect(page.locator("html")).to_have_attribute("data-theme",mode)
                    assert await fab.evaluate(r"""el => {
                        const s=getComputedStyle(el);
                        const l=c=>Number(c.match(/\d+/)[0]);
                        return Math.abs(l(s.color)-l(s.backgroundColor))>150 &&
                            s.color===getComputedStyle(el.querySelector("path")).fill &&
                            ((l(s.backgroundColor)>150)===(document.documentElement.dataset.theme==="light"));
                    }""")
                    for width in (320,390,768,1706):
                        await page.set_viewport_size({"width":width,"height":900})
                        assert await page.evaluate("""() => {
                            const rect=s=>document.querySelector(s).getBoundingClientRect();
                            const pin=rect('#chart-base .pin-label'), chart=rect('#chart-base');
                            const layer=getComputedStyle(document.querySelector('.app'),'::before');
                            return pin.top>rect('#prob-base-card .note').bottom+3 &&
                                pin.bottom<=chart.top && pin.left>=chart.left-1 && pin.right<=chart.right+1 &&
                                parseFloat(layer.width)>=innerWidth-1 && layer.backgroundImage.includes('linear-gradient') &&
                                getComputedStyle(document.querySelector('.topbar')).backdropFilter==='none';
                        }"""), (width,mode)
                    if os.environ.get("MINI_SHOTS"):
                        await page.wait_for_timeout(450)
                        await page.screenshot(path=os.environ["MINI_SHOTS"]+"/frequency-"+mode+".png")
                        await page.locator(".main").evaluate("el=>el.scrollTop=475")
                        await page.wait_for_timeout(120)
                        await page.screenshot(path=os.environ["MINI_SHOTS"]+"/scrolled-"+mode+".png")
                        await page.locator(".main").evaluate("el=>el.scrollTop=0")
                    await page.locator("#theme").click()
                page.once("dialog",lambda dialog:dialog.accept())
                await page.locator("#discard").click()
                await expect(fab).to_be_hidden()
                await page.locator('[data-tab="overview"]').click()
                await page.set_viewport_size({"width":375,"height":812})
                assert await page.evaluate("document.querySelector('.main').scrollWidth <= innerWidth+1")
                if os.environ.get("MINI_SHOTS"):
                    await page.screenshot(path=os.environ["MINI_SHOTS"]+"/phone.png")
                await expect(page.locator("#today")).to_contain_text("下次判断")
                r.timers.pop(umo)
                plugin.store.pop(umo,"next_at")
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
                    await page.evaluate("window.pourStart=performance.now()")
                    if os.environ.get("MINI_SHOTS"):
                        await page.wait_for_timeout(670)
                        await page.screenshot(path=os.environ["MINI_SHOTS"]+"/pour.png")
                    await page.evaluate("document.querySelector('.main').dispatchEvent(new Event('scroll'))")
                    await page.wait_for_function("!document.documentElement.dataset.pouring")
                    assert await page.evaluate("performance.now()-window.pourStart") > 1700
                await page.wait_for_function("!document.documentElement.dataset.pouring")
                if os.environ.get("MINI_SHOTS"):
                    await page.screenshot(path=os.environ["MINI_SHOTS"]+"/night.png")
                for tab, name in zip(("tasks","review","habits","config","overview"),("安排","自检","习惯","设置","首页")):
                    await page.locator('[data-tab="'+tab+'"]').click()
                    await expect(page.locator("#page-title")).to_have_text(name)
                    for width in (320,390,768):
                        await page.set_viewport_size({"width":width,"height":844})
                        await page.wait_for_timeout(120)
                        overshoot=await page.evaluate("""() => Array.from(document.querySelectorAll('.main *:not(option),#tabs *')).filter(n=>n.getBoundingClientRect().right>innerWidth+1).map(n=>n.id+':'+n.className+':'+Math.round(n.getBoundingClientRect().right)).slice(0,10)""")
                        assert await page.evaluate("document.querySelector('.main').scrollWidth <= innerWidth+1 && document.querySelector('#tabs').scrollWidth <= document.querySelector('#tabs').clientWidth+2"), (tab, width, str(overshoot))
                await page.set_viewport_size({"width":1220,"height":870})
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
                await expect(page.locator("#today")).to_contain_text("最近动态")
                await page.locator('[data-tab="tasks"]').click()
                await page.locator('#task-list details.task-log').filter(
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
                await page.locator('#task-list details.task-log').filter(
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
                await expect(page.locator("#today")).to_contain_text("明天 16:00")
                await expect(page.locator("#task-list")).to_contain_text("排程原因")
                await (
                    page.locator("#task-list details.task-log")
                    .filter(has=page.locator("summary", has_text="排程原因"))
                    .locator("summary")
                    .click()
                )
                await expect(page.locator("#task-list")).to_contain_text(
                    "按频率采样：20.0 分钟"
                )
                send = page.locator('#task-list [data-op="send"]')
                plugin.context.send_message.side_effect = [True, False]
                if not await send.is_visible():
                    await page.locator("#task-list summary",has_text="管理与发送").click()
                page.once("dialog",lambda dialog:dialog.accept())
                await send.click()
                await expect(
                    page.locator(".toast").filter(has_text="部分发送：1/2 段")
                ).to_be_visible()
                plugin.context.send_message.side_effect = [False]
                if not await send.is_visible():
                    await page.locator("#task-list summary",has_text="管理与发送").click()
                page.once("dialog",lambda dialog:dialog.accept())
                await send.click()
                await expect(
                    page.locator(".toast").filter(has_text="没有发出")
                ).to_be_visible()
                plugin.context.send_message.side_effect = None
                monkeypatch.setattr(r, "should_remind_sleep", lambda u: True)
                monkeypatch.setattr(r, "mark_sleep_reminded", lambda u: None)
                if not await send.is_visible():
                    await page.locator("#task-list summary",has_text="管理与发送").click()
                page.once("dialog",lambda dialog:dialog.accept())
                await send.click()
                await expect(
                    page.locator(".toast").filter(has_text="已发送，未回复计数")
                ).to_be_visible()
                r.proactive_review.add({"evidence":{"presence":"unknown","activity":"eating","elapsed":9,"remaining":21,"preference":"kiss","preference_days":6,"persona_loaded":True}, "at": clock.now, "umo": umo, "route": "topic", "model": "model_follow_up",
                                         "summary": "想接刚才的话题，问一个新问题。",
                                         "outline": "RECENT/QUESTION",
                                         "persona": "测试角色", "persona_state": "loaded",
                                         "voice_sources": ["recent_voice", "recent_opening"],
                                         "reason": "proactive_filtered",
                                         "checks": ["reply_received", "review_metadata_removed"],
                                         "generated_segments": 2, "filtered_segments": 0, "split_segments": 0,
                                         "planned_segments": 0, "delivered_segments": 0})
                await page.locator('[data-act="review-open"]').click()
                row = page.locator("#review-list .review-row").first
                await row.locator("summary").click()
                await expect(row).to_contain_text("已提供角色提示词")
                await expect(row).to_contain_text("亲亲")
                if os.environ.get("MINI_SHOTS"):
                    await page.screenshot(path=os.environ["MINI_SHOTS"]+"/review.png")
                await expect(row).to_contain_text("未发送")
                await expect(row).to_contain_text("有自然的新话可接")
                await expect(row).to_contain_text("人格已加载 · 想问一句新的 · 参考上一轮开场 · 参考近期口吻")
                await expect(row.locator(".review-summary")).to_contain_text("最近的对话可以接着聊，想问一句新的。")
                await expect(row).to_contain_text("你已经回过")
                await expect(row).to_contain_text("生成 2 段 → 核对后 0 段 → 分段后 0 段")
                await expect(row).to_contain_text("自检说明已与发送正文分开")
                await page.locator('[data-act="review-refresh"]').click()
                await expect(row).to_contain_text("核对后没有可发送内容")
                assert await row.evaluate("n=>n.open")
                from astrbot_plugin_mitchell_minichat.core import discovery
                learned=r.store.get(umo,"rhythm")
                discovery.observe(learned,"我在吃饭，陪我聊聊今天的趣事",clock.now)
                sends = plugin.context.send_message.await_count
                await page.locator('[data-tab="habits"]').click()
                await expect(page.locator("#page-title")).to_have_text("习惯")
                await expect(page.locator("#tabs button svg")).to_have_count(5)
                await expect(page.locator("#profile")).to_contain_text("相处习惯")
                if os.environ.get("MINI_SHOTS"):
                    await page.set_viewport_size({"width":390,"height":844})
                    await page.locator("#theme").click()
                    await page.screenshot(path=os.environ["MINI_SHOTS"]+"/habits.png")
                    await page.locator("#theme").click()
                    await page.set_viewport_size({"width":1220,"height":870})
                await page.locator("#learn-options > summary").click()
                await page.locator('[data-profile="mode"][data-key="smart"]').click()
                await expect(page.locator('[data-profile="mode"][data-key="smart"]')).to_have_attribute("aria-pressed","true")
                await page.locator('[data-profile="mode"][data-key="basic"]').click()
                await expect(page.locator('[data-profile="mode"][data-key="basic"]')).to_have_attribute("aria-pressed","true")
                await page.locator("#preferences > summary").click()
                await page.locator(".trait").first.locator("summary").click()
                await page.locator('[data-profile="avoid"][data-key="kiss"]').click()
                await expect(page.locator(".trait").first).to_contain_text("避开 ·")
                item=page.locator("#discoveries details").filter(has_text="聊今天的趣事")
                await page.locator("#discoveries > summary").click()
                await item.locator("summary").click()
                await item.locator('[data-profile="scene_like"]').click()
                await expect(item).to_contain_text("已确认")
                if os.environ.get("MINI_SHOTS"):
                    await item.scroll_into_view_if_needed()
                    await page.locator("#discoveries").screenshot(path=os.environ["MINI_SHOTS"]+"/discovered.png")
                await item.locator('[data-profile="scene_avoid"]').click()
                await expect(item).to_contain_text("已避开")
                page.once("dialog",lambda dialog:dialog.accept())
                await item.locator('[data-profile="forget_scene"]').click()
                await expect(item).to_have_count(0)
                await page.locator("#meal-details > summary").click()
                lunch = page.locator('[data-meal="lunch"]')
                await expect(lunch).to_contain_text("还在学习")
                await expect(lunch.locator('[name="enabled"]')).not_to_be_checked()
                await lunch.locator('[name="enabled"]').check()
                await lunch.locator('[name="mode"]').select_option("manual")
                await lunch.locator('[name="start"]').fill("12:00")
                await lunch.locator('[name="end"]').fill("12:45")
                await lunch.locator('[name="lead_minutes"]').fill("15")
                await page.locator("#habits-save").click()
                await expect(page.locator(".toast").filter(has_text="相处与饭点已保存")).to_be_visible()
                await expect(lunch).to_contain_text("11:45")
                await lunch.locator('[name="pause_today"]').check()
                await page.locator("#habits-save").click()
                await expect(lunch).to_contain_text("今天 暂停")
                # Independent meal drafts never follow the selected friend.
                other="test:FriendMessage:2"
                r.cfg["session_list"].append(other)
                await page.locator('[data-act="refresh"]').click()
                sel=page.locator("#habits-umo")
                await expect(sel).to_be_visible()
                lead=lunch.locator('[name="lead_minutes"]')
                await lead.fill("24")
                await sel.select_option(other)
                await expect(page.locator("#habits-form")).to_have_attribute("data-owner",other)
                await page.locator("#meal-details > summary").click()
                await expect(lead).not_to_have_value("24")
                await lead.fill("17")
                await sel.select_option(umo)
                await expect(page.locator("#habits-form")).to_have_attribute("data-owner",umo)
                await expect(lead).to_have_value("24")
                r.cfg["session_list"].remove(other)
                assert plugin.context.send_message.await_count == sends
                plugin.engine_cfg["enable_sleep_reminder"] = True
                clock.now = datetime(2026, 11, 2, 21, 59).timestamp()
                r.update_from_message(umo, "凌晨一点半催我睡觉")
                await page.reload()
                await page.locator('[data-tab="tasks"]').click()
                await expect(page.locator("#task-list")).to_contain_text("定点催睡")
                await expect(page.locator("#task-list")).to_contain_text("01:30")
                # Route writes to local doubles. Verify each save path and cancellation.
                calls=[]
                patches=[]
                async def save_double(route):
                    name=urlparse(route.request.url).path
                    calls.append(name)
                    if name.endswith("/save"):
                        patches.append(route.request.post_data_json["patch"])
                    data={"saved":True,"changed":["schedule_settings"],"need_reload":False} if name.endswith("/save") else {"next_in_seconds":90}
                    await route.fulfill(json={"status":"ok","data":data})
                for path in ("config/save","reschedule","reload"):
                    await page.route("**/api/"+path,save_double)
                await config.click()
                search=page.locator("#settings-search")
                await search.fill("频率")
                await expect(freq).to_be_visible()
                await expect(page.locator('[data-open="prompts"]')).to_have_count(0)
                await search.clear()
                await page.set_viewport_size({"width":375,"height":693})
                await page.locator(".main").evaluate("el=>el.scrollTop=el.scrollHeight")
                prompts=page.locator('[data-open="prompts"]')
                scroll=await page.locator(".main").evaluate("el=>el.scrollTop")
                await prompts.click()
                await page.locator("#ov-reminder").fill("draft42")
                await back.click()
                await expect(prompts).to_contain_text("未保存")
                assert scroll>0 and abs(await page.locator(".main").evaluate("el=>el.scrollTop")-scroll)<2
                await freq.click()
                old=await interval.input_value()
                new=str(int(old)+5)
                await interval.fill(new)
                await back.click()
                await expect(freq).to_contain_text("未保存")
                await page.locator('[data-open="appointments"]').click()
                toggle=page.locator('#appointments [data-path="enable_appointment"]')
                await toggle.evaluate("el=>el.click()")
                save=page.locator('[data-act="config-save"]')
                await save.click()
                await expect(save).to_be_hidden()
                assert list(patches[0])==["custom_engine"]
                assert calls==["/api/config/save"]
                await back.click()
                await freq.click()
                await expect(interval).to_have_value(new)
                assert int(old)==r.cfg["schedule_settings"]["min_interval_minutes"]
                async def fail(route):
                    await route.fulfill(status=500,json={"status":"error","message":"模拟失败"})
                await page.route("**/api/config/save",fail,times=1)
                await fab.click()
                await expect(page.locator(".toast",has_text="模拟失败")).to_be_visible()
                await expect(fab).to_be_enabled()
                await expect(interval).to_have_value(new)
                async with page.expect_response("**/api/reschedule"):
                    await fab.click()
                await expect(fab).to_be_hidden()
                assert patches[-1]=={"friend_settings":{"schedule_settings":{"min_interval_minutes":int(new)}}}
                await back.click()
                await page.locator('[data-open="appointments"]').click()
                await toggle.evaluate("el=>el.click()")
                more=page.locator("#save-more")
                menu=page.locator("#save-actions")
                await expect(menu).to_be_hidden()
                for width in (320,1440):
                    await page.set_viewport_size({"width":width,"height":810})
                    await more.focus()
                    await more.press("Enter")
                    await expect(menu).to_be_visible()
                    assert await menu.evaluate("""el=>{
                        const r=el.getBoundingClientRect()
                        return r.left>=0 && r.right<=innerWidth && r.top>0 && r.bottom<innerHeight &&
                         document.querySelector('.savebar').offsetWidth<180
                    }""")
                    if os.environ.get("MINI_SHOTS"):
                        await page.screenshot(path=os.environ["MINI_SHOTS"]+"/settings-"+str(width)+".png")
                    await page.keyboard.press("Escape")
                    await expect(menu).to_be_hidden()
                    await expect(more).to_be_focused()
                calls.clear()
                await more.click()
                page.once("dialog",lambda dialog:dialog.dismiss())
                await page.locator('[data-act="config-reload"]').click()
                await expect(menu).to_be_hidden()
                assert not calls
                await more.click()
                page.once("dialog",lambda dialog:dialog.accept())
                await page.locator('[data-act="config-reload"]').click()
                await expect(save).to_be_hidden()
                assert not calls
                await toggle.evaluate("el=>el.click()")
                await save.click()
                await expect(more).to_be_enabled()
                assert calls==["/api/config/save"]
                await toggle.evaluate("el=>el.click()")
                await more.click()
                await page.locator('[data-act="config-save-reload"]').click()
                await expect(more).to_be_enabled()
                assert calls[-2:]==["/api/config/save","/api/reload"]
                await back.click()
                await prompts.click()
                await expect(page.locator("#ov-reminder")).to_have_value("draft42")
                assert not await page.evaluate("JSON.stringify([localStorage,sessionStorage]).includes('draft42')")
                r.update_from_message(umo, "我在吃饭啦")
                await page.locator('[data-tab="overview"]').click()
                await page.locator('[data-act="refresh"]').click()
                await expect(page.locator("#today")).to_contain_text("你在吃饭")
                await expect(page.locator("#today")).not_to_contain_text("在在吃饭")
                assert not errors
                await page.screenshot(
                    path=str(plugin.data_dir / "minichat-task-page.png"), full_page=True
                )
            finally:
                await browser.close()
    finally:
        await plugin.panel_http.stop()
