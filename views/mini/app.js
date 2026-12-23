/* 面板主逻辑：一份界面，两种传输（AstrBot bridge / 直连 7627）。 */
(function () {
  const L = window.MiniLib;
  // AstrBot 把 bridge SDK 注入在 </body> 之前，晚于本脚本执行，
  // 所以这里不能在加载时取值，必须等真正要发请求时再探测。
  let BRIDGE = null;
  function bridge() {
    if (!BRIDGE) BRIDGE = window.AstrBotPluginView || window.AstrBotPluginPage || null;
    return BRIDGE;
  }
  async function waitBridge(ms) {
    const end = Date.now() + ms;
    while (!bridge() && Date.now() < end) {
      await new Promise((r) => setTimeout(r, 30));
    }
    return bridge();
  }
  const state = { status: null, tasks: null, config: null, prob: null, probPreview: null, tab: "overview", decisions: {}, logOpen: new Set() };
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  // ---------------------------------------------------------------- 传输
  function parseError(payload, status) {
    const msg = (payload && payload.message) || ("HTTP " + status);
    const m = /^([A-Z_]+):\s*([\s\S]*)$/.exec(msg);
    const err = new Error(m ? m[2] : msg);
    err.code = m ? m[1] : "E_INTERNAL";
    err.raw = msg;
    return err;
  }

  function unwrap(raw) {
    if (raw && typeof raw === "object" && raw.status === "error") throw parseError(raw, 0);
    if (raw && typeof raw === "object" && raw.status === "ok") return raw.data;
    return raw;
  }

  function normError(e) {
    if (e && e.code) return e;
    return parseError({ message: (e && e.message) || String(e) }, 0);
  }

  async function api(method, name, payload) {
    const B = bridge();
    if (B) {
      try {
        const raw = method === "GET"
          ? await B.apiGet("page/" + name, payload || undefined)
          : await B.apiPost("page/" + name, payload || {});
        return unwrap(raw);
      } catch (e) {
        throw normError(e);
      }
    }
    const qs = method === "GET" && payload ? "?" + new URLSearchParams(payload) : "";
    const res = await fetch("/api/" + name + qs, {
      method,
      credentials: "same-origin",
      headers: method === "GET" ? {} : { "Content-Type": "application/json" },
      body: method === "GET" ? undefined : JSON.stringify(payload || {}),
    });
    let body = null;
    try { body = await res.json(); } catch (_) { body = null; }
    if (!res.ok) throw parseError(body, res.status);
    return unwrap(body);
  }

  // ---------------------------------------------------------------- 提示
  function toast(msg, kind) {
    const box = $("#toasts");
    const el = document.createElement("div");
    el.className = "toast" + (kind ? " " + kind : "");
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => el.remove(), kind === "err" ? 8000 : 4000);
  }

  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function withBusy(btn, fn) {
    if (!btn) return fn();
    if (btn.dataset.busy === "1") return;
    btn.dataset.busy = "1";
    btn.disabled = true;
    btn.classList.add("loading");
    try { return await fn(); }
    finally {
      btn.dataset.busy = "";
      btn.disabled = false;
      btn.classList.remove("loading");
    }
  }
  const icons = {
    person:"M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21v-2c0-7 16-7 16 0v2",
    right:"m9 6 6 6-6 6",calendar:"M7 3v4m10-4v4M3 10h18M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2Z",
    bubble:"M21 11a9 8 0 0 1-9 8H9l-5 2 1-5A9 8 0 1 1 21 11Z",
    clock:"M12 3a9 9 0 1 1 0 18 9 9 0 1 1 0-18M12 7v5l3 2",pulse:"M3 10v4m4-7v10M12 3v18m5-14v10m4-7v4",
    moon:"M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11Z", split:"M4 12h5q3 0 3-3T15 6h5m-3-3 3 3-3 3M9 12q3 0 3 3t3 3h5m-3-3 3 3-3 3",
    list:"M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11",
    pen:"m4 15 12-12 5 5-12 12-6 1zM14 5l5 5",display:"M3 4h18v13H3zM8 21h8m-4-4v4",
    sliders:"M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0Zm6 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0Z",
    check:"M20 12a8 8 0 1 1-8-8m-4 7 4 4 9-11", layers:"m3 8 9-5 9 5-9 5zM3 13l9 5 9-5M3 18l9 4 9-4",
    leaf:"M4 17C1 4 15 7 20 3q1 18-14 15M3 21l11-11"
  };
  const symbol = k => `<svg class="glyph" viewBox="0 0 24 24" aria-hidden="true"><path d="${icons[k]}"/></svg>`;
  const groups = [
    ["聊天", [["basic","主动聊天","bubble"],["prob","聊天频率","pulse"],["sleep","睡眠与免打扰","moon"],["appointments","约定提醒","calendar"]]],
    ["互动", [["presence","在场与返回","person"],["event","事件感知","clock"],["rules","事件规则","list"],["judge","识别判定","check"]]],
    ["生成", [["context","对话上下文","layers"],["tokens","用量与上下文窗口","leaf"],["segments","分段发送","split"],["prompts","内置提示词","pen"]]],
    ["系统", [["panel","面板与访问","display"],["other","其他设置","sliders"]]]
  ];
  const titles = Object.fromEntries(groups.flatMap(([,rows])=>rows.map(([id,title])=>[id,title])));
  const pageBox = key => $("[data-page='"+key+"']");
  let currentPage = "", indexScroll = 0, saving = false;
  const drafts = new Map(), baseline = new Map();
  const mealKey = () => "meal:" + $("#habits-form").dataset.owner;
  const controls = box => $$("[data-path], [data-rule], textarea[id^=ov-], [data-meal] [name], #habits-style",box);
  const valueOf = el => el.type==="checkbox" ? el.checked : el.value;
  function values(box) {
    return controls(box).map(valueOf);
  }
  function restore(box, fields) {
    if (!fields) return;
    const list=controls(box);
    fields.forEach(([i,val])=>{
      const el=list[i];
      if(!el) return;
      if(el.type==="checkbox") el.checked=val;
      else el.value=val;
      if(el.id) {
        const range=$('[data-sync="'+el.id+'"]',box);
        if(range) range.value=val;
      }
      if(el.name==="mode") {
        const clock=el.closest("[data-meal]").querySelector("[data-meal-clock]");
        clock.classList.toggle("hidden",val!=="manual");
        $$("input",clock).forEach(input=>input.required=val==="manual");
      }
    });
  }
  function rememberBase(key,box) {
    const saved=values(box);
    baseline.set(key,saved);
    const draft=drafts.get(key);
    if(key==="rules" && draft) buildRuleRows(draft.length/7);
    restore(box,draft);
  }
  function buildRuleRows(count) {
    $("#rules-list").innerHTML=Array.from({length:count},(_,i)=>ruleRow({},i)).join("");
  }
  function changed(key,box=pageBox(key)) {
    const base=baseline.get(key);
    if(!base || !box) return;
    const fields=values(box);
    const diff=fields.map((v,i)=>[i,v]).filter(([i,v])=>v!==base[i]);
    if(fields.length!==base.length || diff.length) drafts.set(key,key==="rules"?fields.map((v,i)=>[i,v]):diff);
    else drafts.delete(key);
    updateButtons();
  }
  function track(ev) {
    const box=ev.target.closest("[data-page],#habits-form");
    if(!box) return;
    changed(box.dataset.page||mealKey(),box);
  }
  for(const event of ["input","change"]) document.addEventListener(event,track);
  window.addEventListener("beforeunload",ev=>{
    if(drafts.size){ev.preventDefault();ev.returnValue=true;}
  });
  function updateButtons(){
    const dirty=drafts.has(currentPage);
    const isProb=currentPage==="prob";
    const isPrompt=currentPage==="prompts";
    $(".savebar").hidden=!dirty||isProb||isPrompt;
    $("#discard").hidden=!dirty||(!isProb&&!isPrompt);
    $("#prob-fab").classList.toggle("hidden",!(dirty&&isProb&&state.tab==="config"));
    const promptSave=$('[data-act="overrides-save"]');
    if(promptSave) promptSave.hidden=!drafts.has("prompts");
    $("#habits-save").hidden=!drafts.has(mealKey());
    $("#meal-dirty").textContent=drafts.has(mealKey())?"未保存":"";
    $$("[data-open]").forEach(el=>{
      const dirty=drafts.has(el.dataset.open);
      $("small",el).textContent=dirty?"未保存":el.dataset.detail;
      el.classList.toggle("unsaved",dirty);
    });
  }
  function discardPage(){
    if(saving || !confirm("放弃本页未保存的修改？")) return;
    const box=pageBox(currentPage), base=baseline.get(currentPage);
    if(!base || box.inert) return;
    if(currentPage==="rules") buildRuleRows(base.length/7);
    restore(box,base.map((v,i)=>[i,v]));
    drafts.delete(currentPage);
    applyConditions();
    if(currentPage==="appointments") describeReminders();
    if(["prob","sleep"].includes(currentPage)) {
      clearTimeout(previewTimer); clearTimeout(sleepPreviewTimer);
      previewTimer=sleepPreviewTimer=null;
      ++previewSeq; state.probPreview=null; renderPresets();renderProbability();updatePreviewUI();
    }
    updateButtons();
  }
  function renderIndex() {
    const query=$("#settings-search").value.trim().toLowerCase();
    const engine=state.config?.custom_engine||{}, fs=state.config?.friend_settings||{};
    const interval=fs.schedule_settings;
    const hints={basic:fs.enable?"已开启":"已关闭", appointments:engine.enable_appointment?"已开启":"已关闭",
      prob:interval?interval.min_interval_minutes+"–"+interval.max_interval_minutes+" 分钟":"",
      sleep:engine.enable_sleep_reminder?"已开启":"已关闭"};
    $("#categories").innerHTML=groups.map(([group,rows])=>{
      const body=rows.map(([id,title,icon])=>{
        const box=pageBox(id);
        if(!box) return "";
        const words=$$("label,.hint,h3,.switch",box).map(n=>n.textContent).join(" ");
        if(query && !(group+title+words+(id==="tokens"?"token":"")).toLowerCase().includes(query))return "";
        return `<button class="entry" data-open="${id}" data-detail="${esc(hints[id]||"")}">${symbol(icon)}<span>${title}</span><small></small>${symbol("right")}</button>`;
      }).join("");
      return body?`<section><h3>${group}</h3><div class="sheet">${body}</div></section>`:"";
    }).join("")||'<p class="muted">没找到匹配的设置，换个关键词试试。</p>';
    updateButtons();
  }
  $("#settings-search").addEventListener("input",renderIndex);
  function showPage(key,move=true) {
    if(key && !pageBox(key)) return;
    const main=$(".main"), from=currentPage;
    if(!from && key) indexScroll=main.scrollTop;
    if(key!==from){
      ++previewSeq; ++probabilityRequest;
      clearTimeout(previewTimer);clearTimeout(sleepPreviewTimer);
      previewTimer=sleepPreviewTimer=null;
      state.probPreview=null;
      updatePreviewUI();
    }
    currentPage=key;
    $("#settings-index").hidden=!!key;
    $(".subhead").hidden=!key;
    $("#sub-title").textContent=titles[key]||"";
    $$("[data-page]").forEach(box=>box.hidden=box.dataset.page!==key);
    $("#config-root").hidden=!$("#config-root [data-page]:not([hidden])");
    updateButtons();
    showSaveOptions(false);
    if(!move) return;
    const target=key?pageBox(key):$("#settings-index");
    if(!matchMedia("(prefers-reduced-motion:reduce)").matches)
      target.animate([{opacity:.25,transform:`translateX(${key?18:-18}px)`},{opacity:1,transform:"none"}],{duration:220,easing:"ease-out"});
    main.scrollTop=key?0:indexScroll;
    if(key) $("#sub-title").focus({preventScroll:true});
    else $('[data-open="'+from+'"]')?.focus({preventScroll:true});
    if(key==="prob"||key==="sleep") loadProbability().catch(showErr);
    if(key==="rules"&&!state.rules) loadRules().catch(showErr);
    if(key==="prompts"&&!state.overrides) loadOverrides().catch(showErr);
  }
  function enterPage(key) {
    if(!pageBox(key)) return;
    try { history.pushState({...history.state,miniPage:key},""); } catch {}
    showPage(key);
  }
  window.addEventListener("popstate",ev=>{
    if(state.tab==="config") showPage(ev.state?.miniPage||"");
  });
  $("#discard").addEventListener("click",discardPage);

  // ---------------------------------------------------------------- 数据
  async function refreshAll() {
    const [status, tasks, config, schema] = await Promise.all([
      api("GET", "status"), api("GET", "tasks"), api("GET", "config"), api("GET", "schema"),
    ]);
    state.status = status; state.tasks = tasks; state.config = config; state.schema = schema;
    await Promise.all([loadDecisions(),loadReview().catch(()=>{})]);
    renderAll();
  }

  // 判定记录：按会话分组，只取最近 20 条（本地环形缓冲，不联网不花 token）
  async function loadDecisions() {
    try {
      const r = await api("GET", "decisions", { limit: 20 });
      const byUmo = {};
      (r.items || []).forEach((d) => {
        const k = d.umo || "";
        (byUmo[k] = byUmo[k] || []).push(d);
      });
      state.decisions = byUmo;
    } catch (_) { /* 旧版后端没有这个接口时静默跳过 */ }
  }

  async function refreshStatus() {
    try { state.status = await api("GET", "status"); renderHeader(); }
    catch (e) { if (e.code === "E_AUTH") showLogin(); }
  }

  let probabilityRequest=0;
  async function loadProbability() {
    const umo=probUmo(), seq=++probabilityRequest;
    ++previewSeq;
    const data=await api("GET","probability",umo?{umo}:{});
    if(seq!==probabilityRequest || umo!==probUmo()) return;
    state.prob=data;
    state.probPreview=null;
    renderProbability();
    updatePreviewUI();
    if(drafts.has(currentPage) && ["prob","sleep"].includes(currentPage)) schedulePreview();
  }

  // ---------------------------------------------------------------- 渲染：头部
  function renderHeader() {
    const s = state.status;
    const dot = $("#status-dot");
    const text = $("#status-text");
    if (!dot || !s) return;
    dot.className = "dot";
    if (!s.plugin.enable) { dot.classList.add("err"); text.textContent = "插件未启用"; }
    else if (!s.plugin.started) { dot.classList.add("warn"); text.textContent = "运行器未启动"; }
    else { dot.classList.add("ok"); text.textContent = "运行中 · " + s.plugin.version; }
    $("#panel-url").textContent = s.panel.running ? s.panel.url : (s.panel.error || "面板未启动");
  }

  function renderAll() {
    renderHeader();
    renderSessionSelects();
    renderOverview();
    renderTasks();
    renderConfig();
    if(state.tab==="config"&&["prob","sleep"].includes(currentPage)) loadProbability().catch(showErr);
    if(state.tab==="habits") loadHabits().catch(showErr);
    if(state.tab==="review") renderReviews();
  }

  function showErr(err) { toast(err.message || String(err), "err"); }

  // ---------------------------------------------------------------- 渲染：概览
  function sessionList() {
    return (state.tasks && state.tasks.sessions) || [];
  }

  // 多个会话时，概览/概率页都靠这个下拉框决定看哪一个，不再猜「第一个」
  function renderSessionSelects() {
    const list = sessionList();
    [$("#ov-umo"), $("#prob-umo"), $("#habits-umo"),$("#review-umo")].forEach((sel) => {
      if (!sel) return;
      const cur = sel.value;
      sel.innerHTML = list.length
        ? list.map((it) => {
          const ev = it.event ? ` · ${it.event.label}` : "";
          return `<option value="${esc(it.umo)}">${esc(L.shortUmo(it.umo))}${esc(ev)}</option>`;
        }).join("")
        : `<option value="">（还没有会话）</option>`;
      if (cur && list.some((it) => it.umo === cur)) sel.value = cur;
    });
    const n=list.length;
    $("#review-umo").hidden=n<2;
    $("#habits-umo").hidden=n===1;
    $("#prob-umo").hidden=n===1;
    if ($("#ov-count")) {
      $("#ov-count").textContent = n ? `${n} 个会话 · 下方显示所选对象` : "还没有会话";
    }
    $("#prob-hint").textContent=n?"预览按当前会话计算，频率设置对所有会话生效":"还没有会话";
  }

  const activityNames = {eating:"吃饭", cooking:"做饭", shower:"洗澡", working:"工作", study:"学习", gaming:"玩游戏", exercise:"运动", meeting:"开会", commute:"路上", movie:"看电影", nap:"午休", shopping:"购物", hosp:"就医", errand:"办事", date:"约会", drinking:"喝东西", other:"其他活动"};
  const preferenceNames = {kiss:"亲亲",hug:"拥抱或贴贴",pat:"摸头",like:"常提到的喜好",open:"常用开头"};
  const presenceNames = {together:"在一起",away:"在外面",unknown:"位置还不确定"};
  const whoNames = {self:"你",her:"对方",together:"你们一起"};
  function evidenceView(e) {
    if (!e) return '<p class="note">这次没有保存具体场景。</p>';
    const cues = [presenceNames[e.presence]];
    if (e.activity) cues.push((whoNames[e.subject] || "") + "在" + activityNames[e.activity] +
      (e.elapsed != null ? "，已经约" + e.elapsed + "分钟" : "") +
      (e.remaining != null ? "，预计还剩" + e.remaining + "分钟" : ""));
    if (e.activity) cues.push(e.declared ? "时长按你说过的习惯估算" : e.samples ? "时长参考了" + e.samples + "天记录" : "时长按当前设置估算");
    if (e.pace) cues.push(paces[e.pace]);
    if (e.tone) cues.push("临时状态 · "+tones[e.tone]);
    if (e.note) cues.push("有一件今天可轻聊的计划，未设提醒");
    if (e.arrived) cues.push("说过已到家");
    if (e.comfort) cues.push("刚聊到烦心事");
    if (e.turn_count) cues.push("近期有" + e.turn_count + "条用户消息");
    if (e.recalled) cues.push("可回顾" + e.recalled + "个旧话题");
    if (e.plans) cues.push("还有" + e.plans + "个约定");
    if (e.answered === true) cues.push("上次主动后你回过消息");
    if (e.answered === false) cues.push("暂未收到回复，不猜原因");
    if (e.habit_days != null) cues.push("参考了当前情境的偏好（"+e.habit_days+" 天有记录）");
    if (e.preference) cues.push("可参考" + preferenceNames[e.preference] + "（" + e.preference_days + "天有记录）");
    if (e.persona_loaded != null) cues.push(e.persona_loaded ? "已提供角色提示词" : "未读取到角色提示词");
    return '<ul class="cues">' + cues.filter(Boolean).map(x => '<li>'+esc(x)+'</li>').join("")+'</ul>';
  }
  function home(s) {
    const host = $("#today");
    $("#ov-umo").closest(".card").hidden = sessionList().length === 1;
    const t = sessionList().find(v => v.umo === $("#ov-umo").value);
    if (!t) {
      host.innerHTML = '<div class="card"><h2>先添加一个聊天对象</h2><p>到「聊天安排」添加会话，就能看到她什么时候会来找你。</p><button class="btn" data-go="tasks">去添加</button></div>';
      return;
    }
    const eng = state.config?.custom_engine || {};
    const here = t.away?.active ? "away" : t.together?.active ? "together" : "unknown";
    const ev = t.event && t.event.expires_at > s.now ? t.event : null;
    const muted = t.sleep?.state === "sleeping";
    const cap = t.unanswered_limit ?? state.config?.friend_settings?.schedule_settings?.max_unanswered_times;
    const off = !s.plugin.enable ? "主动聊天已关闭" : !s.plugin.started ? "尚未启动" :
      muted ? "休息中" : !t.scheduled || !t.next_at ? "暂未排程" : "";
    const time = off ? "" : hk(t.next_at);
    const date = time && time.slice(0,10) !== hk(s.now).slice(0,10) ? time.slice(5,10)+" · " : "";
    const why = muted ? "睡眠免打扰" : !s.plugin.enable ? "可在设置的「主动聊天」中开启" :
      off ? (cap && t.unanswered>=cap ? "已达到连续未回复上限" : "前往安排查看详情") :
      "香港时间 · 到时再决定是否开口";
    const label = ev ? String(ev.label || ev.name || "活动中") : "";
    const prefix = /^(?:正在|在|准备|去|已|刚|要|正|外出|出门|回家|离开)/.test(label) ? "" : "在";
    const activity = ev ? " · " + (ev.confirmed === false ? "待确认 " : (whoNames[ev.subject] || "")+prefix) + label : "";
    const reviews = (state.reviews || []).filter(v=>v.umo===t.umo);
    const last = reviews.find(v=>v.delivered_segments>0);
    const recentTime = at => hk(at).slice(hk(at).slice(0,10)===hk(s.now).slice(0,10)?11:5);
    const history = reviews.map(v=>({at:v.at, target:"review", text:v.delivered_segments ?
      "主动聊天 · "+v.delivered_segments+" 段已送达" : "未发送 · "+(reviewReasons[v.reason]||"本轮跳过")}));
    const kinds = {event:"活动",away:"外出",return:"返回",end:"结束",sleep:"睡眠",wait:"待睡",stop:"结束",appointment:"约定"};
    for(const d of state.decisions[t.umo]||[]) {
      if(!["applied","llm_yes"].includes(d.action)) continue;
      history.push({at:d.ts,target:"tasks",text:(kinds[d.kind]||"状态")+" · "+(d.undo_state==="undone"?"已撤销":d.kw||"已记录")});
    }
    const timeline = history.filter(v=>v.at).sort((a,b)=>b.at-a.at).slice(0,3);
    const line = (label,value,go,icon,extra="")=>`<button class="entry" data-go="${go}" ${extra}>${symbol(icon)}<span>${label}</span><strong>${esc(value)}</strong>${symbol("right")}</button>`;
    host.innerHTML = `<section class="welcome">
        <div><div class="eyebrow">${off?"当前安排":"下次判断"}</div>
        <h2 class="${off?"paused":""}">${esc(off||date+time.slice(11))}</h2>
        <div class="muted">${esc(why)}</div></div>
      <svg class="sleep-art" viewBox="0 0 320 174" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">
        <circle cx="173" cy="83" r="72" fill="currentColor" opacity=".055" stroke="none"/>
        <circle cx="173" cy="83" r="60" fill="currentColor" opacity=".085" stroke="none"/>
        <path opacity=".24" d="M38 136H272M70 145h124m14 0h32M20 106h49m205-10h22"/>
        <g fill="var(--sky-cat)" stroke-width="2.6">
          <path d="M77 129C39 132 31 78 54 81c15 2-11 31 29 29"/>
          <path d="M70 131q-12-20 7-37c14-16 52-28 88 2l32 37Z"/>
          <path d="M128 100q0-17 8-27l3-32q1-5 6-3l24 15q18-3 34 3l25-12q5-2 5 4l-1 32q12 23-1 38-9 13-47 12-54-1-56-30Z"/>
          <path d="M132 134q-6-14 10-16 16 0 16 16Zm72 0q1-16 16-15 13 1 11 15Z"/>
          <path d="M151 92q6 7 14 0m33 0q7 8 14 0m-39 11q4 6 9 0 5 6 9 0M139 99l-23-5m23 12-20 4m106-11 21-5m-19 12 20 4"/>
        </g>
        <g fill="currentColor" stroke="none"><path d="M55 35q3 14 13 14-11 2-13 14-2-12-13-14 11-1 13-14Zm207 12q2 9 10 10-8 2-10 10-2-8-10-10 8-1 10-10ZM100 57q1 7 7 8-6 1-7 8-1-7-7-8 6-1 7-8Z"/>
        <circle cx="86" cy="30" r="2.2"/><circle cx="245" cy="25" r="2"/><circle cx="271" cy="122" r="2"/></g>
        <path stroke-width="3" d="M177 34h9l-9 8h9m6-24h14l-14 13h14"/>
      </svg>
      </section>
      <div class="sheet">
        ${line("当前状态",presenceNames[here]+activity,"tasks","person")}
        ${line("最近约定",appointmentText(t,eng,s.now),"config","calendar",'data-focus="appointments"')}
        ${line("上次主动",last?recentTime(last.at)+" · 已发送 "+last.delivered_segments+" 段":"近期暂无发送记录","review","bubble")}
      </div>
      <div class="section-line"><h3>最近动态</h3><button class="text-link" data-go="review">查看自检 ›</button></div>
      <div class="sheet timeline">${timeline.map(v=>`<button class="entry" data-go="${v.target}" data-at="${Number(v.at)}"><time>${recentTime(v.at)}</time><span>${esc(v.text)}</span>${symbol("right")}</button>`).join("")||'<p class="muted">有新的主动消息或状态变化时，这里会显示最近三条。</p>'}</div>`;
  }

  function hk(ts) {
    const parts = new Intl.DateTimeFormat("en-GB", {
      timeZone:"Asia/Hong_Kong", year:"numeric", month:"2-digit", day:"2-digit",
      hour:"2-digit", minute:"2-digit", hourCycle:"h23"
    }).formatToParts(ts*1000);
    const p = Object.fromEntries(parts.map(part => [part.type,part.value]));
    return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`;
  }
  function appointmentText(task, engine, today) {
    if (engine.enable_appointment === false) return "约定提醒已关闭";
    const a = task?.appointment;
    if (!a?.at) return "暂时没有约定";
    const extra = a.lead_at > (a.observed_at || Date.now()/1000) && a.lead_at < a.at ? " · " + hk(a.lead_at) + " 提前提醒" : "";
    const more = extra + (a.pending > 1 ? " · 另有 " + (a.pending - 1) + " 条" : "");
    const follow = a.stage === "due" && a.follow_up_at && engine.appointment_followup_enabled !== false;
    if (today) {
      const when=hk(follow ? a.follow_up_at : a.at);
      const day=when.slice(0,10);
      const short=day===hk(today).slice(0,10)?"今天":day===hk(today+86400).slice(0,10)?"明天":day.slice(5);
      return short+" "+when.slice(11)+" · "+(a.label||"约定")+(follow?"（跟进）":"");
    }
    return hk(follow ? a.follow_up_at : a.at) + " · " + (a.label || "约定") + (follow ? "（未回复时跟进）" : "") + more;
  }

  function describeReminders() {
    const target = $("#reminder-example");
    if (!target) return;
    const field = name => $('#appointments [data-path="'+name+'"]');
    const minutes = name => Math.max(0, Number(field(name)?.value) || 0);
    const clock = n => String(Math.floor(n / 60) % 24).padStart(2,"0") + ":" + String(n % 60).padStart(2,"0");
    const before = minutes("appointment_lead_minutes");
    const after = minutes("appointment_followup_minutes");
    const lead = field("appointment_lead_enabled")?.checked && before > 0;
    const follow = field("appointment_followup_enabled")?.checked && minutes("appointment_max_followups") > 0;
    const example = [lead && clock(2160-before)+" 提前提醒", "12:00 到点提醒", follow && clock(720+after)+" 未回复时首次跟进"].filter(Boolean);
    target.textContent = !field("enable_appointment")?.checked ? "约定提醒已关闭。普通聊天和催睡仍按各自的设置运行。"
      : "例如你说“中午 12 点提醒我吃饭”，" + (!lead && !follow ? "只在 12:00 提醒一次。" : "预计安排为 " + example.join(" → ") + "。");
  }

  function updateUpcoming() {
    const target = $("#upcoming");
    if (!target) return;
    const lines = sessionList().filter(t=>t.appointment?.at).map(t =>
      (sessionList().length > 1 ? t.umo+" · " : "") + appointmentText(t,state.config?.custom_engine || {}));
    target.textContent = state.config?.custom_engine?.enable_appointment === false ? "当前已关闭约定提醒" :
      lines.length ? lines.join("\n") : "目前没有待提醒的约定";
  }

  function renderOverview() {
    const s = state.status;
    if (!s) return;
    // 版本号从接口读，发版时不用再改 HTML
    const build = $("#panel-build");
    if (build && s.plugin && s.plugin.version) {
      build.textContent = `${s.plugin.version} · 有问题请到 GitHub 提 Issue`;
    }
    // 不再放「在场」：那是每个会话各自的状态，多个会话时没法用一个值表达
    home(s);
    const cards = [
      ["会话", s.summary.sessions, "已配置监听"],
      ["已排程", s.summary.scheduled, "有倒计时的任务"],
      ["未回复", s.summary.unanswered, "累计未回复条数"],
      ["生效事件", s.summary.events, "识别到的活动数"],
      ["规则", s.plugin.rules, "事件规则条数"],
    ];
    $("#ov-cards").innerHTML = cards.map(([k, v, sub]) => `
      <div class="stat"><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div><div class="s">${esc(sub)}</div></div>
    `).join("");
  }

  // ---------------------------------------------------------------- 渲染：任务
  const reviewModel = {
    model_follow_up: "有自然的新话可接", model_confirmed_topic: "有已确认的话题",
    model_greeting: "按角色口吻问候",
    model_answered: "上一句已经接过", model_no_context: "没有可靠的话题",
    model_no_natural_line: "没有自然的新话", model_self_skip: "选择不发",
    model_bad_label: "自检标签无法读取", model_unreported: "未返回自检标签，按程序规则核对", not_needed: "未调用模型",
  };
  const reviewReasons = {
    quiet_request:"按你说的先不打扰", delivery: "完成发送检查", proactive_self_skip: "模型选择跳过", proactive_filtered: "核对后没有可发送内容",
    review_metadata_blocked: "自检标签异常，程序拦截", event_followup_wait: "本次活动已跟进，等待新的进展",
    clock_conflict: "与当前时间不符", same_text: "与近期消息重复", similar_text: "与近期消息相似", same_topic: "重复近期话题",
    outreach_waiting_for_reply: "已有主动消息，等对方回复", social_answered: "打趣已接过，没有新话题",
    stale_generation: "生成期间对话状态变了", empty_generation: "没有可发送的正文",
    sleeping: "进入睡眠免打扰", cancelled: "本轮已取消", error: "处理异常",
    meal_window_changed: "饭点时段已变或错过，结束本次检查",
    habit_not_grounded: "生成内容与本餐或已确认的情况不符",
    short_rest: "你说想再睡一会，普通主动消息暂缓",
  };
  const reviewChecks = {
    blocked_unknown_label:"模型使用了不认识的发送标签",
    blocked_body_boundary:"无法安全分开自检说明和聊天正文",
    blocked_joined_header:"发送标签和正文写在了同一行",
    blocked_header_missing:"找不到完整的开头标签",
    quiet_request:"你说想静静，先不打扰", recent_intent:"上一条已经问过在做什么，避免换词再问",
    recent_line: "近一周发过相同的句子，这次不重复发", disliked_gesture: "避开明确说过不喜欢的互动",
    unconfirmed_proposal: "未确认的提议，不追问结论",
    comfort_mismatch: "倾诉后移除索取安慰或承诺的内容", unsupported_promise: "共同约定缺少依据",
    closed_dessert: "甜点已结束或没有待补依据", orphan_followup: "前文已移除，后句指代不明",
    draft_removed: "已去掉草稿", draft_blocked: "整条草稿已拦截", answered_echo: "已去掉重复的接话",
    review_metadata_removed: "自检说明已与发送正文分开", review_metadata_blocked: "自检格式有误，已拦截",
    reply_received: "你已经回过，去掉「没理我」", no_reply_unverified: "没有记录能证明未回复",
    command_tail: "去掉多余的命令式收尾",
    interaction_commentary: "去掉对上一轮用意或效果的评述",
    unconfirmed_hair: "近期没有头发仍湿的依据",
    reply_pressure: "去掉对未回复的催促", unconfirmed_idle_guess: "去掉没有依据的天气或未回复原因",
    unconfirmed_meal_pressure: "没有确认一起吃饭，去掉催促", unconfirmed_schedule: "没有确认时间或同意，去掉倒计时或承诺",
    same_reply: "已去掉同一条里的重复句", unconfirmed_presence: "所在位置未确认", unconfirmed_bath: "洗澡状态未确认",
    unconfirmed_wash_progress: "没确认开始洗漱，去掉进度追问",
    unconfirmed_scene_detail: "未确认食物状态或准备进度",
    repeated_status_opening: "近期问过在忙什么，去掉重复问候",
    closed_meal_followup: "你已说这顿吃完，去掉重复追问",
    meal_already_assigned: "本餐已有分工，去掉重复追问",
    timed_sleep_pending: "还没到约好的催睡时间",
    unconfirmed_sleep_duration: "睡眠时长未确认", unsolicited_sleep_nudge: "没有当前睡眠话题，去掉催睡",
    unconfirmed_dessert: "甜点状态未确认", unconfirmed_inventory: "物品状态未确认", unconfirmed_experience: "经历未确认",
    unsupported_followup: "后一句依赖已删掉的前提", unsupported_plan: "安排未确认",
    unconfirmed_catch_up: "较早的对话不能确认当前场景",
    meal_topic_paused: "对方想先放下这顿饭，已去掉相关追问",
    topic_deferred: "对方想晚些再聊，已去掉相关追问",
    unconfirmed_interaction: "去掉未确认的接触或替对方写的反应",
    closed_wash_followup: "你已经说洗完了，已去掉洗澡进度追问",
    repeated_wake_opening: "已道过早安或问过是否醒着，已去掉同类开场",
  };
  const reviewBasis = {
    RECENT: "最近的对话可以接着聊", RECALL: "想起之前聊过的事", APPOINTMENT: "有已确认的约定可接",
    NO_TOPIC: "没有具体话题", ANSWERED: "刚才的话已经接过", TOGETHER: "确实在一起", MEAL: "到了习惯饭点",
  };
  const reviewIntent = {
    QUESTION: "想问一句新的", CONTINUE: "想顺着聊一句", GREET: "想按自己的口吻打个招呼", WAIT: "想先等一等",
    GESTURE: "想做个文字里的小动作", TEASE: "想打趣一句", SUGGEST: "想提个小主意", NUDGE: "想轻轻提醒一句",
    REMARK: "想随口说一句",
  };
  const reviewPersona = { loaded: "人格已加载", disabled: "本会话关闭了人格", unavailable: "本轮未读取到人格" };
  const reviewVoice = { recent_voice: "参考近期口吻", persona_cadence: "参考人格的语气词频率", recent_opening: "参考上一轮开场" };
  reviewVoice.preferred_address = "沿用你明确选的称呼";

  let reviewRequest=0;
  async function loadReview() {
    const seq=++reviewRequest;
    const data=await api("GET","proactive-review");
    if(seq!==reviewRequest) return;
    state.reviews=data.items||[];
    if(state.tab==="review") renderReviews();
  }
  $("#review-umo").addEventListener("change",renderReviews);
  function openReview(at) {
    const row=$$("#review-list details").find(v=>v.dataset.time===at);
    if(row){row.open=true;row.scrollIntoView({block:"start"});}
  }
  function renderReviews(){
    const umo=$("#review-umo").value;
    const items=(state.reviews||[]).filter(i=>i.umo===umo);
    const expanded=new Set($$("#review-list details[open]").filter(n=>n.dataset.owner===umo).map(n=>n.dataset.time));
    $("#review-list").innerHTML = items.length ? items.map((item) => {
      const time = new Date(item.at * 1000).toLocaleString("zh-CN", { hour12: false, timeZone:"Asia/Hong_Kong" });
      const sent = item.delivered_segments, planned = item.planned_segments;
      const segmentSteps = [
        ["生成", item.generated_segments], ["核对后", item.filtered_segments], ["分段后", item.split_segments],
      ].filter(([, count]) => Number.isInteger(count)).map(([label, count]) => `${label} ${count} 段`);
      const status = sent ? (sent === planned ? "已发送" : "部分发送") : (planned ? "未送达" : "未发送");
      const route = ({
        greeting: "旧版本地问候", topic: "接近期话题", catch_up: "接之前聊过的事", persona_greeting: "角色问候",
        together: "相处中想来互动", meal_habit: "习惯饭点", short_rest: "短暂休息",
      })[item.route] || "本地判断";
      const checks = item.checks || [];
      const reason = item.reason === "proactive_self_skip" && checks.includes("review_metadata_blocked")
        ? "review_metadata_blocked" : item.reason;
      const details = checks.map((key) => reviewChecks[key]).filter(Boolean);
      const [basis, intent] = (item.outline || "").split("/");
      const rationale = item.summary || (reviewBasis[basis] && reviewIntent[intent] ? reviewBasis[basis] + "，" + reviewIntent[intent] + "。" : "");
      const voice = [item.persona || reviewPersona[item.persona_state], reviewIntent[intent],
        ...(item.voice_sources || []).map((key) => reviewVoice[key])].filter(Boolean);
      return `<details class="card review-row" data-owner="${esc(umo)}" data-time="${Number(item.at)}" ${expanded.has(String(item.at))?"open":""}>
        <summary><time title="${esc(time)}">${hk(item.at).slice(5)}</time><span>${esc(reviewReasons[reason]||route)}</span>
        <span class="badge ${sent?"ok":"warn"}">${status}${sent||planned?" · "+sent+"/"+planned:""}</span></summary>
        <div class="step">1 · 当时知道什么</div>
        ${evidenceView(item.evidence)}
        <div class="step">2 · 打算怎么聊</div>
        <div class="note">${esc(route)} · ${esc(reviewModel[item.model] || "未分类")}</div>
        ${voice.length ? `<div class="note">${esc(voice.join(" · "))}</div>` : ""}
        ${rationale ? `<p class="review-summary"><strong>生成时的简述：</strong>${esc(rationale)}</p>` : ""}
        <div class="step">3 · 最后怎么处理</div>
        <div class="note">程序核对：${esc(reviewReasons[reason] || "已结束")}</div>
        ${segmentSteps.length ? `<div class="note">${esc(segmentSteps.join(" → "))}</div>` : ""}
        ${details.length ? `<ul>${details.map((detail) => `<li>${esc(detail)}</li>`).join("")}</ul>` : ""}
      </details>`;
    }).join("") : '<div class="card note">还没有自检记录。下一次普通主动尝试后会在这里显示。</div>';
  }

  let habitsRequest = 0;
  const tones = {quiet:"想静静",rest:"有些累",comfort:"想被安慰",play:"想玩闹"};
  const paces = {often:"这个时间常聊天",rare:"这个时间较少聊天",quiet:"暂时不打扰"};
  const profileButton = (action,key,title,active=false) =>
    `<button type="button" class="btn sm ghost" data-profile="${action}" data-key="${esc(key)}"${active?' aria-pressed="true"':""}>${esc(title)}</button>`;
  function renderProfile(data) {
    const host = $("#profile");
    const p = data.profile;
    host.classList.toggle("hidden", !p);
    if (!p) return;
    const u = p.usage;
    const token = u.usage_reported ? ((u.input_cached||0)+(u.input_other||0)+(u.output||0)).toLocaleString() + " token（" +u.usage_reported+" 次有用量）" : "暂无用量回报";
    const b = profileButton;
    const modes = [["basic","本地"],["smart","智能"],["deep","深入"]];
    const entries = p.items.map(i => {
      const status = i.vote==="avoid"?"避开":i.vote==="like"?"喜欢":i.pinned?"已固定":i.days>=3 && i.month?"可参考":"学习中";
      return `<details class="trait"><summary>${esc(i.name)}<small>${status} · ${i.days} 天</small></summary>
        <p class="note">近一周 ${i.week} 天 · 近 30 天 ${i.month} 天 · 近 90 天 ${i.days} 天${i.last ? " · 最近 " + esc(i.last) : ""}</p>
        <div class="row wrap gap8">${b("like",i.key,"喜欢",i.vote==="like")}${b("avoid",i.key,"避开",i.vote==="avoid")}${b("auto",i.key,"自动",!i.vote)}${b(i.pinned?"unpin":"pin",i.key,i.pinned?"取消固定":"固定",i.pinned)}${b("forget",i.key,"忘记")}</div>
      </details>`;
    }).join("");
    const clocks = p.clocks.map(i => {
      const d=p.durations.find(v=>v.name===i.name);
      return `<div class="routine"><div><b>${esc(i.name)} · ${esc(i.time||"还在学习")}</b>
        <div class="note">${i.days} 天记录 · 最近 ${esc(i.last)}${d?.minutes?" · 约 "+d.minutes+" 分钟":""}</div></div>${b("forget_clock",i.key,"忘记")}</div>`;
    }).join("");
    const durations=p.durations.filter(d=>!p.clocks.some(c=>c.name===d.name));
    const more=durations.map(d=>`<div class="routine"><div><b>${esc(d.name)} · ${d.minutes?"约 "+d.minutes+" 分钟":"还在学习"}</b>
      <div class="note">${d.declared?"你说过的时长":d.days+" 天记录"}</div></div></div>`).join("");
    const opened=new Set($$("#profile > details[open]").map(n=>n.id));
    host.innerHTML = `<details id="learn-options" class="card fold learning">
      <summary>学习方式 <small>${p.enabled?({basic:"本地",smart:"智能",deep:"深入"}[p.mode]):"已暂停"}</small></summary>
      <div class="row wrap gap8">${modes.map(([k,name])=>b("mode",k,name,k===p.mode)).join("")}</div>
      <p class="note">${{basic:"只在本地统计，不额外请求模型。",smart:"每天最多复核一次。",deep:"每天最多复核三次，两次至少间隔 4 小时。"}[p.mode]}${p.mode!=="basic"?"首次最多回看近 14 天的 3000 条记录，之后只学新消息。证据有变化时，可将筛选过的脱敏短片段和天数交给模型复核，仍可能包含生活细节。":""}</p>
      <details><summary>今天已复核 ${p.used} 次</summary><p class="note">所有会话的习惯复核累计 ${u.requests||0} 次 · ${token}</p></details>
      <div class="routine"><div><b>${esc(paces[p.pace]||"还在了解作息")}</b><p class="note">近 30 天有 ${p.samples} 天聊过。默认只观察，可允许普通聊天在频率范围内稍早或稍晚。</p></div>${b("adapt",p.adapt?"off":"on",p.adapt?"已启用微调":"允许微调",p.adapt)}</div>
      ${p.tone?`<div class="routine">暂时 · ${esc(tones[p.tone])}${b("tone","clear","清除")}</div>`:""}
      </details>
      <details id="preferences" class="card fold"><summary>相处习惯 <small>${p.items.length} 项</small></summary><p class="note">点开看依据。喜欢、避开和忘记会立即生效。</p>${entries||"<p>还在了解你，正常聊天就好。</p>"}</details>
      <details id="daily" class="card fold"><summary>日常节奏 <small>${p.clocks.length+durations.length} 项</small></summary><p class="note">按香港时间估计，活动时长参考近 45 天。习惯不会改变当前状态。</p>${clocks+more||"<p>等你明确说过开始时间再记录。</p>"}</details>
      <details class="card fold" id="discoveries"><summary>自主发现 <small>${(p.discoveries||[]).length} 项</small></summary>
      <p class="note">近 45 天至少 3 天、明确反馈中至少六成支持，且比其他时候更常见，复核后才会自动参考。只在当前情境吻合时使用。</p>
      ${(p.discoveries||[]).map(i=>`<details class="trait"><summary>${esc(i.scene)} · ${esc(i.name)}<small>${esc(p.enabled?i.state:"已暂停")}</small></summary>
        <p class="note">有明确反馈的 ${i.total} 天中，${i.days} 天喜欢。其他情境出现 ${i.outside} 天。${i.last?"最近反馈 "+esc(i.last):""}</p>
        <div class="row wrap gap8">${i.key.startsWith("·")?"":b("scene_like",i.key,"喜欢",i.state==="已确认")+b("scene_avoid",i.key,"避开",i.state==="已避开")}${b("scene_auto",i.key,"恢复自动")}${b("forget_scene",i.key,"忘记")}</div>
      </details>`).join("")||'<p class="muted">还没有找到明确的情境偏好。</p>'}</details>
      <details id="notes" class="card fold"><summary>顺便记下的事 <small>${p.notes.length} 项</small></summary><p class="note">只在当天自然聊到一次。需要准时提醒时，选好时间再点「设为约定」。</p>
      ${p.notes.map(i=>`<div class="routine"><b>${esc(i.day)} · ${esc(i.key)}${i.mentioned?" · 已提过":""}</b><div class="row wrap gap8"><input class="input" type="time" aria-label="提醒时间">${b("remind",i.key,"设为约定")}${b("forget_note",i.key,"忘记")}</div></div>`).join("")}</details>
      <details id="manage-learning" class="card fold"><summary>管理学习记录</summary><p class="note">清除本会话相处偏好、作息统计和临时事项。三餐设置、正式约定、发送去重及用量保留。</p>${b("clear","all","清除学习记录")}</details>`;
    $$("#profile > details").forEach(n=>n.open=opened.has(n.id));
  }
  $("#profile").addEventListener("click",ev=>{
    const el=ev.target.closest("[data-profile]");
    if (!el) return;
    const action=el.dataset.profile;
    const profile={action,key:el.dataset.key};
    if ((action.startsWith("forget")||action==="clear")&&!confirm("确定删除这些学习记录吗？")) return;
    if (action==="remind") {
      profile.time=el.closest(".routine").querySelector("input").value;
      if (!profile.time) return toast("请先选择提醒时间","err");
      if (!confirm("按香港时间 "+profile.time+" 提醒「"+profile.key+"」？")) return;
    }
    const umo=$("#habits-umo").value, seq=++habitsRequest;
    withBusy(el,async()=>{
      const data=await api("POST","habits/save",{umo,patch:{profile}});
      if (seq!==habitsRequest || umo!==$("#habits-umo").value) return;
      const open=Array.from($("#profile").querySelectorAll("details[open]")).map(d=>d.querySelector("[data-key]")?.dataset.key);
      renderProfile(data);
      $("#profile").querySelectorAll(".trait").forEach(d=>{d.open=open.includes(d.querySelector("[data-key]").dataset.key);});
      toast(action==="remind"?"约定已登记":"习惯已更新","ok");
      if (action==="remind") await refreshAll();
    }).catch(showErr);
  });

  function renderHabits(data) {
    const form=$("#habits-form");
    if(form.dataset.owner!==$("#habits-umo").value) {
      $("#profile").replaceChildren();
      $("#meal-details").open=false;
    }
    form.dataset.owner=$("#habits-umo").value;
    renderProfile(data);
    const labels = { gesture: "亲昵小动作", tease: "打趣", smalltalk: "随口搭话" };
    $("#habits-style").checked = data.style_enabled;
    $("#habits-style-info").textContent = Object.keys(labels).map((key) => {
      const vote = data.style_feedback[key];
      return `${labels[key]} · ${vote === undefined ? `${data.style_days[key] || 0} 天有记录` : vote ? "明确喜欢" : "明确不喜欢"}`;
    }).join("　");
    $("#habits-meals").innerHTML = data.meals.map((meal) => {
      const suggested = meal.suggestion.length
        ? meal.suggestion.join("–") + (meal.suggestion_source === "declared" ? "（你说过的习惯）" : "")
        : "还在学习";
      const today = meal.pause_today || meal.today_state === "pause" ? "暂停" :
        ["start", "done"].includes(meal.today_state) ? "已开吃或吃过" :
        meal.today_appointment ? "已有约定" :
        meal.today_attempt === "sent" ? "已提醒" :
        meal.today_attempt ? "已检查本餐" : meal.today_window.length ? meal.today_window.join("–") + " · 本次不提前" : "按常规";
      const next = meal.next_at ? new Date(meal.next_at).toLocaleString("zh-CN", {
        timeZone: "Asia/Hong_Kong", hour12: false, month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
      }) : "暂无";
      const manual = meal.mode === "manual";
      return `<article class="card" data-meal="${esc(meal.key)}">
        <div class="card-head"><h3>${esc(meal.name)}</h3><span class="muted">${esc(meal.sample_days)} 个样本日</span></div>
        <p class="note">建议 ${esc(suggested)}<br>今天 ${esc(today)}<br>下一次预计 ${esc(next)}</p>
        <label class="row gap8"><input type="checkbox" name="enabled" ${meal.enabled ? "checked" : ""}>开启本餐提醒</label>
        <label class="row wrap gap8">时段 <select class="input grow" name="mode">
          <option value="learned" ${manual ? "" : "selected"}>跟随建议</option>
          <option value="manual" ${manual ? "selected" : ""}>手动</option>
        </select></label>
        <div class="row wrap gap8 ${manual ? "" : "hidden"}" data-meal-clock>
          <label>从 <input class="input" type="time" name="start" value="${esc(meal.start)}" ${manual ? "required" : ""}></label>
          <label>到 <input class="input" type="time" name="end" value="${esc(meal.end)}" ${manual ? "required" : ""}></label>
        </div>
        <label class="row wrap gap8">提前 <input class="input" type="number" name="lead_minutes" min="0" max="30"
                 value="${esc(meal.lead_minutes)}" required> 分钟</label>
        <label class="row gap8"><input type="checkbox" name="pause_today" ${meal.pause_today ? "checked" : ""}>暂停今天</label>
      </article>`;
    }).join("");
    rememberBase(mealKey(),form);
    updateButtons();
    form.classList.remove("hidden");
  }

  async function loadHabits() {
    const seq = ++habitsRequest;
    const umo = $("#habits-umo").value;
    $("#profile").classList.add("hidden");
    $("#habits-form").classList.add("hidden");
    if (!umo) return;
    const data = await api("GET", "habits", { umo });
    if (seq === habitsRequest && umo===$("#habits-umo").value) renderHabits(data);
  }

  $("#habits-umo").addEventListener("change", () => loadHabits().catch(showErr));
  $("#habits-meals").addEventListener("change", (ev) => {
    if (ev.target.name !== "mode") return;
    const visible = ev.target.value === "manual";
    const clock = ev.target.closest("[data-meal]").querySelector("[data-meal-clock]");
    clock.classList.toggle("hidden", !visible);
    clock.querySelectorAll("input").forEach((input) => { input.required = visible; });
  });
  $("#habits-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const umo = $("#habits-umo").value;
    if(!umo || ev.target.dataset.owner!==umo || !drafts.has(mealKey())) return;
    const meals = Object.fromEntries($$("#habits-meals [data-meal]").map((row) => {
      const field = (name) => row.querySelector(`[name="${name}"]`);
      const mode = field("mode").value;
      return [row.dataset.meal, { enabled: field("enabled").checked, mode,
        start: mode === "manual" ? field("start").value : "",
        end: mode === "manual" ? field("end").value : "",
        lead_minutes: Number(field("lead_minutes").value), pause_today: field("pause_today").checked }];
    }));
    const seq = ++habitsRequest;
    const sentDraft=drafts.get(mealKey());
    withBusy($("#habits-save"), async () => {
      const patch = { meals, style_enabled: $("#habits-style").checked };
      const data = await api("POST", "habits/save", { umo, patch });
      if(sentDraft===drafts.get("meal:"+umo)) drafts.delete("meal:"+umo);
      if(seq===habitsRequest) renderHabits(data);
      toast("相处与饭点已保存", "ok");
    }).catch(showErr);
  });

  function renderTasks() {
    const t = state.tasks;
    if (!t) return;
    const expanded=new Map($$("#task-list .task").map(box=>[box.dataset.owner,
      [box.open,...$$("details",box).map(el=>el.open)]]));
    $$("#task-list details[data-log-umo]").forEach((el) => {
      if (el.open) state.logOpen.add(el.dataset.logUmo);
      else state.logOpen.delete(el.dataset.logUmo);
    });
    $("#task-count").textContent = `${t.counts.total} 个会话 · ${t.counts.scheduled} 个在排程`;
    if (!t.sessions.length) {
      $("#task-list").innerHTML = `<div class="card muted">还没有配置会话。上面输入完整的会话标识后点「添加」。</div>`;
      return;
    }
    $("#task-list").innerHTML = t.sessions.map((it) => {
      const phase = { scheduled: ["已排程", "ok"], paused: ["已暂停", "warn"], due: ["到期", "warn"], unscheduled: ["未排程", ""] }[it.phase] || ["未知", ""];
      const nextClock = it.next_at ? L.fmtClock(it.next_at) : "";
      // 事件还没结束、而排程点落在事件结束之后 → 这段空档显示「等待事件结束」
      const evExpMs = it.event ? Number(it.event.expires_at || 0) * 1000 : 0;
      const evActive = evExpMs > Date.now();
      const waitingEvent = evActive && it.next_at && it.next_at * 1000 > evExpMs;
      const next = waitingEvent
        ? "等待事件结束"
        : (it.next_in_seconds !== null && it.next_in_seconds !== undefined)
          ? `${L.fmtDuration(it.next_in_seconds)}后`
          : (nextClock || "未排程");
      // 未回复显示成「已连续未回复 / 设定上限」，上限取排程里那个「最大未回复次数」
      const cfgFs = (state.config && state.config.friend_settings) || {};
      const cfgMax = (cfgFs.schedule_settings || {}).max_unanswered_times;
      const limit = (it.unanswered_limit !== undefined && it.unanswered_limit !== null)
        ? it.unanswered_limit
        : (cfgMax === undefined || cfgMax === null ? 3 : cfgMax);
      // 当前事件：还没结束就显示剩余分钟，已经过期就当作没有（后端要等下条消息才清）
      let event = "无";
      let eventTitle = "现在没有生效的事件";
      if (evActive) {
        const leftMin = Math.max(0, Math.round((evExpMs - Date.now()) / 60000));
        event = `${it.event.label} · 剩 ${leftMin} 分`;
        eventTitle = `加成 ${it.event.boost ?? "-"}×，已用 ${it.event.boost_used}/${it.event.boost_budget}；到点后失效`;
      } else if (it.event) {
        event = `无（${it.event.label} 已结束）`;
        eventTitle = "事件已过期，还没被清理；下一条消息进来会清掉";
      }
      // 没有及时有效的证据时保持未知。
      const togetherOn = !!(it.together && it.together.active);
      const awayOn = !!(it.away && it.away.active);
      const sleep = (() => {
        const s = it.sleep;
        if (!s || !s.state) return "—";
        if (s.state === "sleeping") return `睡眠免打扰 · 到 ${L.fmtClock(s.wake_at)}`;
        if (s.state === "waiting") {
          if (s.explicit_clock && s.remind_at) {
            const at = new Date(s.remind_at * 1000).toLocaleString("zh-CN", {
              timeZone: "Asia/Hong_Kong", month: "2-digit", day: "2-digit",
              hour: "2-digit", minute: "2-digit", hourCycle: "h23",
            });
            return `定点催睡 · ${at}`;
          }
          return s.remind_at ? `待睡 · ${L.fmtClock(s.remind_at)} 提醒` : "待睡等待";
        }
        if (s.state === "reminded") {
          const label = s.last_reminded_window === "nap" ? "午睡已提醒"
            : s.last_reminded_window === "custom" ? "等会再睡 · 已提醒"
              : "今晚已提醒";
          return `${label} · ${L.fmtClock(s.last_reminded_at)}`;
        }
        return "—";
      })();
      const appointment = (() => {
        const a = it.appointment;
        if (!a || !a.at) return "暂无约定";
        const time = hk(a.at);
        const now = a.observed_at || Date.now()/1000;
        const name = a.label || "";
        const more = a.pending > 1 ? ` · 另有 ${a.pending - 1} 个` : "";
        if (a.stage === "due" && a.follow_up_at) {
          return `${time} ${name} · 到点了，${hk(a.follow_up_at)} 没回就补一句${more}`;
        }
        if (a.lead_at && a.lead_at > now && a.lead_at < a.at) return `${time} ${name} · ${hk(a.lead_at)} 提前提醒${more}`;
        if (a.stage === "lead") return `${time} ${name} · 已提前说过${more}`;
        if (a.stage === "due") return `${time} ${name} · 已到点${more}`;
        return `${time} ${name} · ${a.at > now ? "还有 " + L.fmtDuration(a.at - now) : "已到提醒时间"}${more}`;
      })();
      const appointmentTitle = it.appointment && it.appointment.raw
        ? `从「${it.appointment.raw}」认出来的；点下面的「清除约定」可以删掉`
        : "他说了「我上到十二点」这类话才会出现";
      // 最近判定：判错了能看见原因，也能一键撤回来
      const logs = (state.decisions || {})[it.umo] || [];
      const kindName = { event: "事件", away: "离开", return: "回来", end: "解除", sleep: "睡觉", wait: "待睡", stop: "结束", appointment: "约定" };
      const logRows = logs.length
        ? logs.map((d) => {
            const badge = d.action === "llm_yes" ? ["模型确认", "ok"]
              : d.action === "applied" ? ["已记录", "ok"]
                : d.verdict === "reject" ? ["否决", "err"]
                  : ["拿不准", "warn"];
            const tail = d.undo_state === "available"
              ? `<button class="btn sm ghost" data-act="task" data-op="undo" data-id="${d.id}">撤销</button>`
              : `<span class="muted">${d.undo_state === "undone" ? "已撤销" : (d.undo_state === "stale" ? "状态已变" : "")}</span>`;
            return `<div class="log-row">
              <span class="muted">${L.fmtClock(d.ts)}</span>
              <span class="badge ${badge[1]}">${badge[0]}</span>
              <span class="log-kw">${esc(kindName[d.kind] || d.kind)}·${esc(d.kw)}</span>
              <span class="muted log-why" title="${esc(d.text || "")}">${esc(d.reason || "")}</span>
              ${tail}
            </div>`;
          }).join("")
        : `<div class="muted" style="font-size:12px">还没有判定记录</div>`;
      const reasonNames = {
        explicit_delay: "指定等待时间", restored_schedule: "恢复原排程",
        event_window: "压入事件剩余时间", event_sample: "事件窗口内采样",
        habit_pace: "按近期聊天时段微调", sample: "按频率采样", sleep_alignment: "对齐睡眠提醒", timed_sleep: "对齐定点催睡",
        appointment: "约定优先调整", minimum_delay: "最短等待一分钟",
        stopped: "运行器已停止", sleeping: "睡眠免打扰",
        bot_reply_gap: "正常回复后推迟主动消息", event_restore: "事件插队后恢复原排程",
        habit_meal: "已启用的习惯饭点", short_rest: "用户说想再睡一会",
        event_resample: "事件结束后按上限重抽", event_followup_wait: "本次活动已跟进，等待新的进展",
        unanswered_limit: "未回复达到上限", promise_wakeup: "暂停闲聊，等待约定或催睡",
        appointment_deferred: "约定顺延至起床后"
      };
      const scheduleRows = (it.schedule_diagnostics || []).slice().reverse();
      const scheduleBlock = `<details class="task-log"><summary>排程原因（最近 ${scheduleRows.length} 次）</summary>
        <div class="stack gap8">${scheduleRows.map((d) => `<div class="muted">
          ${esc(L.fmtClock(d.at))} · ${esc(reasonNames[d.reason] || d.reason)}
          ${d.next_at ? ` → ${esc(L.fmtClock(d.next_at))}` : ""}
          ${(d.steps || []).map((step) => `<div>${esc(reasonNames[step.reason] || step.reason)}：${esc(Number(step.minutes).toFixed(1))} 分钟</div>`).join("")}
        </div>`).join("") || "尚无记录；排程记录保留在本次运行内"}</div></details>`;
      const logBlock = `
        <details class="task-log" data-log-umo="${esc(it.umo)}"${state.logOpen.has(it.umo) ? " open" : ""}>
          <summary>最近判定 ${logs.length ? `<span class="badge warn">${logs.length}</span>` : ""}</summary>
          <div class="stack gap8">${logRows}</div>
        </details>`;
      return `
      <details class="task" data-owner="${esc(it.umo)}">
        <summary class="task-head">
          <div class="task-name" title="${esc(it.umo)}">${esc(it.umo)}</div>
          <span class="badge ${phase[1]}">${phase[0]}</span>
        </summary>
        <div class="kv">
          <div><div class="k">下次检查</div><div class="v" title="${esc(nextClock ? "预计 " + nextClock : "还没有排程")}">${esc(next)}</div></div>
          <div><div class="k">未回复</div><div class="v" title="已连续未回复 / 设定的上限，达到上限会暂停主动消息">${esc(it.unanswered)}/${esc(limit)}</div></div>
          <div><div class="k">当前事件</div><div class="v" title="${esc(eventTitle)}">${esc(event)}</div></div>
          <div><div class="k">睡眠</div><div class="v">${esc(sleep)}</div></div>
          <div><div class="k">约定 · 香港时间</div><div class="v" title="${esc(appointmentTitle)}">${esc(appointment)}</div></div>
        </div>
        <div class="position-box">
          <strong>你们在哪儿</strong>
          <div class="positions" role="group" aria-label="纠正位置">
            ${[["together","在一起",togetherOn],["away","在外面",awayOn],
              [awayOn?"clear-away":"clear-together","先不确定",!awayOn&&!togetherOn]]
              .map(([op,title,on])=>`<button class="btn ghost" data-act="task" data-op="${op}" data-umo="${esc(it.umo)}" aria-pressed="${on}" ${on?"disabled":""}>${title}</button>`).join("")}
          </div>
        </div>
        <div class="task-actions">
          <button class="btn sm ghost" data-act="task" data-op="preview" data-umo="${esc(it.umo)}">生成预览</button>
        </div>
        <details class="task-log"><summary>管理与发送</summary>
        <div class="task-actions">
          <button class="btn sm" data-act="task" data-op="send" data-umo="${esc(it.umo)}">立即发送</button>
          <button class="btn sm ghost" data-act="task" data-op="resched" data-umo="${esc(it.umo)}">重新排程</button>
          <button class="btn sm ghost" data-act="task" data-op="reset" data-umo="${esc(it.umo)}">重置计数</button>
          <button class="btn sm ghost" data-act="task" data-op="clear-event" data-umo="${esc(it.umo)}">结束活动</button>
          <button class="btn sm ghost" data-act="task" data-op="clear-sleep" data-umo="${esc(it.umo)}">清除睡眠</button>
          <button class="btn sm ghost" data-act="task" data-op="clear-appointment" data-umo="${esc(it.umo)}">清除约定</button>
        </div></details>
        ${scheduleBlock}
        ${logBlock}
      </details>`;
    }).join("");
    $$("#task-list .task").forEach(box=>{
      const open=expanded.get(box.dataset.owner)||[t.sessions.length===1];
      box.open=open[0];
      $$("details",box).forEach((el,i)=>el.open=!!open[i+1]);
    });
  }

  // ---------------------------------------------------------------- 渲染：概率
  // 两张图各画各的：
  //   无事件：横轴 0 .. 最长间隔
  //   有事件：横轴 0 .. 事件剩余有效期（比上图短，所以事件会把触发往前压）
  // 纵轴封顶：四张柱形图共用「可调节」区里的那个百分比。
  // 以前用 Math.max(...bars) 取最高柱当满格，改权重/间隔时柱子高度几乎不变，
  // 看不出分布变化；现在按固定上限换算，超出的截顶并加一条亮边。
  const DEFAULT_CEILING_PCT = 20;
  // 记住上一次有效的纵轴上限：重渲染的瞬间输入框可能还没挂上，
  // 这时如果退回默认 20，纵轴一变柱子就会"跳一下"。
  let lastCeilingPct = null;

  function chartCeilingPct() {
    const el = document.querySelector('[data-section="web_panel"][data-path="chart_ceiling_pct"]');
    let v = el ? parseFloat(el.value) : NaN;
    if (!Number.isFinite(v) || v <= 0) {
      const raw = L.deepGet(sectionRoot("web_panel"), "chart_ceiling_pct", undefined);
      v = (typeof raw === "number" && raw > 0) ? raw : (lastCeilingPct || DEFAULT_CEILING_PCT);
    }
    const pct = Math.min(100, Math.max(1, v));
    lastCeilingPct = pct;
    return pct;
  }

  function chartCeilingValue() {
    return Math.max(0.0001, chartCeilingPct() / 100);
  }

  function barHeight(v, ceiling) {
    return Math.min(100, (v / ceiling) * 100);
  }

  function drawBars(chartEl, axisEl, spec, opts) {
    const bars = spec.bars || [];
    const count = spec.count || bars.length;
    const ceiling = chartCeilingValue();
    const now = opts.now;
    const start = (opts.start_minutes || 0) * 60; // 采样起点（lo），让柱子从 lo 对齐
    // 数据没变就整块跳过：避免保存配置后重新 innerHTML 造成柱子"跳一下"
    const sig = [count, ceiling, Math.round(now / 60), start,
      opts.kind, opts.scheduled_at || 0, (opts.quantiles || {}).p10 || 0,
      (opts.quantiles || {}).p90 || 0, bars.join(",")].join("|");
    if (chartEl.dataset.sig === sig) return;
    chartEl.dataset.sig = sig;
    chartEl.innerHTML = Array.from({ length: count }).map((_, i) => {
      const v = bars[i] || 0;
      const t0 = now + start + i * spec.bucket_minutes * 60;
      const t1 = t0 + spec.bucket_minutes * 60;
      const over = v > ceiling;
      const title = `${L.fmtClock(t0)} – ${L.fmtClock(t1)} · ${L.pct(v)}`
        + (over ? " · 超出纵轴上限，已截顶" : "");
      return `<div class="bar-wrap" data-i="${i}" title="${esc(title)}">`
        + `<div class="bar ${opts.kind}${over ? " clip" : ""}" style="height:${barHeight(v, ceiling)}%"></div></div>`;
    }).join("");

    if (opts.quantiles && !opts.noBand) {
      const span = count * spec.bucket_minutes * 60;
      const left = Math.max(0, Math.min(100, ((opts.quantiles.p10 - (now + start)) / span) * 100));
      const right = Math.max(0, Math.min(100, ((opts.quantiles.p90 - (now + start)) / span) * 100));
      const band = document.createElement("div");
      band.className = "range-band";
      band.style.left = left + "%";
      band.style.width = Math.max(1, right - left) + "%";
      chartEl.appendChild(band);
    }
    if (opts.scheduled_at) {
      const span = count * spec.bucket_minutes * 60;
      const at = ((opts.scheduled_at - (now + start)) / span) * 100;
      if (at >= 0 && at <= 100) {
        const pin = document.createElement("div");
        pin.className = "pin";
        pin.style.left = at + "%";
        const label = document.createElement("span");
        label.className = "pin-label";
        label.textContent = "已排程";
        if (at > 50) pin.classList.add("pin-end");
        pin.appendChild(label);
        chartEl.appendChild(pin);
      }
    }

    const ticks = L.axisTicks(now + start, spec.bucket_minutes, count, 4);
    axisEl.innerHTML = ticks.map((t) => `<span>+${t.minutes}m ${L.fmtClock(t.ts)}</span>`).join("");
  }

  function renderProbability() {
    // 调参时的实时预览优先；没有预览就用后端真实数据
    const p = state.probPreview || state.prob;
    if (!p) return;
    const previewing = !!state.probPreview;
    const meta = p.meta;
    const base = p.base;
    const ev = p.event;

    // 图一：无事件，覆盖 最短–最长
    drawBars($("#chart-base"), $("#axis-base"), base, {
      kind: "base",
      now: meta.now,
      start_minutes: meta.lo,
      quantiles: base.quantiles,
      scheduled_at: meta.scheduled_at,
    });
    $("#prob-base-meta").textContent = `${meta.lo}–${meta.hi} 分钟 · 每格 ${base.bucket_minutes} 分钟 · 满格 ${chartCeilingPct()}%`
      + (previewing ? " · 预览（未保存）" : "");
    $("#stats-base").innerHTML = `
      <div class="row wrap gap8">
        <span class="badge">期望间隔 ${base.mean_minutes} 分钟</span>
        <span class="muted">80% 落在 ${L.fmtClock(base.quantiles.p10)} – ${L.fmtClock(base.quantiles.p90)}</span>
        <span class="muted">中位 ${L.fmtClock(base.quantiles.p50)}</span>
      </div>
      <div class="muted" style="font-size:12px">
        区间内概率合计 ${L.pct(base.total_mass)}
        · 早段 ${meta.bands.early[0]}-${meta.bands.early[1]} · 中段 ${meta.bands.mid[0]}-${meta.bands.mid[1]} · 尾段 ${meta.bands.tail[0]}-${meta.bands.tail[1]}
      </div>`;

    // 图二：事件生效，只画到事件剩余有效期
    const chartEv = $("#chart-event");
    if (!ev) {
      chartEv.innerHTML = `<div class="muted" style="padding:20px">当前没有生效的事件。识别到「在吃饭」「在路上」这类事件后，这里会显示同一段时间的分布。</div>`;
      $("#axis-event").innerHTML = "";
      $("#prob-event-meta").textContent = "无";
      $("#stats-event").innerHTML = `<div class="muted" style="font-size:12px">没有事件时，触发概率就是上面那张图。</div>`;
    } else {
      drawBars(chartEv, $("#axis-event"), ev, {
        kind: "event",
        now: meta.now,
        start_minutes: meta.lo,
        quantiles: ev.quantiles,
        scheduled_at: meta.scheduled_at,
      });
      const used = ev.ttl_minutes - ev.remaining_minutes;
      $("#prob-event-meta").textContent = `${ev.label} · 剩余 ${ev.remaining_minutes}/${ev.ttl_minutes} 分钟 · 满格 ${chartCeilingPct()}%`;
      $("#stats-event").innerHTML = `
        <div class="row wrap gap8">
          <span class="badge">${esc(ev.label)}</span>
          ${ev.boost ? `<span class="muted">加成 ${Number(ev.boost).toFixed(2)}×</span>` : ""}
          <span class="muted">已过 ${Math.max(0, used)} 分钟</span>
          <span class="muted">期望间隔 ${ev.mean_minutes} 分钟</span>
          ${ev.boost_left ? "" : `<span class="muted">加成已用完 ${ev.boost_used}/${ev.boost_budget}，这条曲线与上图相同</span>`}
        </div>
        <div class="muted" style="font-size:12px">
          ${ev.mass_in_window >= 0.999
            ? "采样已限制在事件剩余时间内：会在事件结束前开口"
            : `这段时间内开口的概率 ${L.pct(ev.mass_in_window)}，剩下 ${L.pct(1 - ev.mass_in_window)} 落在事件过期之后`}
          · 80% 落在 ${L.fmtClock(ev.quantiles.p10)} – ${L.fmtClock(ev.quantiles.p90)}
        </div>`;
    }

    renderSleepCharts(p);
  }

  // 睡眠两张图：晚上睡觉（提醒窗口）+ 白天补觉（静音时长）
  function renderSleepCharts(p) {
    const sl = p.sleep;
    if (!sl) return;
    const now = p.meta.now;

    // 晚睡提醒：窗口 + 三段权重决定的落点分布
    const night = sl.night;
    drawSleepBars($("#chart-night"), $("#axis-night"), night, "night", 0);
    $("#prob-night-meta").textContent = `窗口 ${night.window_start}–${night.window_end} · ${night.span_minutes} 分钟 · 夜晚起 ${night.night_start} · 满格 ${chartCeilingPct()}%`;

    // 午睡提醒：同一套算法，权重独立；关掉时把这张图变灰
    const nap = sl.nap;
    drawSleepBars($("#chart-nap"), $("#axis-nap"), nap, "nap", 0);
    const napCard = $("#nap-chart-card");
    if (napCard) napCard.classList.toggle("dim", !nap.remind_enabled);
    $("#prob-nap-meta").textContent = nap.remind_enabled
      ? `窗口 ${nap.window_start}–${nap.window_end} · ${nap.span_minutes} 分钟 · 静音 ${nap.quiet_hours} 小时 · 满格 ${chartCeilingPct()}%`
      : `午睡提醒已关 · 静音 ${nap.quiet_hours} 小时 · 起床 ${sl.wake_time}`;
  }

  // 睡眠图专用：横轴不是「未来时间」而是「时长」，刻度用分钟数
  function drawSleepBars(chartEl, axisEl, spec, kind, _now) {
    const bars = spec.bars || [];
    const count = spec.count || bars.length;
    const ceiling = chartCeilingValue();
    const sig = [kind, count, spec.bucket_minutes, ceiling, bars.join(",")].join("|");
    if (chartEl.dataset.sig === sig) return;
    chartEl.dataset.sig = sig;
    chartEl.innerHTML = Array.from({ length: count }).map((_, i) => {
      const v = bars[i] || 0;
      const t0 = i * spec.bucket_minutes;
      const t1 = t0 + spec.bucket_minutes;
      const over = v > ceiling;
      const title = `+${t0}–${t1} 分钟 · ${L.pct(v)}` + (over ? " · 超出纵轴上限，已截顶" : "");
      return `<div class="bar-wrap" data-i="${i}" title="${esc(title)}">`
        + `<div class="bar ${kind}${over ? " clip" : ""}" style="height:${barHeight(v, ceiling)}%"></div></div>`;
    }).join("");
    const ticks = L.axisTicks(0, spec.bucket_minutes, count, 4);
    axisEl.innerHTML = ticks.map((t) => `<span>+${t.minutes}m</span>`).join("");
  }

  // ---------------------------------------------------------------- 实时预览
  // 调排程/权重时，把「还没保存」的表单值发给后端算一遍分布：只画图，不写配置。
  let previewTimer = null;
  let previewSeq = 0;
  let previewLastAt = 0;
  let lastPreviewErrAt = 0;
  const PREVIEW_MIN_GAP = 100; // 拖动时的最小间隔：够跟手，又不会把后端刷爆（实测单次 ~3ms）

  function probUmo() {
    const el = $("#prob-umo");
    const v = el ? el.value : "";
    if (v) return v;
    const first = sessionList()[0];
    return first ? first.umo : "";
  }

  // 节流而不是防抖：拖动时每 130ms 就跟一次，松手后再补最后一次，
  // 这样柱子是「跟着滑杆长」的，不是松手才跳。
  function schedulePreview() {
    if (!state.config) return;
    if (previewTimer) return; // 已有排队的，合并成一次
    const gap = Date.now() - previewLastAt;
    if (gap >= PREVIEW_MIN_GAP) {
      previewLastAt = Date.now();
      runPreview();
      return;
    }
    previewTimer = setTimeout(() => {
      previewTimer = null;
      previewLastAt = Date.now();
      runPreview();
    }, PREVIEW_MIN_GAP - gap);
  }

  // 只预览本页字段，和保存范围保持一致。
  function previewPatch() {
    if(currentPage==="prob") return collectTunePatch().patch;
    const patch={};
    if(currentPage!=="sleep") return patch;
    SLEEP_CONTAINERS.forEach((sel) => {
      const box = $(sel);
      if (!box) return;
      const r = collectPatch(box);
      Object.keys(r.patch).forEach((sec) => {
        patch[sec] = patch[sec] || {};
        Object.assign(patch[sec], r.patch[sec]);
      });
    });
    return patch;
  }

  async function runPreview() {
    const patch = previewPatch();
    if (!Object.keys(patch).length) return;
    const seq = ++previewSeq;
    try {
      const r = await api("POST", "probability/preview", { patch, umo: probUmo() });
      if (seq !== previewSeq) return; // 只认最后一次，避免请求乱序把图打回去
      state.probPreview = r;
      renderProbability();
      updatePreviewUI();
    } catch (err) {
      // 预览失败不打断编辑，但要让用户看见，而不是静默什么都不动
      if (seq !== previewSeq) return;
      const now = Date.now();
      if (now - lastPreviewErrAt > 15000) {
        lastPreviewErrAt = now;
        toast("预览失败：" + ((err && err.message) || "接口无响应"), "err");
      }
    }
  }

  // 睡眠区的滑块：防抖 120ms，拖的时候不用每像素都请求
  let sleepPreviewTimer = null;

  function scheduleSleepPreview() {
    if (!state.config) return;
    clearTimeout(sleepPreviewTimer);
    sleepPreviewTimer = setTimeout(() => {
      sleepPreviewTimer = null;
      runPreview();
    }, 120);
  }

  function updatePreviewUI() {
    const on = !!state.probPreview;
    ["#prob-preview-badge", "#sleep-preview-badge"].forEach((sel) => {
      const el = $(sel);
      if (el) el.classList.toggle("hidden", !on);
    });
    ["#prob-preview-reset", "#sleep-preview-reset"].forEach((sel) => {
      const el = $(sel);
      if (el) el.classList.toggle("hidden", !on);
    });
  }

  function resetPreview() {
    clearTimeout(previewTimer); clearTimeout(sleepPreviewTimer);
    previewTimer=sleepPreviewTimer=null;
    discardPage();
  }


  // 概率页的「调节」区：排程、加权采样分成两张卡，复用 schema 渲染，可编辑保存
  const TUNE_GROUPS = [
    { box: "#prob-sched", section: "friend_settings", paths: [
      "schedule_settings.min_interval_minutes", "schedule_settings.max_interval_minutes",
      "schedule_settings.max_unanswered_times",
    ]},
    { box: "#prob-weights", section: "custom_engine", paths: [
      "enable_weighted", "early_weight", "early_weight_event", "mid_weight",
      "tail_head_weight", "tail_floor_weight", "tail_decay_power",
    ]},
    { box: "#prob-weights", section: "web_panel", paths: ["chart_ceiling_pct"] },
  ];

  // 两个容器里同名控件的选择器（排程 / 加权分开渲染，取值要同时搜）
  function tuneSelector(section, path) {
    const part = `[data-section="${section}"][data-path="${path}"]`;
    return `#prob-sched ${part}, #prob-weights ${part}`;
  }

  // 两个容器合成一个 patch（预览和保存都用它）
  function collectTunePatch() {
    const patch = {};
    const clamped = [];
    ["#prob-sched", "#prob-weights"].forEach((sel) => {
      const box = $(sel);
      if (!box) return;
      const r = collectPatch(box);
      Object.keys(r.patch).forEach((sec) => {
        patch[sec] = patch[sec] || {};
        Object.assign(patch[sec], r.patch[sec]);
      });
      clamped.push(...r.clamped);
    });
    return { patch, clamped };
  }

  function renderProbTune() {
    if (!state.schema) return;
    const html = {};
    TUNE_GROUPS.forEach((g) => {
      html[g.box] = (html[g.box] || "") + g.paths.map((p) => renderField(g.section, p)).join("");
    });
    Object.keys(html).forEach((sel) => {
      const box = $(sel);
      if (!box) return;
      box.innerHTML = html[sel];
      // 数字框补边界
      $$("[data-section][data-path]", box).forEach((el) => {
        const r = limitFor(el.dataset.section, el.dataset.path);
        if (r && el.type === "number") { el.min = r[0]; el.max = r[1]; }
      });
    });
    renderPresets();
  }

  // 四个聊天频率档位（只调排程 + 加权采样），第 5 个「自定义」在手动改参数时自动切过去
  const PRESETS = {
    light:    { label: "偶尔聊", min: 60, max: 480, early: 0.6, mid: 1.0,  head: 1.3,  floor: 0.8,  decay: 0.4 },
    medium:   { label: "默认",   min: 5,  max: 240, early: 1.0, mid: 1.15, head: 1.15, floor: 0.6,  decay: 0.3 },
    slightly: { label: "稍微有点粘人", min: 5, max: 150, early: 1.5, mid: 1.2, head: 1.0, floor: 0.45, decay: 0.25 },
    clingy:   { label: "粘人",   min: 3,  max: 60,  early: 2.0, mid: 1.3,  head: 0.8,  floor: 0.3,  decay: 0.2 },
  };

  function presetValue() {
    // 读当前控件的值，用于判断匹配哪个档位。优先读数字框（有 data-type 的那个），
    // 因为滑杆字段是 range + number 双控件，range 框没有 data-type。
    const get = (section, path, isFloat, def) => {
      const els = $$(tuneSelector(section, path));
      let el = null;
      for (const e of els) { if (e.dataset && e.dataset.type) { el = e; break; } }
      if (!el) el = els[0];
      if (!el) return def;
      if (el.type === "checkbox") return el.checked;
      return isFloat ? parseFloat(el.value || "0") : parseInt(el.value || "0", 10);
    };
    return {
      min: get("friend_settings", "schedule_settings.min_interval_minutes", false, 5),
      max: get("friend_settings", "schedule_settings.max_interval_minutes", false, 240),
      early: get("custom_engine", "early_weight", true, 1.0),
      mid: get("custom_engine", "mid_weight", true, 1.15),
      head: get("custom_engine", "tail_head_weight", true, 1.15),
      floor: get("custom_engine", "tail_floor_weight", true, 0.6),
      decay: get("custom_engine", "tail_decay_power", true, 0.3),
    };
  }

  function matchPreset(v) {
    for (const key of ["light", "medium", "slightly", "clingy"]) {
      const p = PRESETS[key];
      if (v.min === p.min && v.max === p.max &&
          Math.abs(v.early - p.early) < 1e-6 && Math.abs(v.mid - p.mid) < 1e-6 &&
          Math.abs(v.head - p.head) < 1e-6 && Math.abs(v.floor - p.floor) < 1e-6 &&
          Math.abs(v.decay - p.decay) < 1e-6) {
        return key;
      }
    }
    return "custom";
  }

  function setField(section, path, value) {
    const el = $(tuneSelector(section, path));
    if (!el) return;
    el.value = value;
    // 滑杆联动
    const sync = $(`[data-sync="${el.id}"]`);
    if (sync) sync.value = value;
    if (el.dataset.sync) {
      const num = document.getElementById(el.dataset.sync);
      if (num) num.value = value;
    }
  }

  function applyPreset(key) {
    if (key === "custom") {
      highlightPreset("custom");
      return;
    }
    const p = PRESETS[key];
    if (!p) return;
    setField("friend_settings", "schedule_settings.min_interval_minutes", p.min);
    setField("friend_settings", "schedule_settings.max_interval_minutes", p.max);
    setField("custom_engine", "early_weight", p.early);
    setField("custom_engine", "mid_weight", p.mid);
    setField("custom_engine", "tail_head_weight", p.head);
    setField("custom_engine", "tail_floor_weight", p.floor);
    setField("custom_engine", "tail_decay_power", p.decay);
    highlightPreset(key);
    changed("prob");
    schedulePreview();
  }

  function highlightPreset(key) {
    $$("#preset-row .preset").forEach((b) => {
      b.classList.toggle("active", b.dataset.preset === key);
    });
    const hint = $("#preset-hint");
    if (hint) {
      const desc = { light: "少打扰，间隔长、拖后开口", medium: "平衡的默认节奏", slightly: "比默认黏一点，又不至于太频繁", clingy: "频繁、更快开口，更粘人", custom: "你手动调过的参数" }[key] || "";
      hint.textContent = desc;
    }
  }

  function renderPresets() {
    const v = presetValue();
    highlightPreset(matchPreset(v));
  }

  // 睡眠区：右边三块（晚睡 / 午睡 / 等会再睡），左边两张图，底部只剩作息与词表
  const SLEEP_NIGHT_PATHS = [
    "enable_sleep_reminder",
    "remind_window_start", "remind_window_end",
    "night_weight_early", "night_weight_mid", "night_weight_tail",
  ];
  const SLEEP_NAP_PATHS = [
    "nap_remind_enabled", "nap_window_start", "nap_window_end",
    "nap_weight_early", "nap_weight_mid", "nap_weight_tail",
  ];
  const SLEEP_WAIT_PATHS = [
    "wait_remind_min_minutes", "wait_remind_max_minutes",
    "wait_weight_early", "wait_weight_mid", "wait_weight_tail",
  ];
  const SLEEP_REST_PATHS = [
    "wake_time", "night_start_time", "sleep_quiet_hours",
    "sleep_keywords", "wait_keywords", "wake_keywords",
  ];
  const SLEEP_CONTAINERS = [
    "#sleep-night-controls", "#sleep-nap-controls",
    "#sleep-wait-controls", "#prob-sleep",
  ];

  function renderProbSleep() {
    if (!state.schema) return;
    [["#sleep-night-controls", SLEEP_NIGHT_PATHS],
      ["#sleep-nap-controls", SLEEP_NAP_PATHS],
      ["#sleep-wait-controls", SLEEP_WAIT_PATHS],
      ["#prob-sleep", SLEEP_REST_PATHS]].forEach(([sel, paths]) => {
      const box = $(sel);
      if (!box) return;
      box.innerHTML = paths.map((path) => renderField("custom_engine", path)).join("");
      $$("[data-section][data-path]", box).forEach((el) => {
        const r = limitFor(el.dataset.section, el.dataset.path);
        if (r && el.type === "number") { el.min = r[0]; el.max = r[1]; }
      });
    });
    applyConditions(); // 午睡关掉时，它的时间和权重直接隐藏
  }

  // 概率页的「在场状态」配置区
  function renderProbAway() {
    const box = $("#prob-away");
    if (!box || !state.schema) return;
    const paths = ["away_ttl_hours", "back_window_minutes", "away_keywords", "return_keywords"];
    box.innerHTML = paths.map((path) => renderField("custom_engine", path)).join("");
    $$("[data-section][data-path]", box).forEach((el) => {
      const r = limitFor(el.dataset.section, el.dataset.path);
      if (r && el.type === "number") { el.min = r[0]; el.max = r[1]; }
    });
  }

  // 概率页的「快回来了」配置区
  function renderProbReturnSoon() {
    const box = $("#prob-returnsoon");
    if (!box || !state.schema) return;
    const paths = ["enable_return_soon", "return_soon_keywords", "return_soon_boost", "return_soon_shrink"];
    box.innerHTML = paths.map((path) => renderField("custom_engine", path)).join("");
    $$("[data-section][data-path]", box).forEach((el) => {
      const r = limitFor(el.dataset.section, el.dataset.path);
      if (r && el.type === "number") { el.min = r[0]; el.max = r[1]; }
    });
  }

  // ---------------------------------------------------------------- 渲染：配置
  // 文案、滑杆范围、可选项全部来自 _conf_schema.json，也就是 AstrBot 插件配置页看到的那一份。
  const SECTIONS = [
    {
      section: "friend_settings", title: "基础", note: "保存后立即生效",
      paths: ["enable", "session_list", "enable_auto_start", "auto_start_delay_minutes", "proactive_prompt"],
    },
    {
      section: "friend_settings", title: "上下文注入", note: "决定开口前能看到多少前文",
      paths: [
        "context_settings.use_conversation_history", "context_settings.use_platform_history",
        "context_settings.platform_history_count", "context_settings.include_bot_messages",
        "context_settings.platform_history_prompt",
      ],
    },
    {
      section: "friend_settings", title: "省 token",
      note: "只影响主动消息，正常回复不走这里；上限与窗口无关，保存后立即生效",
      paths: [
        "context_settings.include_history_images",
        "context_settings.include_history_think",
        "context_settings.history_hard_limit",
        "context_settings.enable_context_window",
        "context_settings.context_window_count",
        "context_settings.context_window_hours",
        "context_settings.context_window_min_messages",
      ],
    },
    {
      section: "custom_engine", title: "约定提醒",
      note: "保存后对所有聊天对象生效",
      paths: [
        "enable_appointment",
        "appointment_lead_enabled", "appointment_lead_minutes",
        "appointment_merge_minutes",
        "appointment_followup_enabled", "appointment_followup_minutes",
        "appointment_max_followups",
        "appointment_max_hours", "appointment_max_per_day",
        "appointment_keywords",
        "appointment_gray_per_hour", "appointment_gray_per_day",
      ],
    },
    {
      section: "friend_settings", title: "分段发送", note: "保存后立即生效",
      paths: [
        "segmented_reply_settings.enable", "segmented_reply_settings.enable_smart_split",
        "segmented_reply_settings.split_regex", "segmented_reply_settings.no_split_around",
        "segmented_reply_settings.max_segments", "segmented_reply_settings.min_segment_length",
        "segmented_reply_settings.balanced_split",
        "segmented_reply_settings.balanced_split_ratio_min",
        "segmented_reply_settings.balanced_split_ratio_max",
        "segmented_reply_settings.trim_edge_blank",
        "segmented_reply_settings.enable_content_cleanup",
        "segmented_reply_settings.content_cleanup_rule",
        "segmented_reply_settings.delay_strategy",
        "segmented_reply_settings.random_min", "segmented_reply_settings.random_max",
        "segmented_reply_settings.linear_base", "segmented_reply_settings.linear_factor",
        "segmented_reply_settings.log_base", "segmented_reply_settings.log_factor",
        "segmented_reply_settings.fixed_delay",
      ],
    },
    {
      section: "custom_engine", title: "事件感知", note: "改动后需重载插件",
      paths: ["learn_rhythm", "enable_event", "enable_llm_event", "llm_event_provider"],
    },
    {
      section: "custom_engine", title: "识别判定", note: "改完立即生效",
      paths: ["enable_utterance_judge", "judge_strict", "enable_gray_review",
              "gray_review_per_hour", "gray_review_per_day", "decision_log_size",
              "bot_nicknames", "period_end_keywords"],
    },
    {
      section: "web_panel", title: "面板", note: "改动后需重载插件",
      paths: ["enable", "host", "port", "password", "allow_embed"],
    },
  ];

  // 极端情况下（接口没返回）的兜底边界
  const FALLBACK_LIMITS = {
    "friend_settings.schedule_settings.min_interval_minutes": [1, 2880],
    "friend_settings.schedule_settings.max_interval_minutes": [1, 2880],
    "web_panel.port": [1024, 65535],
  };

  function fieldMeta(section, path) {
    const f = state.schema && state.schema.fields;
    return (f && f[section + "." + path]) || null;
  }

  function limitFor(section, path) {
    const meta = fieldMeta(section, path);
    if (meta && meta.slider) return [meta.slider.min, meta.slider.max];
    return FALLBACK_LIMITS[section + "." + path] || null;
  }

  function sectionRoot(section) {
    const c = state.config || {};
    return c[section] || {};
  }

  function currentValue(section, path) {
    const v = L.deepGet(sectionRoot(section), path, undefined);
    if (v !== undefined && v !== null) return v;
    const meta = fieldMeta(section, path);
    return meta ? meta.default : "";
  }

  function fieldId(section, path) {
    return "f-" + section + "-" + String(path).replace(/\./g, "-");
  }

  function renderField(section, path) {
    const meta = fieldMeta(section, path);
    if (!meta) return "";
    const value = currentValue(section, path);
    const desc = meta.description || path;
    const common = `data-section="${section}" data-path="${path}"`;
    const hints = [];
    if (meta.hint) hints.push(meta.hint);
    let inner = "";
    let wide = false;

    if (meta.type === "bool") {
      return `<div class="field" data-field="${section}.${path}"><label class="switch">
        <input type="checkbox" ${common} ${value ? "checked" : ""}><span>${esc(desc)}</span>
      </label>${hints.length ? `<span class="hint" title="${esc(hints.join(" · "))}">${esc(hints.join(" · "))}</span>` : ""}</div>`;
    }

    if (meta.slider) {
      const step = meta.type === "int" ? 1 : (meta.slider.step || 0.05);
      const id = fieldId(section, path);
      const fmtMin = meta.slider.min;
      const fmtMax = meta.slider.max;
      // 范围直接标在滑块两端，比下面单独一行"范围 x–y"更直观
      inner = `<div class="slider">
        <span class="range-end">${esc(fmtMin)}</span>
        <input type="range" class="range" min="${meta.slider.min}" max="${meta.slider.max}" step="${step}"
               value="${esc(value)}" data-sync="${id}">
        <span class="range-end">${esc(fmtMax)}</span>
        <input class="input num" id="${id}" type="number" min="${meta.slider.min}" max="${meta.slider.max}"
               step="${meta.type==="int"?1:"any"}" ${common} data-type="${meta.type}" value="${esc(value)}">
      </div>`;
    } else if (meta.type === "int" || meta.type === "float") {
      inner = `<input class="input" type="number" step="${meta.type === "int" ? 1 : "any"}"
        ${common} data-type="${meta.type}" value="${esc(value)}">`;
    } else if (meta.type === "list") {
      wide = true;
      inner = `<textarea class="input" ${common} data-type="list" rows="3"
        placeholder="每行一个">${esc((Array.isArray(value) ? value : []).join("\n"))}</textarea>`;
    } else if (meta.type === "text") {
      wide = true;
      inner = `<textarea class="input" ${common} rows="5">${esc(value === undefined || value === null ? "" : value)}</textarea>`;
    } else if (meta.options && meta.options.length) {
      inner = `<select class="input" ${common}>${meta.options.map((o, i) =>
        `<option value="${esc(o)}" ${String(value) === String(o) ? "selected" : ""}>${esc((meta.labels || [])[i] || o)}</option>`).join("")}</select>`;
    } else if (path === "password") {
      // 接口只回 has_password，不会把明文带回来
      const has = !!(sectionRoot(section) || {}).has_password;
      inner = `<input class="input" type="password" ${common}
        placeholder="${has ? "已设置，留空表示不修改" : "留空表示不验证"}">`;
    } else {
      inner = `<input class="input" ${common} value="${esc(value === undefined || value === null ? "" : value)}">`;
    }

    return `<div class="field ${wide ? "span2" : ""}" data-field="${section}.${path}">
      <label>${esc(desc)}</label>${inner}
      ${hints.length ? `<span class="hint" title="${esc(hints.join(" · "))}">${esc(hints.join(" · "))}</span>` : ""}
    </div>`;
  }

  // 条件显示：与 AstrBot 配置页一致，开关没打开的相关项直接收起来
  function applyConditions() {
    describeReminders();
    $$("[data-field]").forEach((box) => {
      const [section, path] = box.dataset.field.split(/\.(.+)/);
      const meta = fieldMeta(section, path);
      if (!meta || !meta.condition) return;
      const prefix = path.includes(".") ? path.slice(0, path.lastIndexOf(".") + 1) : "";
      const ok = Object.keys(meta.condition).every((key) => {
        const el = $(`[data-section="${section}"][data-path="${prefix}${key}"]`);
        if (!el) return true;
        const actual = el.type === "checkbox" ? el.checked : el.value;
        return String(actual) === String(meta.condition[key]);
      });
      box.classList.toggle("hidden", !ok);
    });
  }

  function renderConfig() {
    const c = state.config;
    if (!c) return;
    const used = {};
    const cards = SECTIONS.map((g) => {
      const body = g.paths.map((path) => {
        used[g.section + "." + path] = true;
        return renderField(g.section, path);
      }).join("");
      const reminder = g.paths.includes("enable_appointment");
      return `<div class="card" ${reminder ? 'id="appointments" tabindex="-1"' : ""}>
        <div class="card-head"><h3>${esc(g.title)}</h3><span class="muted">${esc(g.note)}</span></div>
        ${reminder ? `<div class="reminder-info">
          <strong>最近的安排 · 香港时间</strong><p id="upcoming"></p>
          <p>提醒时间来自聊天里说好的具体事项，每条约定可以有不同的时间。想只提醒一次，保留约定提醒，关闭「提前一句」和「没回再补一句」。</p>
          <p id="reminder-example" aria-live="polite"></p>
          <span class="note">上方示例随开关变化。点击下方「保存」才会生效。饭点、催睡和普通聊天单独设置。</span>
        </div>` : ""}<div class="form-grid">${body}</div>
      </div>`;
    });

    // 没在上面的分组里出现的字段，统一放到「其他」，避免以后加配置项时漏掉
    // 但已经移到概率页的字段要跳过，不在配置页重复出现
    const MOVED_TO_PROB = new Set([
      "friend_settings.schedule_settings.min_interval_minutes",
      "friend_settings.schedule_settings.max_interval_minutes",
      "friend_settings.schedule_settings.max_unanswered_times",
      "custom_engine.enable_weighted", "custom_engine.early_weight",
      "custom_engine.early_weight_event", "custom_engine.mid_weight",
      "custom_engine.tail_head_weight", "custom_engine.tail_floor_weight",
      "custom_engine.tail_decay_power",
      "custom_engine.enable_sleep_reminder",
      "custom_engine.remind_window_start",
      "custom_engine.remind_window_end", "custom_engine.wake_time",
      "custom_engine.nap_remind_enabled", "custom_engine.nap_window_start",
      "custom_engine.nap_window_end", "custom_engine.night_start_time",
      "custom_engine.sleep_quiet_hours", "custom_engine.sleep_keywords",
      "custom_engine.wait_keywords", "custom_engine.wake_keywords",
      "custom_engine.wait_remind_min_minutes", "custom_engine.wait_remind_max_minutes",
      "custom_engine.wait_weight_early", "custom_engine.wait_weight_mid",
      "custom_engine.wait_weight_tail",
      "custom_engine.night_weight_early", "custom_engine.night_weight_mid",
      "custom_engine.night_weight_tail",
      "custom_engine.nap_weight_early", "custom_engine.nap_weight_mid",
      "custom_engine.nap_weight_tail",
      "custom_engine.away_ttl_hours", "custom_engine.back_window_minutes",
      "custom_engine.away_keywords", "custom_engine.return_keywords",
      "custom_engine.enable_return_soon", "custom_engine.return_soon_keywords",
      "custom_engine.return_soon_boost", "custom_engine.return_soon_shrink",
      // 纵轴封顶已经放在概率页的「可调节」区，配置页不再重复出现
      "web_panel.chart_ceiling_pct",
    ]);
    const rest = [];
    const fields = (state.schema && state.schema.fields) || {};
    Object.keys(fields).forEach((full) => {
      if (used[full] || MOVED_TO_PROB.has(full)) return;
      const idx = full.indexOf(".");
      rest.push(renderField(full.slice(0, idx), full.slice(idx + 1)));
    });
    if (rest.length) {
      cards.push(`<div class="card">
        <div class="card-head"><h3>其他</h3><span class="muted">配置里新增但面板还没归类的项</span></div>
        <div class="form-grid">${rest.join("")}</div>
      </div>`);
    }

    cards.push(`
      <div class="card">
        <div class="card-head"><h3>内置提示词</h3><span class="muted">只在 Web 面板可见；改动立即生效</span></div>
        <div class="form-grid">
          <div class="field span2">
            <div class="field-label-row"><label>语义识别提示词</label><button class="btn ghost sm" data-act="overrides-reset-one" data-field="classify_sys_prompt">重置</button></div>
            <textarea class="input" id="ov-classify" rows="8" placeholder="支持 {{catalog}} 占位符（事件类别表）"></textarea>
            <span class="hint">关键词没命中时，让模型判断「正在做/要去做」哪件事的提示词。支持 {{catalog}}。</span>
          </div>
          <div class="field span2">
            <div class="field-label-row"><label>提醒睡觉话术</label><button class="btn ghost sm" data-act="overrides-reset-one" data-field="reminder_hint">重置</button></div>
            <textarea class="input" id="ov-reminder" rows="4" placeholder="支持 {{time}} 占位符（当前时间）"></textarea>
            <span class="hint">触发「该睡了」提醒时给模型的场景提示。支持 {{time}}。</span>
          </div>
          <div class="field span2">
            <div class="field-label-row"><label>约定到点话术</label><button class="btn ghost sm" data-act="overrides-reset-one" data-field="appointment_hint">重置</button></div>
            <textarea class="input" id="ov-appointment" rows="4" placeholder="支持 {{time}} {{time_text}} {{label}} {{raw}} 占位符"></textarea>
            <span class="hint">到点那一刻给模型的场景提示。支持 {{time}}、{{time_text}}（12:00）、{{label}}、{{raw}}（原话）。</span>
          </div>
        </div>
        <div class="row gap8" style="margin-top:12px">
          <button class="btn sm" data-act="overrides-save">保存提示词</button>
        </div>
      </div>`);

    const keys=["basic","context","tokens","appointments","segments","event","judge","panel"];
    if(rest.length) keys.push("other");
    keys.push("prompts");
    $("#config-root").innerHTML=cards.map((html,i)=>`<div data-page="${keys[i]}" hidden>${html}</div>`).join("");
    renderProbTune(); renderProbSleep(); renderProbAway(); renderProbReturnSoon();
    for(const box of $$("[data-page]")) {
      if(!["rules","prompts"].includes(box.dataset.page)) rememberBase(box.dataset.page,box);
    }
    renderPresets();
    renderIndex();
    showPage(currentPage,false);
    $('[data-act="rhythm-toggle"]').textContent=c.custom_engine?.learn_rhythm===false?"继续学习":"暂停学习";
    pageBox("prompts").inert=true;
    updateUpcoming();
    describeReminders();

    $$("[data-section][data-path]").forEach((el) => {
      const r = limitFor(el.dataset.section, el.dataset.path);
      if (r && el.type === "number") { el.min = r[0]; el.max = r[1]; }
    });
    applyConditions();
    loadOverrides();
    if(currentPage==="rules") loadRules();
    else state.rules=null;
  }

  let overrideSeq=0, ruleSeq=0;
  async function loadOverrides() {
    const seq=++overrideSeq;
    try {
      const data = await api("GET", "overrides");
      if(seq!==overrideSeq)return;
      state.overrides=data;
      const ov = data.overrides || {};
      const dfl = data.defaults || {};
      // 未自定义时显示内置默认内容（可读可改），保存后即为覆盖值
      $("#ov-classify").value = ov.classify_sys_prompt || dfl.classify_sys_prompt || "";
      $("#ov-reminder").value = ov.reminder_hint || dfl.reminder_hint || "";
      $("#ov-appointment").value = ov.appointment_hint || dfl.appointment_hint || "";
      rememberBase("prompts",pageBox("prompts"));
      pageBox("prompts").inert=false;
      updateButtons();
    } catch(e) { state.overrides=null; showErr(e); }
  }

  async function saveOverrides(btn) {
    await withBusy(btn, async () => {
      const classify = $("#ov-classify").value;
      const reminder = $("#ov-reminder").value;
      const appointment = $("#ov-appointment").value;
      await api("POST", "overrides/save", {
        overrides: {
          classify_sys_prompt: classify,
          reminder_hint: reminder,
          appointment_hint: appointment,
        },
      });
      if(classify===$("#ov-classify").value&&reminder===$("#ov-reminder").value&&appointment===$("#ov-appointment").value) {
        drafts.delete("prompts");
        rememberBase("prompts",pageBox("prompts"));updateButtons();
      }
      toast("提示词已保存，立即生效","ok");
    }).catch(showErr);
  }

  function resetOneOverride(field) {
    const dfl = (state.overrides && state.overrides.defaults) || {};
    if (field === "classify_sys_prompt") {
      $("#ov-classify").value = dfl.classify_sys_prompt || "";
    } else if (field === "reminder_hint") {
      $("#ov-reminder").value = dfl.reminder_hint || "";
    } else if (field === "appointment_hint") {
      $("#ov-appointment").value = dfl.appointment_hint || "";
    }
  }

  async function loadRules() {
    const source = $("#rules-source");
    const list = $("#rules-list");
    if (!source || !list) return;
    const seq=++ruleSeq;
    pageBox("rules").inert=true;
    try {
      const data = await api("GET", "rules");
      if(seq!==ruleSeq)return;
      state.rules=data;
      source.textContent = data.source === "config"
        ? "来源：插件配置（保存后需重载）"
        : "来源：event_rules.json（保存后热生效）";
      list.innerHTML = (data.rules || []).map((r, i) => ruleRow(r, i)).join("");
      rememberBase("rules",pageBox("rules"));
      pageBox("rules").inert=false;updateButtons();
    } catch(e) {
      if(seq!==ruleSeq)return;
      state.rules=null;list.textContent=e.message;
    }
  }

  function ruleRow(r, i) {
    const kw = (v) => Array.isArray(v) ? v.join(",") : String(v || "");
    return `<div class="rule" data-i="${i}">
      <div class="field"><label>标识</label><input class="input sm" data-rule="name" value="${esc(r.name || "")}"></div>
      <div class="field"><label>显示名</label><input class="input sm" data-rule="label" value="${esc(r.label || "")}"></div>
      <div class="field"><label>有效分钟</label><input class="input sm" type="number" min="5" max="240" data-rule="ttl_minutes" value="${esc(r.ttl_minutes || 45)}"></div>
      <div class="field"><label>加成</label><input class="input sm" type="number" min="1" max="10" step="0.1" data-rule="boost" value="${esc(r.boost || 3)}"></div>
      <div class="field"><label>开始词</label><input class="input sm" data-rule="keywords" value="${esc(kw(r.keywords))}"></div>
      <div class="field"><label>结束词</label><input class="input sm" data-rule="stop_keywords" value="${esc(kw(r.stop_keywords))}"></div>
      <button class="btn sm danger icon" data-act="rule-del" data-i="${i}" title="删除这条规则" aria-label="删除">
        <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path fill="currentColor" d="M9 3h6l1 2h4a1 1 0 0 1 0 2h-1v12a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V7H4a1 1 0 0 1 0-2h4l1-2Zm-2 4v12h10V7H7Zm2 2h2v8H9V9Zm4 0h2v8h-2V9Z"/></svg>
      </button>
      <div class="field rule-hint"><label>接话话术（hint，可选）</label><textarea class="input sm" data-rule="hint" rows="2" placeholder="留空则只用事实陈述，由模型自己判断">${esc(r.hint || "")}</textarea></div>
    </div>`;
  }

  // 滑杆拖动 / 数字框输入，两边保持同步
  document.addEventListener("input", (ev) => {
    const t = ev.target;
    if (!t) return;
    if (t.dataset && t.dataset.sync) {
      const box = document.getElementById(t.dataset.sync);
      if (box) { box.value = t.value; box.dispatchEvent(new Event("change", { bubbles: true })); }
      if (box && box.dataset && box.dataset.path === "chart_ceiling_pct") {
        renderProbability();
        return;
      }
      // 拖滑杆时补发预览：滑杆本身没有 data-path，得顺着 data-sync 找回数字框
      if (box && box.closest && (box.closest("#prob-sched") || box.closest("#prob-weights"))) {
        highlightPreset("custom");
        schedulePreview();
      } else if (box && box.closest && SLEEP_CONTAINERS.some((sel) => box.closest(sel))) {
        scheduleSleepPreview();
      }
      return;
    }
    if (t.id) {
      const range = $(`[data-sync="${t.id}"]`);
      if (range) range.value = Number(t.value || 0);
    }
    // 改纵轴封顶：立刻重画四张图，不用等保存
    if (t.dataset && t.dataset.path === "chart_ceiling_pct") {
      renderProbability();
      return;
    }
    // 睡眠区：改权重/窗口/开关都实时预览（只画图，不写配置）
    if (t.closest && SLEEP_CONTAINERS.some((sel) => t.closest(sel)) && t.dataset && t.dataset.path) {
      scheduleSleepPreview();
      return;
    }
    // 手动改排程/加权采样参数 → 自动切到「自定义」档位，并实时预览曲线
    if (t.closest && (t.closest("#prob-sched") || t.closest("#prob-weights")) && t.dataset && t.dataset.path) {
      highlightPreset("custom");
      schedulePreview();
    }
  });

  // ---------------------------------------------------------------- 动作
  function deliveryToast(r) {
    const blocked = {sleeping: "睡眠免打扰", unanswered_limit: "未回复达到上限", disabled: "插件已关闭", busy: "该会话正在发送", empty_generation: "生成为空", error: "发送流程异常"};
    if (r.delivery_status === "partial") {
      toast(`部分发送：${r.delivered_segments}/${r.planned_segments} 段`, "warn");
    } else if (r.sent) {
      toast(`已发送，未回复计数 ${r.unanswered}`, "ok");
    } else {
      toast(`没有发出：${blocked[r.reason] || "发送接口未确认送达"}`, "err");
    }
  }

  async function quickAction(op, umo, btn) {
    await withBusy(btn, async () => {
      if (op === "reload-plugin") return doReload();
      if (!umo) throw new Error("还没有配置会话");
      if (op === "preview") {
        const r = await api("POST", "preview", { umo });
        toast(r.text ? `预览：${r.text}` : "生成为空", r.text ? "ok" : "err");
      } else if (op === "fire") {
        const r = await api("POST", "fire", { umo });
        deliveryToast(r);
      } else if (op === "resched") {
        const r = await api("POST", "reschedule", { umo });
        toast(`已重排：${L.fmtDuration(r.next_in_seconds)}后`, "ok");
      }
      await refreshAll();
    }).catch(showErr);
  }

  async function taskAction(op, umo, btn) {
    await withBusy(btn, async () => {
      if (op === "preview") return quickAction("preview", umo, null);
      if (op === "send") {
        if(!confirm("将立即向 "+L.shortUmo(umo)+" 发送真实消息，继续吗？"))return;
        const r=await api("POST","fire",{umo});
        deliveryToast(r);
      } else if (op === "resched") {
        const r = await api("POST", "reschedule", { umo });
        toast(`已重排：${L.fmtDuration(r.next_in_seconds)}后`, "ok");
      } else if (op === "reset") {
        state.tasks = await api("POST", "tasks/action", { action: "reset_unanswered", umo });
        toast("已重置未回复计数", "ok");
      } else if (op === "clear-event") {
        state.tasks = await api("POST", "tasks/action", { action: "clear_event", umo });
        toast("已清除当前事件", "ok");
      } else if (op === "clear-sleep") {
        state.tasks = await api("POST", "tasks/action", { action: "clear_sleep", umo });
        toast("已清除睡眠状态", "ok");
      } else if (op === "clear-appointment") {
        state.tasks = await api("POST", "tasks/action", { action: "clear_appointment", umo });
        toast("已清除约定", "ok");
      } else if (op === "together") {
        state.tasks = await api("POST", "tasks/action", { action: "mark_together", umo });
        toast("已设为「在一起」：提示词按「就在旁边」生成", "ok");
      } else if (op === "clear-together") {
        state.tasks = await api("POST", "tasks/action", { action: "clear_together", umo });
        toast("已取消在一起", "ok");
      } else if (op === "away") {
        state.tasks = await api("POST", "tasks/action", { action: "mark_away", umo });
        toast("已设为「不在身边」：不再生成「就在你旁边」", "ok");
      } else if (op === "clear-away") {
        state.tasks = await api("POST", "tasks/action", { action: "clear_away", umo });
        toast("已清除外出状态，位置待确认", "ok");
      } else if (op === "undo") {
        const id = Number(btn && btn.dataset ? btn.dataset.id : 0);
        state.tasks = await api("POST", "tasks/action", { action: "undo_decision", id });
        await loadDecisions();
        toast("已撤销这条判定", "ok");
      } else if (op === "remove") {
        if (!confirm("确定移除这个会话？")) return;
        state.tasks = await api("POST", "tasks/action", { action: "remove", umo });
        toast("已移除", "ok");
      }
      renderTasks(); renderOverview();
      await refreshStatus();
    }).catch(showErr);
  }

  async function doReload() {
    await api("POST", "reload", {});
    toast("已提交重载，正在等待恢复…");
    for (let i = 0; i < 25; i++) {
      await new Promise((r) => setTimeout(r, 800));
      try {
        state.status = await api("GET", "status");
        renderHeader();
        toast("重载完成", "ok");
        await refreshAll();
        $("#reload-note").hidden=true;
        return true;
      } catch (_) { /* 重载期间连接会断，继续等 */ }
    }
    toast("20 秒内未恢复，请到 AstrBot 插件列表手动重载", "err");
  }

  // ---------------------------------------------------------------- 配置保存
  function fieldLabel(el) {
    const box = el.closest(".field");
    const label = box ? box.querySelector("label") : null;
    return (label ? label.textContent : el.dataset.path || "").trim();
  }

  function collectPatch(root,onlyChanged=false) {
    const patch = {};
    const clamped = [];
    const prior=onlyChanged?baseline.get(root.dataset.page):null;
    $$("[data-section][data-path]", root).forEach((el,i) => {
      if(prior && prior[i]===valueOf(el))return;
      const section = el.dataset.section;
      const path = el.dataset.path;
      let value;
      if (el.type === "checkbox") value = el.checked;
      else if (el.dataset.type === "int") value = parseInt(el.value || "0", 10);
      else if (el.dataset.type === "float") value = parseFloat(el.value || "0");
      else if (el.dataset.type === "list") value = el.value.split("\n").map((s) => s.trim()).filter(Boolean);
      else value = el.value;
      if (path === "password" && !value) return; // 留空表示不修改

      const r = limitFor(section, path);
      if (r && typeof value === "number" && !isNaN(value)) {
        const fixed = Math.min(r[1], Math.max(r[0], value));
        if (fixed !== value) {
          value = fixed;
          el.value = fixed;
          clamped.push(`${fieldLabel(el)} → ${fixed}`);
        }
      }
      patch[section] = patch[section] || {};
      L.deepSet(patch[section], path, value);
    });
    return { patch, clamped };
  }

  function scheduleError(patch) {
    const cur = (state.config && state.config.friend_settings &&
      state.config.friend_settings.schedule_settings) || {};
    const p = ((patch.friend_settings || {}).schedule_settings) || {};
    const lo = p.min_interval_minutes !== undefined ? p.min_interval_minutes : cur.min_interval_minutes;
    const hi = p.max_interval_minutes !== undefined ? p.max_interval_minutes : cur.max_interval_minutes;
    if (lo === undefined || hi === undefined) return "";
    if (Number(lo) > Number(hi)) return `最短间隔（${lo}）不能大于最长间隔（${hi}）`;
    return "";
  }

  // Each settings page owns its patch. Never submit fields from a hidden sibling.
  async function savePage(btn,thenReload=false) {
    const key=currentPage, box=pageBox(key), target=probUmo();
    if(saving||!box||box.inert||!drafts.has(key)) return;
    const fields=controls(box);
    const prior=baseline.get(key);
    const bad=fields.find((el,i)=>(key==="rules"||valueOf(el)!==prior?.[i]) && el.type==="number" && (!el.value || !el.validity.valid));
    if(bad){bad.closest("details")?.setAttribute("open","");bad.focus();toast("请检查数字和允许范围","err");return;}
    const rules=key==="rules"?collectRules():null;
    const {patch,clamped}=collectPatch(box,true);
    const error=key==="prob"?scheduleError(patch):"";
    if(error) return toast(error,"err");
    saving=true;
    box.inert=true;
    saveMore.disabled=true;
    try {
      await withBusy(btn,async()=>{
        const result=rules ? await api("POST","rules/save",{rules:rules.rules}) :
          await api("POST","config/save",{patch});
        drafts.delete(key);
        baseline.set(key,values(box));
        updateButtons();
        if(rules?.fixed||clamped.length) toast("部分数值已按范围调整");
        toast("已保存"+titles[key],"ok");
        const reload=thenReload||(result.need_reload&&["prob","presence","sleep","rules"].includes(key));
        if(result.need_reload||reload) $("#reload-note").hidden=false;
        if(reload) {
          try { if(!await doReload()) return; }
          catch(e) {toast("已保存，重载失败。可点「立即重载」重试。","err");return;}
        }
        if(key==="prob" && target && (result.changed||[]).some(k=>/schedule_settings|interval_minutes|unanswered|weighted|weight|decay/.test(k))) {
          try {
            const rs=await api("POST","reschedule",{umo:target});
            toast("已按新参数重新排程："+L.fmtDuration(rs.next_in_seconds)+"后","ok");
          } catch(e) {toast("频率已保存，重排失败。请点「重新排程」重试。","err");}
        }
        try {
          if(!reload) await refreshAll();
          else if(key==="prob"&&currentPage==="prob") await loadProbability();
        } catch(e) {toast("已保存，未能刷新数据，请重新刷新","err");}
      });
    } catch(e) { showErr(e); }
    finally {box.inert=false;saving=false;saveMore.disabled=false;updateButtons();}
  }

  function collectRules() {
    let fixed = 0;
    const rules = $$(".rule").map((row) => {
      const get = (k) => { const el = row.querySelector(`[data-rule="${k}"]`); return el ? el.value : ""; };
      const split = (v) => String(v).split(",").map((s) => s.trim()).filter(Boolean);
      const ttlRaw = parseInt(get("ttl_minutes") || "45", 10) || 45;
      const boostRaw = parseFloat(get("boost") || "3") || 3;
      const ttl = Math.min(240, Math.max(5, ttlRaw));
      const boost = Math.min(10, Math.max(1, boostRaw));
      if (ttl !== ttlRaw || boost !== boostRaw) fixed += 1;
      return {
        __template_key: "event_rule",
        name: get("name").trim(),
        label: get("label").trim(),
        ttl_minutes: ttl,
        boost: boost,
        boost_budget: 1,
        keywords: split(get("keywords")),
        stop_keywords: split(get("stop_keywords")),
        hint: get("hint").trim(),
      };
    });
    return { rules, fixed };
  }

  async function probResched() {
    const umo = ($("#prob-umo") || {}).value || (sessionList()[0] || {}).umo || "";
    if (!umo) { toast("还没有配置会话", "err"); return; }
    const r = await api("POST", "reschedule", { umo });
    toast(`已重排：${L.fmtDuration(r.next_in_seconds)}后`, "ok");
    await loadProbability();
  }

  // ---------------------------------------------------------------- 登录
  let loginShown = false;
  function showLogin() {
    if (loginShown) return;
    loginShown = true;
    $("#login-overlay").classList.remove("hidden");
    setTimeout(() => $("#login-password").focus(), 50);
  }

  $("#login-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (bridge()) {
      $("#login-error").textContent = "该通道由 AstrBot 登录态保护，无需在此输入密码";
      return;
    }
    const pwd = $("#login-password").value;
    try {
      await api("POST", "login", { password: pwd });
      $("#login-overlay").classList.add("hidden");
      loginShown = false;
      await refreshAll();
      toast("已登录", "ok");
    } catch (e) {
      $("#login-error").textContent = e.message;
    }
  });

  const saveMore = $("#save-more"), saveActions = $("#save-actions");
  function showSaveOptions(open) {
    saveActions.hidden = !open;
    saveMore.setAttribute("aria-expanded", String(open));
  }
  saveMore.addEventListener("click", () => showSaveOptions(saveActions.hidden));
  document.addEventListener("keydown", ev => {
    if (ev.key === "Escape" && !saveActions.hidden) {
      showSaveOptions(false);
      saveMore.focus();
    }
  });
  document.addEventListener("focusin", ev => {
    if (!ev.target.closest(".savebar")) showSaveOptions(false);
  });
  document.addEventListener("click", ev => {
    if (!saveMore.contains(ev.target)) showSaveOptions(false);
  });
  // ---------------------------------------------------------------- 事件
  document.addEventListener("click", async (ev) => {
    const open=ev.target.closest("[data-open]");
    if(open) return enterPage(open.dataset.open);
    if(ev.target.closest("[data-back]")) {
      if(history.state?.miniPage===currentPage) history.back();
      else showPage("");
      return;
    }
    const go = ev.target.closest("[data-go]");
    if (go) {
      const umo=$("#ov-umo").value;
      if(go.dataset.go==="review") $("#review-umo").value=umo;
      $('[data-tab="'+go.dataset.go+'"]')?.click();
      if(go.dataset.focus) enterPage(go.dataset.focus);
      if(go.dataset.go==="tasks") {
        const task=$$("#task-list .task").find(n=>n.dataset.owner===umo);
        if(task) {
          task.open=true;
          if(go.dataset.at) $("details[data-log-umo]",task).open=true;
          task.scrollIntoView({block:"start"});
        }
      }
      if(go.dataset.go==="review"&&go.dataset.at) openReview(go.dataset.at);
      return;
    }
    const tab = ev.target.closest("[data-tab]");
    if (tab) {
      $("#page-title").textContent = tab.dataset.name;
      $("#tabs").style.setProperty("--selected", String($$(".tab").indexOf(tab)));
      const backToIndex=state.tab==="config"&&currentPage;
      if(history.state?.miniPage) history.replaceState({...history.state,miniPage:""},"");
      state.tab=tab.dataset.tab;
      $$(".tab").forEach(t=>{
        t.setAttribute("aria-current",t===tab?"page":"false");
        t.classList.toggle("active",t===tab);
      });
      $$(".view").forEach(v=>v.classList.toggle("hidden",v.dataset.view!==state.tab));
      $(".main").scrollTop=0;
      if(state.tab==="config") {
        showPage("",!!backToIndex);updateUpcoming();
      }
      if(state.tab==="tasks") renderTasks();
      if(state.tab==="review") {renderReviews();loadReview().catch(showErr);}
      if(state.tab==="habits") loadHabits().catch(showErr);
      if(state.tab==="overview") renderOverview();
      updateButtons();
      return;
    }

    const el = ev.target.closest("[data-act]");
    if (!el) return;
    const act = el.dataset.act;

    if (act === "rhythm-toggle") {
      const patch = {learn_rhythm:state.config?.custom_engine?.learn_rhythm===false};
      if (!confirm("此设置会影响所有聊天对象，确认保存吗？")) return;
      el.disabled = true;
      try {
        await api("POST","config/save",{patch:{custom_engine:patch}});
        await refreshAll();
        toast("已保存","ok");
      } catch(e) { showErr(e); } finally { el.disabled = false; }
      return;
    }
    if (act === "refresh") return refreshAll().catch(showErr);
    if (act === "review-open") return $('[data-tab="review"]').click();
    if (act === "review-refresh") return withBusy(el, loadReview).catch(showErr);
    if (act === "habits-open") return $('[data-tab="habits"]').click();
    if (act === "habits-refresh") return withBusy(el, loadHabits).catch(showErr);
    if (act === "reload-prob") return withBusy(el, () => loadProbability()).catch(showErr);
    if (act === "prob-resched") return probResched();
    if(act==="prob-save-all") return savePage(el);
    if (act === "preset-apply") return applyPreset(el.dataset.preset);
    if (act === "preview-reset") return resetPreview();
    if(act==="reload-plugin") return withBusy(el,doReload).catch(showErr);
    if (act === "quick") return quickAction(el.dataset.op, el.dataset.umo, el);
    if (act === "task") return taskAction(el.dataset.op, el.dataset.umo, el);
    if (act === "add-session") {
      const umo = $("#add-umo").value.trim();
      if (!umo) return toast("先填会话标识", "err");
      return withBusy(el, async () => {
        state.tasks = await api("POST", "tasks/action", { action: "add", umo });
        $("#add-umo").value = "";
        renderTasks(); renderSessionSelects(); renderOverview();
        toast("已添加", "ok");
      }).catch(showErr);
    }
    if(act==="config-reload") { saveMore.focus(); return discardPage(); }
    if(act==="config-save") return savePage(el);
    if(act==="config-save-reload") {
      saveMore.focus();
      return savePage($('[data-act="config-save"]'),true);
    }
    if (act === "overrides-save") return saveOverrides(el);
    if(act==="overrides-reset-one") {resetOneOverride(el.dataset.field);return changed("prompts");}
    if (act === "rule-add") {
      const list = $("#rules-list");
      const idx = $$(".rule").length;
      list.insertAdjacentHTML("beforeend", ruleRow({ name: "", label: "", ttl_minutes: 45, boost: 3, keywords: [], stop_keywords: [], hint: "" }, idx));
      return changed("rules");
    }
    if (act === "rule-del") {
      const row = el.closest(".rule");
      if (row) row.remove();
      return changed("rules");
    }
  });

  document.addEventListener("input", ev => {
    if (ev.target.closest("#appointments")) describeReminders();
  });
  document.addEventListener("change", (ev) => {
    const t = ev.target;
    if (t && t.dataset && (t.dataset.section || t.dataset.sync)) applyConditions();
    // 睡眠区：下拉/开关/失焦也补一次预览
    if (t && t.closest && SLEEP_CONTAINERS.some((sel) => t.closest(sel))
        && t.dataset && t.dataset.path) {
      scheduleSleepPreview();
    }
    // 兜底：输入框失焦 / 下拉选择 / 松开滑杆，也补一次预览
    if (t && t.closest && (t.closest("#prob-sched") || t.closest("#prob-weights"))
        && t.dataset && t.dataset.path && t.dataset.path !== "chart_ceiling_pct") {
      schedulePreview();
    }
  });

  $("#prob-umo").addEventListener("change", () => loadProbability().catch(showErr));
  $("#ov-umo").addEventListener("change", () => renderOverview());

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshStatus().catch(() => {});
  });

  // 任务页每 12 秒自己刷新一次：事件、排程时间都是后台在变，
  // 只渲染一次的话会一直停在打开页面那一刻的快照上。
  setInterval(async () => {
    if (document.hidden || saving || $("[data-busy='1']")) return;
    if(state.tab==="review"&&!$("#review-list").contains(document.activeElement)) return loadReview().catch(()=>{});
    if (state.tab === "overview" && !$("#today").contains(document.activeElement)) {
      try {
        const [status,tasks]=await Promise.all([api("GET","status"),api("GET","tasks"),loadDecisions(),loadReview()]);
        if (!saving && state.tab === "overview" && !$("#today").contains(document.activeElement)) {
          state.status = status; state.tasks = tasks; renderHeader(); renderOverview();
        }
      } catch (_) {}
      return;
    }
    if (state.tab !== "tasks") return;
    // 焦点在任务列表里（正在看判定、点按钮）时跳过这一轮，别把折叠区合上
    const list = $("#task-list");
    if (list && list.contains(document.activeElement)) return;
    try {
      const [tasks] = await Promise.all([api("GET", "tasks"), loadDecisions()]);
      state.tasks = tasks;
      renderTasks();
    } catch (_) { /* 断线/未登录时忽略，下一轮再试 */ }
  }, 12000);

  // ---------------------------------------------------------------- 启动
  async function boot() {
    // 官方页面：bridge SDK 在本脚本之后才注入，先等它挂上再握手。
    if (await waitBridge(2500)) {
      try {
        await Promise.race([
          BRIDGE.ready(),
          new Promise((r) => setTimeout(r, 1500)),
        ]);
      } catch (_) { /* 拿不到 context 不影响使用 */ }
    }
    try {
      await refreshAll();

    } catch (e) {
      if (e.code === "E_AUTH") { showLogin(); return; }
      showErr(e);
    }
    setInterval(() => { if (!document.hidden) refreshStatus().catch(() => {}); }, 8000);
  }

  boot();
})();
