// Apply the saved palette before first paint. Only the browser stores appearance.
(() => {
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: dark)");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let choice, button, active;
  try { choice = localStorage.getItem("miniTheme"); } catch {}
  function apply(theme) {
    root.dataset.theme = theme;
    if (!button) return;
    button.setAttribute("aria-pressed", String(theme === "dark"));
    button.title = theme === "dark" ? "切换到日间模式" : "切换到夜间模式";
    button.setAttribute("aria-label",button.title);
  }
  apply(["light","dark"].includes(choice) ? choice : system.matches ? "dark" : "light");

  // Clockwise contours form a union, even where drops join the rising wave.
  const clamp = n => Math.min(1, Math.max(0, n));
  const smooth = n => clamp(n) ** 2 * (3 - 2 * clamp(n));
  const {sin, cos, round} = Math;
  function pour(t, x, y, w, h) {
    const paths = [];
    const scale = Math.min(1.4, Math.max(.72, w / 900));
    function drop(a, b, r, v = r) {
      r = round(r); v = round(v);
      if (r < 1 || v < 1) return;
      const arc = "a"+r+" "+v+" 0 1 1 ";
      paths.push("M"+round(a-r)+" "+round(b)+arc+(2*r)+" 0"+arc+(-2*r)+" 0Z");
    }
    const level = smooth((t-.245)/.74);
    const surface = h + 9 - (h + 32) * level;
    const width = scale * (9 + 5 * sin(t*4));
    const stream = z => x + scale*(sin(z*10-t*13)*3 + sin(z*17-t*8)*2)*z;
    // Keep the jet connected until the water reaches the switch.
    const top = smooth((t-.955)/.045);
    const foot = clamp(t/.26) ** 1.75;
    if (top < foot) {
      const left = [], right = [];
      for (let i=0; i<=36; i++) {
        const z = top + (foot-top)*i/36;
        const cy = round(y + z*(h-y));
        const radius = width*(1-.45*z+.13*sin(z*19-t*31))*(1-smooth((t-.90)/.08));
        left.push(round(stream(z)-radius)+" "+cy);
        right.push(round(stream(z)+radius)+" "+cy);
      }
      paths.push("M"+right.join("L")+"L"+left.reverse().join("L")+"Z");
      drop(stream(foot),y+foot*(h-y),width*1.17,width*1.6);
      if (top === 0) drop(x,y,width*1.16);
      for (let i=0;i<5;i++) {
        const z = ((t*2.8 + i*.21)%1)**1.6;
        if (z>top && z<foot) drop(stream(z)+(i%2?-1:1)*(18+i*2)*scale,y+z*(h-y),scale*(2+i%3),scale*(4+i));
      }
    }
    if (t>.25) {
      const side = Math.max(x,w-x)*smooth((t-.25)/.21)+5;
      const start = Math.max(-4,x-side), end = Math.min(w+4,x+side);
      const pts = [];
      for (let i=0;i<=94;i++) {
        const a = start+(end-start)*i/94;
        const d = Math.abs(a-x);
        const impact = 32*Math.exp(-d*d/3200)*(1-smooth((t-.28)/.37));
        const ripple = sin(d*.038-t*27)*8*Math.exp(-d/240);
        const wave = sin(a*.014+t*15)*14 + cos(a*.022-t*18)*7 + ripple;
        pts.push(round(a)+" "+round(surface - (wave*scale+impact)*(1-smooth((t-.85)/.13))));
      }
      paths.push("M"+pts.join("L")+"V"+(h+5)+"H"+round(start)+"Z");
      for (let i=0;i<17;i++) {
        const u = (t-.25-i%4*.009)/(.16+(i%5)*.028);
        if (u<=0 || u>=1) continue;
        const dx = (i%2 ? -1 : 1)*scale*(46+((i*47)%165))*u;
        drop(x+dx,h-4*u*(1-u)*(43+(i*31)%110)*scale,(3+i%5)*sin(u*3.14)*scale);
      }
    }
    return 'path("'+(paths.join("") || "M0 0Z")+'")';
  }
  function stop() {
    if (!active) return;
    const {frame, transition, theme} = active;
    active = null;
    cancelAnimationFrame(frame);
    transition.skipTransition();
    apply(theme);
    delete root.dataset.pouring;
    root.style.removeProperty("--pour");
  }
  function toggle() {
    stop();
    const theme = root.dataset.theme === "dark" ? "light" : "dark";
    choice = theme;
    try { localStorage.setItem("miniTheme", theme); } catch {}
    if (!document.startViewTransition || reduced.matches || document.hidden ||
        !CSS.supports("clip-path",'path("M0 0L1 1Z")')) return apply(theme);
    const rect = button.getBoundingClientRect();
    const args = [rect.x+rect.width/2, rect.y+rect.height/2, innerWidth, innerHeight];
    const duration = 2000;
    root.style.setProperty("--pour-duration", duration + "ms");
    root.dataset.pouring = "1";
    const job = {theme};
    try {
      job.transition = document.startViewTransition(() => { if (active === job) apply(theme); });
    } catch {
      delete root.dataset.pouring;
      return apply(theme);
    }
    active = job;
    job.transition.ready.then(() => {
      if (active !== job) return;
      const start = performance.now();
      function step(now) {
        if (active !== job) return;
        const t = clamp((now-start)/duration);
        root.style.setProperty("--pour", pour(t, ...args));
        if (t<1) job.frame = requestAnimationFrame(step);
        else stop();
      }
      step(start);
    }).catch(() => { if (active === job) stop(); });
    job.transition.finished.finally(() => { if (active === job) stop(); });
  }
  document.addEventListener("DOMContentLoaded", () => {
    button = document.querySelector("#theme");
    if (!button) return;
    apply(root.dataset.theme);
    button.addEventListener("click", toggle);
    for (const name of ["resize","pagehide","visibilitychange"]) {
      window.addEventListener(name,stop,{capture:true, passive:true});
    }
    reduced.addEventListener?.("change",stop);
    system.addEventListener?.("change",()=>{ if (!choice) apply(system.matches ? "dark" : "light"); });
  });
})();
