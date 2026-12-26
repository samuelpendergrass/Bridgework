// Bridgework's add-on for the Claude desktop app. Claude starts this file and talks to it over standard input and
// output, one JSON message a line (the Model Context Protocol). It has no logic of its own: the list of actions comes
// from Bridgework (tools.json is a copy for when Bridgework isn't open), and each call is passed to the Bridgework
// running on this computer.
"use strict";
const http = require("http"), readline = require("readline");
const PORT = Number(process.env.BRIDGEWORK_PORT) || 8760;
const VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
const COPY = require("./tools.json");

function ask(method, path, body, wait) {
  return new Promise((ok, no) => {
    const data = body === undefined ? null : Buffer.from(JSON.stringify(body));
    const req = http.request({ host: "127.0.0.1", port: PORT, method, path, timeout: wait,
      headers: data ? { "Content-Type": "application/json", "Content-Length": data.length } : {} }, res => {
      const got = [];
      res.on("data", d => got.push(d));
      res.on("error", no);
      res.on("end", () => {
        let out = null;
        try { out = JSON.parse(Buffer.concat(got).toString("utf8")); } catch (e) { /* not Bridgework, or an error page */ }
        ok({ status: res.statusCode, body: out });
      });
    });
    req.on("timeout", () => req.destroy(Object.assign(new Error("timed out"), { code: "SLOW" })));
    req.on("error", no);
    req.end(data);
  });
}

async function listing() {
  try {
    const r = await ask("GET", "/api/actions", undefined, 1500);
    if (r.status === 200 && r.body && Array.isArray(r.body.tools)) return r.body;
  } catch (e) { /* not open: the copy will do */ }
  return COPY;
}

async function call(params) {
  const say = (text, bad) => ({ content: [{ type: "text", text }], ...(bad ? { isError: true } : {}) });
  try {
    const r = await ask("POST", "/api/actions/" + encodeURIComponent(String(params.name)), params.arguments || {}, 180000);
    if (r.status === 200 && r.body) return say(JSON.stringify(r.body, null, 1));
    if (r.status === 404 || !r.body) return say("The Bridgework that's open doesn't have these actions. It needs a newer version.", true);
    return say(r.body.error || "Bridgework answered with an error (" + r.status + ").", true);
  } catch (e) {
    return say(e.code === "SLOW" ? "Bridgework took too long to answer. Check in Bridgework whether it was done before trying again."
      : "Bridgework isn't open on this computer. Open it, then ask again.", true);
  }
}

async function answer(m) {
  const p = m.params || {};
  if (m.method === "initialize") return { protocolVersion: VERSIONS.includes(p.protocolVersion) ? p.protocolVersion : VERSIONS[0],
    capabilities: { tools: {} }, serverInfo: { name: "bridgework", title: "Bridgework", version: require("./manifest.json").version },
    instructions: (await listing()).instructions };
  if (m.method === "ping") return {};
  if (m.method === "tools/list") return { tools: (await listing()).tools };
  if (m.method === "tools/call") return call(p);
  throw Object.assign(new Error("Unknown method " + m.method), { code: -32601 });
}

const send = m => process.stdout.write(JSON.stringify({ jsonrpc: "2.0", ...m }) + "\n");
readline.createInterface({ input: process.stdin }).on("line", async line => {
  if (!line.trim()) return;
  let m;
  try { m = JSON.parse(line); } catch (e) { return send({ id: null, error: { code: -32700, message: "That isn't JSON" } }); }
  if (!m || m.id === undefined || !m.method) return;         // a notification, or an answer: nothing to say back
  try { send({ id: m.id, result: await answer(m) }); }
  catch (e) { send({ id: m.id, error: { code: e.code === -32601 ? e.code : -32603, message: e.message } }); }
});
