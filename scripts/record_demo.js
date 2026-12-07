// Enregistre la démo de 2 minutes (Playwright) contre une instance Garnison : GARNISON_URL, GARNISON_TOKEN.
// Montage : voir CHANGELOG / docs ; une scène par fichier demo/NN-*.webm.
const { chromium } = require("playwright");
const fs = require("fs");
const U = process.env.GARNISON_URL, TOKEN = process.env.GARNISON_TOKEN;
const H = { Authorization: "Bearer " + TOKEN, "Accept-Language": "en" };
const CAP = `(t) => { let d = document.getElementById("demo-cap"); if (!d) { d = document.createElement("div"); d.id = "demo-cap";
  d.style.cssText = "position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:99999;background:rgba(20,18,16,.88);color:#fff;font:600 22px/1.35 system-ui,sans-serif;padding:12px 22px;border-radius:10px;max-width:78%;text-align:center;box-shadow:0 6px 24px rgba(0,0,0,.25)";
  document.body.appendChild(d); } d.textContent = t; }`;
const CARD = (title, sub) => `<html><body style="margin:0;height:100vh;display:grid;place-items:center;background:#1d1b18;color:#f6f5f2;font-family:system-ui,sans-serif">
  <div style="text-align:center"><svg width="90" height="90" viewBox="0 0 32 32"><path d="M16 2 4 7v8c0 7.5 5.1 13.4 12 15 6.9-1.6 12-7.5 12-15V7z" fill="#c4614f"/><path d="M11 12h10v3H11zm2 3h6v8h-6z" fill="#fff" opacity=".85"/></svg>
  <h1 style="font-size:64px;margin:16px 0 8px">${title}</h1><p style="font-size:28px;color:#c9c2b6;margin:0">${sub}</p></div></body></html>`;
(async () => {
  const b = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const pre = await b.newContext(); const pp = await pre.newPage();
  await pp.goto(U + "/ui/"); await pp.fill("input[type=password]", TOKEN); await pp.click("button.primary"); await pp.waitForSelector(".side");
  const cookies = await pre.cookies(); await pre.close();
  const marks = {};
  const seg = async (name, fn) => {
    if (fs.existsSync(`demo/${name}.webm`)) { console.log("skip", name); return; }
    const ctx = await b.newContext({ viewport: { width: 1280, height: 760 }, locale: "en-GB", timezoneId: "Europe/Paris", colorScheme: "light",
      recordVideo: { dir: "demo", size: { width: 1280, height: 760 } } });
    await ctx.addCookies(cookies);
    await ctx.addInitScript(() => { localStorage.setItem("garnison-theme", "light"); localStorage.setItem("garnison-lang", "en"); });
    const p = await ctx.newPage(); const t0 = Date.now();
    const cap = (t) => p.evaluate(`(${CAP})(${JSON.stringify(t)})`);
    const m = []; const mark = (l) => m.push([l, (Date.now() - t0) / 1000]);
    await fn(p, cap, mark);
    const v = p.video(); await ctx.close(); fs.renameSync(await v.path(), `demo/${name}.webm`);
    marks[name] = m; console.log(name, JSON.stringify(m));
  };
  const go = async (p, path, sel) => { await p.goto(U + path); if (sel) await p.waitForSelector(sel); await p.waitForTimeout(600); };

  await seg("00-title", async (p) => { await p.setContent(CARD("Garnison", "The sovereign control plane for AI agents. No Kubernetes required.")); await p.waitForTimeout(4500); });
  await seg("01-overview", async (p, cap) => { await go(p, "/ui/", ".tiles"); await cap("One dashboard for every agent: cost, runs, approvals — live."); await p.waitForTimeout(6500); });
  await seg("02-install", async (p, cap, mark) => {
    await go(p, "/ui/catalogue", ".tpl"); await cap("A catalogue of ready-made agents, with guardrails already in place.");
    await p.waitForTimeout(2500);
    const card = p.locator(".tpl", { has: p.locator("h2", { hasText: "local summarizer" }) });
    await card.scrollIntoViewIfNeeded(); await cap("Install one in a click: a summarizer on a local model, no key, €0.");
    await card.locator("label", { hasText: "Ollama model" }).locator("input").pressSequentially("qwen2.5:3b", { delay: 45 });
    await card.locator("label", { hasText: "Ollama address" }).locator("input").pressSequentially("http://ollama:11434", { delay: 30 });
    await card.locator("button", { hasText: /^Install$/ }).click();
    await card.locator(".badge", { hasText: "installed" }).waitFor(); mark("installed"); await p.waitForTimeout(2500);
  });
  await seg("03-chat-local", async (p, cap, mark) => {
    await go(p, "/ui/agents/resumeur-local", "role=tab[name='Chat']"); await p.click("role=tab[name='Chat']"); await p.waitForTimeout(1500);
    await p.click("button:has-text('New conversation')");
    await p.waitForFunction(() => /^Conversation #/.test(document.querySelector(".chat-sessions button.on span")?.textContent || "") && !document.querySelector(".turn-meta"), null, { timeout: 15000 });
    await p.waitForTimeout(1000);
    await cap("Talk to it. Every message runs inside its container, under its rules.");
    await p.locator("textarea").pressSequentially("Summarize: Garnison runs every AI agent in its own container. Gateways hold the keys, enforce per-action permissions and daily budgets, and an append-only audit log records every call.", { delay: 8 });
    await p.locator("button.primary", { hasText: /^Send$/ }).click(); mark("sent");
    await p.locator("button", { hasText: "The agent is answering" }).waitFor({ timeout: 20000 });
    await p.locator("button", { hasText: "The agent is answering" }).waitFor({ state: "detached", timeout: 240000 });
    await p.waitForTimeout(800); mark("answered"); await cap("Answered by a local model on a laptop CPU. Cost: €0."); await p.waitForTimeout(3500);
  });
  await seg("04-agent", async (p, cap) => {
    await go(p, "/ui/agents/sentinelle", "text=Schedule"); await cap("Each agent gets a risk grade from A to F, computed from what it can really do.");
    await p.waitForTimeout(3500);
    await p.locator("h2", { hasText: "Schedule" }).scrollIntoViewIfNeeded(); await cap("Schedule it without writing cron — next runs in your time zone.");
    await p.waitForTimeout(3500);
    await p.locator("h2", { hasText: "Public status page" }).scrollIntoViewIfNeeded(); await cap("Publish it on a public status page — nothing sensitive leaks.");
    await p.waitForTimeout(3000);
  });
  await seg("05-approval", async (p, cap, mark) => {
    await go(p, "/ui/agents/messager", "role=tab[name='Chat']"); await p.click("role=tab[name='Chat']"); await p.waitForSelector("textarea");
    await p.waitForTimeout(1500);
    await p.click("button:has-text('New conversation')");
    try { await p.waitForFunction(() => /^Conversation #/.test(document.querySelector(".chat-sessions button.on span")?.textContent || "") && !document.querySelector(".turn-meta"), null, { timeout: 15000 }); }
    catch (e) { await p.screenshot({ path: "demo/fail-05b.png" }); throw e; }
    await p.waitForTimeout(1200);
    await cap("Sensitive actions wait for a human.");
    await p.locator("textarea").pressSequentially("Send admin this message, in English: \"Reminder: team sync at 2 pm.\" Use no other tool, and reply in English.", { delay: 15 });
    await p.locator("button.primary", { hasText: /^Send$/ }).click(); mark("sent");
    try { await p.locator("button", { hasText: /^Deny$/ }).waitFor({ timeout: 120000 }); }
    catch (e) { await p.screenshot({ path: "demo/fail-05.png" }); throw e; }
    mark("approval");
    await cap("The exact arguments, before anything goes out. Deny."); await p.waitForTimeout(2500);
    await p.locator("button", { hasText: /^Deny$/ }).click(); mark("denied");
    await p.locator("button", { hasText: "The agent is answering" }).waitFor({ state: "detached", timeout: 120000 });
    await p.waitForTimeout(800);
    await cap("Denied: the agent stops cleanly and says so."); await p.waitForTimeout(3500);
  });
  await seg("06-map", async (p, cap, mark) => {
    await go(p, "/ui/acces", ".graph"); await p.waitForTimeout(1500);
    await cap("Who can call what — read, write, with approval, denied.");
    await p.request.post(U + "/v1/agents/sentinelle/runs", { headers: H, data: { input: "Check Prometheus targets only, one line." } }); mark("run");
    await p.waitForTimeout(3000); await cap("Every tool call lights up the map, live."); await p.waitForTimeout(9000);
    await p.click("role=tab[name='3D']"); await p.waitForTimeout(1500); await cap("Or explore it in 3D."); await p.waitForTimeout(6000);
  });
  await seg("07-replay", async (p, cap) => {
    const runs = await (await p.request.get(U + "/v1/agents/messager/sessions", { headers: H })).json();
    const sid = (runs.items || runs)[0].id;
    await go(p, `/ui/rejouer/session/${sid}`, "button[aria-label='Speed']"); await cap("Replay any session step by step — and share it, secrets redacted.");
    await p.click("button[aria-label='Speed']"); await p.click("button[aria-label='Start']"); await p.click("button[aria-label='Play']");
    await p.waitForTimeout(6500);
  });
  await seg("08-bench", async (p, cap) => { await go(p, "/ui/bancs", ".card"); await p.mouse.wheel(0, 380); await cap("Benchmark models on the same task: the cheapest one that succeeds wins."); await p.waitForTimeout(6000); });
  await seg("09-audit", async (p, cap) => {
    await go(p, "/ui/audit", "table"); await cap("A hash-chained audit log: who did what, when, for how much.");
    await p.waitForTimeout(2500); await p.click("button:has-text('Verify the chain')"); await p.waitForTimeout(3500);
  });
  await seg("10-status", async (p, cap) => { await p.goto(U + "/status"); await p.waitForTimeout(500); await cap("A public status page, rendered in the visitor's language."); await p.waitForTimeout(5000); });
  await seg("11-themes", async (p, cap) => {
    await go(p, "/ui/", ".tiles"); await cap("English or French. Light, dark — or heraldic.");
    await p.waitForTimeout(1500); await p.selectOption(".theme-pick select >> nth=0", "garnison"); await p.waitForTimeout(3000);
    await p.selectOption(".theme-pick select >> nth=0", "dark"); await p.waitForTimeout(2500);
  });
  await seg("12-end", async (p) => { await p.setContent(CARD("Garnison 1.1", "Open source · AGPL-3.0 · one machine, two minutes to install")); await p.waitForTimeout(5000); });
  fs.writeFileSync("demo/marks.json", JSON.stringify(marks, null, 1));
  await b.close();
})();
