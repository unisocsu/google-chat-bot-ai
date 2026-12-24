const { chromium } = require("playwright");
const shareUrl = process.env.ACE_MUSIC_SHARE_URL;
if (!shareUrl) throw new Error("ACE_MUSIC_SHARE_URL is missing");

function safeUrl(raw) {
  try { const u = new URL(raw); return u.origin + u.pathname; }
  catch { return "[unparseable URL]"; }
}
function findMp3(value, found = []) {
  if (typeof value === "string") {
    const decoded = value.replace(/\\u0026/g, "&").replace(/\\\//g, "/");
    const match = decoded.match(/https:\/\/[^\s"'<>]+?\.mp3(?:\?[^\s"'<>]*)?/i);
    if (match) found.push(match[0]);
  } else if (Array.isArray(value)) {
    for (const item of value) findMp3(item, found);
  } else if (value && typeof value === "object") {
    for (const item of Object.values(value)) findMp3(item, found);
  }
  return found;
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1365, height: 900 } });
  const mp3Candidates = new Set();
  let songPlaySeen = false;

  page.on("request", request => {
    const u = new URL(request.url());
    if (u.hostname === "acemusic.ai" || u.hostname.endsWith(".r2.cloudflarestorage.com")) {
      console.log("REQUEST " + request.method() + " " + safeUrl(request.url()) + " resource=" + request.resourceType());
      if (u.pathname.toLowerCase().endsWith(".mp3")) mp3Candidates.add(request.url());
      if (u.pathname === "/song-play") songPlaySeen = true;
    }
  });
  page.on("response", async response => {
    const u = new URL(response.url());
    if (u.hostname !== "acemusic.ai" && !u.hostname.endsWith(".r2.cloudflarestorage.com")) return;
    console.log("RESPONSE " + response.status() + " " + safeUrl(response.url()) + " type=" + (response.headers()["content-type"] || "unknown"));
    const type = (response.headers()["content-type"] || "").toLowerCase();
    if (type.includes("json") && u.hostname === "acemusic.ai") {
      try {
        const data = await response.json();
        const urls = findMp3(data);
        for (const url of urls) mp3Candidates.add(url);
        const keys = data && typeof data === "object" && !Array.isArray(data) ? Object.keys(data) : [];
        console.log("JSON SHAPE " + safeUrl(response.url()) + " topLevelKeys=" + (keys.join(",") || "(not an object)"));
        if (urls.length) console.log("JSON CONTAINS MP3 URL: " + urls.length + " candidate(s); values suppressed");
      } catch {}
    }
  });
  page.on("pageerror", error => console.log("PAGE ERROR " + error.name + ": " + error.message.slice(0, 180)));

  try {
    const response = await page.goto(shareUrl, { waitUntil: "domcontentloaded", timeout: 45000 });
    console.log("PAGE STATUS " + (response ? response.status() : "no response"));
    await page.waitForTimeout(10000);

    const buttons = await page.locator("button").evaluateAll(nodes => nodes.slice(0, 40).map(node => ({
      text: (node.innerText || "").trim().slice(0, 80),
      aria: node.getAttribute("aria-label") || "",
      title: node.getAttribute("title") || "",
      disabled: node.disabled
    })));
    console.log("BUTTONS " + JSON.stringify(buttons));

    const playButton = page.locator("button").filter({ hasText: /play|listen|נגן|הפעל/i }).first();
    if (await playButton.count()) {
      try { await playButton.click({ timeout: 5000 }); console.log("PLAYER ACTION: clicked a play-labelled button"); }
      catch (error) { console.log("PLAYER ACTION: click failed (" + error.name + ")"); }
    } else {
      const ariaPlay = page.locator('button[aria-label*="play" i], button[title*="play" i]').first();
      if (await ariaPlay.count()) {
        try { await ariaPlay.click({ timeout: 5000 }); console.log("PLAYER ACTION: clicked an accessible play button"); }
        catch (error) { console.log("PLAYER ACTION: accessible click failed (" + error.name + ")"); }
      } else console.log("PLAYER ACTION: no identifiable play button");
    }

    await page.waitForTimeout(12000);
    console.log("SONG-PLAY ENDPOINT SEEN: " + (songPlaySeen ? "yes" : "no"));
    console.log("MP3 CANDIDATES: " + mp3Candidates.size);

    let verified = false;
    for (const candidate of mp3Candidates) {
      try {
        const u = new URL(candidate);
        if (u.protocol !== "https:" || !(u.hostname.endsWith(".r2.cloudflarestorage.com") || (u.hostname === "acemusic.ai" && u.pathname.startsWith("/data/"))) || !u.pathname.toLowerCase().endsWith(".mp3")) continue;
        const result = await fetch(candidate, { headers: { Range: "bytes=0-0" } });
        console.log("MP3 CHECK " + result.status + " " + safeUrl(candidate) + " content-type=" + (result.headers.get("content-type") || "unknown"));
        if (result.ok || result.status === 206) verified = true;
      } catch (error) {
        console.log("MP3 CHECK FAILED " + safeUrl(candidate) + " (" + error.name + ")");
      }
    }
    if (verified) console.log("BROWSER DIAGNOSTIC: PASS — a public-page playback request exposed a reachable ACE Music MP3.");
    else {
      console.log("BROWSER DIAGNOSTIC: INCOMPLETE — no reachable MP3 candidate was observed; inspect request/response paths above.");
      process.exitCode = 1;
    }
  } finally { await browser.close(); }
})().catch(error => {
  console.error("BROWSER DIAGNOSTIC: FAIL — " + error.name + ": " + error.message.slice(0, 240));
  process.exitCode = 1;
});
