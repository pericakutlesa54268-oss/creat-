"use strict";

const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { setGlobalProxyFromEnv } = require("node:http");

function config(env = process.env) {
  if (env.SENTINEL_BASE_URL || env.SENTINEL_MODEL) {
    if (!env.SENTINEL_BASE_URL || !env.SENTINEL_MODEL) throw new Error("请同时设置 SENTINEL_BASE_URL 和 SENTINEL_MODEL");
    return { base: env.SENTINEL_BASE_URL, model: env.SENTINEL_MODEL, key: env.SENTINEL_API_KEY };
  }
  const file = path.join(os.homedir(), ".openclaw", "openclaw.json");
  if (!fs.existsSync(file)) throw new Error("请配置模型，或用 --offline 启动");
  const raw = fs.readFileSync(file, "utf8").replace(/^\uFEFF/, "");
  let settings;
  try {
    settings = JSON.parse(raw);
  } catch {
    // PowerShell reads the JSON5-style config shipped on this Windows machine.
    const command = "$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.UTF8Encoding]::new(); $c=Get-Content -Raw -LiteralPath $env:SENTINEL_CLAW_CONFIG | ConvertFrom-Json; @{models=$c.models;agents=$c.agents} | ConvertTo-Json -Depth 30 -Compress";
    for (const shell of ["pwsh.exe", "powershell.exe"]) {
      try {
        const parsed = execFileSync(shell, ["-NoProfile", "-NonInteractive", "-Command", command], {
          env: { ...env, SENTINEL_CLAW_CONFIG: file }, encoding: "utf8", timeout: 5000, windowsHide: true,
          stdio: ["ignore", "pipe", "ignore"],
        });
        settings = JSON.parse(parsed);
        break;
      } catch {}
    }
    if (!settings) throw new Error("无法读取 OpenClaw 配置。请设置 SENTINEL_BASE_URL 和 SENTINEL_MODEL");
  }
  const preferred = settings.agents?.defaults?.model?.primary;
  const provider = settings.models?.providers?.[preferred?.split("/")[0]];
  if (!provider?.baseUrl || provider.api !== "openai-completions") throw new Error("未找到兼容的模型，请设置 SENTINEL_BASE_URL 和 SENTINEL_MODEL");
  const model = provider.models?.find(item => /^GLM-5\.3-Flash\s*\(/i.test(item.id))?.id ?? preferred.split("/").slice(1).join("/");
  const key = typeof provider.apiKey === "string" ? provider.apiKey.replace(/^\$\{([\w]+)\}$/, (_, name) => env[name] ?? "") : undefined;
  return { base: provider.baseUrl, model, key };
}

function modelClient(settings) {
  if (setGlobalProxyFromEnv && (process.env.HTTPS_PROXY || process.env.https_proxy)) setGlobalProxyFromEnv();
  const url = new URL(settings.base.replace(/\/$/, "") + "/chat/completions");
  if (url.username || url.password || !["https:", "http:"].includes(url.protocol)) throw new Error("模型接口地址无效");
  const isLocal = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (url.protocol === "http:" && !isLocal) throw new Error("远程模型接口需要 HTTPS");
  if (!settings.key && !isLocal) throw new Error("远程模型缺少 API 密钥");

  async function choose(messages, tool) {
    const headers = { "Content-Type": "application/json" };
    if (settings.key) headers.Authorization = "Bearer " + settings.key;
    const response = await fetch(url, {
      method: "POST",
      headers,
      redirect: "error",
      body: JSON.stringify({
        model: settings.model, messages, tools: [tool],
        tool_choice: "required", max_tokens: 450, temperature: 0, thinking: { type: "disabled" },
      }),
      signal: AbortSignal.timeout(18000),
    });
    if (!response.ok) throw new Error("模型接口 HTTP " + response.status);
    const calls = (await response.json()).choices?.[0]?.message?.tool_calls;
    if (!Array.isArray(calls) || calls.length !== 1 || calls[0].function?.name !== tool.function.name) {
      throw new Error("模型未返回允许的工具调用");
    }
    const args = JSON.parse(calls[0].function.arguments);
    if (!args || typeof args !== "object" || Array.isArray(args)) throw new Error("工具参数无效");
    return args;
  }

  return { choose, description: settings.model + " @ " + url.hostname, isLocal };
}

module.exports = { config, modelClient };
