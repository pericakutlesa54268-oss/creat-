"use strict";

const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline/promises");
const { parseArgs } = require("node:util");
const { config, modelClient } = require("./model.cjs");
const { createAgent } = require("./runtime.cjs");

function readPhoto(file) {
  const absolute = path.resolve(file);
  const stat = fs.statSync(absolute);
  if (!stat.isFile() || stat.size === 0 || stat.size > 8 * 1024 * 1024) throw new Error("照片须为 8 MB 以内的普通文件");
  const buffer = fs.readFileSync(absolute);
  let mime;
  if (buffer.subarray(0, 3).equals(Buffer.from([0xff, 0xd8, 0xff]))) mime = "image/jpeg";
  if (buffer.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]))) mime = "image/png";
  if (buffer.toString("ascii", 0, 4) === "RIFF" && buffer.toString("ascii", 8, 12) === "WEBP") mime = "image/webp";
  if (!mime) throw new Error("照片格式须为 JPG、PNG 或 WebP");
  return { path: absolute, dataUrl: "data:" + mime + ";base64," + buffer.toString("base64") };
}

function render(event) {
  if (event.type === "action") {
    const { result } = event;
    console.log("\n" + (event.demo ? "【模拟案例】" : "") + result.title);
    console.log(result.body);
    if (result.observation) console.log(result.observation);
    if (result.emergency) console.log(event.demo ? "120 急救入口（模拟，未拨号）" : "急救电话 120，请在手机上拨打。");
    console.log("依据 " + result.source);
  } else if (event.type === "draft" || event.type === "visit") {
    const card = event.draft ?? event.card;
    console.log("\n" + (event.demo ? "【模拟案例】" : "") + (event.type === "draft" ? "就诊卡草稿\n" : "已生成就诊卡\n") + card.text);
    if (event.photoPath) console.log("本机照片 " + event.photoPath);
    if (event.type === "draft") console.log("核对后回复「确认」。更正时可输入「字段名：内容」。");
  } else console.log(event.text);
}

async function main() {
  const { values } = parseArgs({ options: {
    offline: { type: "boolean" },
    vision: { type: "boolean" },
    trace: { type: "boolean" },
    demo: { type: "boolean" },
    help: { type: "boolean" },
  } });
  if (values.help) {
    console.log("菌子哨兵 Agent\n用法 node cli.cjs [--demo] [--trace] [--offline] [--vision]\n聊天指令 /photo 文件路径、/new、/exit");
    return;
  }
  let model;
  if (!values.offline) {
    try {
      model = modelClient(config());
    } catch (error) {
      console.log("模型未启用。", error.message);
    }
  }
  const runtime = createAgent(model, { vision: values.vision });
  console.log("菌子哨兵 Agent · 云南家庭野生菌安全");
  console.log(model ? "推理模型 " + model.description : "运行模式 本地规则");
  if (model && !model.isLocal) {
    console.log("自由输入会交给配置的模型服务。请用模拟信息，或用 --offline 在本地处理。");
    if (values.vision) console.log("已开启餐前视觉输入。所附餐前照片可能发给配置的模型服务。");
  }
  async function run(input, photo) {
    const trace = await runtime.turn(input, { photo, emit: render });
    if (values.trace || values.demo) {
      for (const entry of trace) console.log("[工具] " + entry.tool + " " + entry.via + (entry.code ? " → " + entry.code : "") + (entry.reason ? " · " + entry.reason : ""));
    }
  }
  if (values.demo) {
    for (const input of [
      "模拟案例。市场买的野生菌，来源不清楚，还没吃，能吃吗？",
      "模拟案例。今天 13:00 吃了家里炒的野生菌。16:30 恶心、腹痛，现在好一点了。",
      "两个人一起吃，只有我不适，留了一份剩样。请整理就诊卡。",
      "确认",
    ]) {
      console.log("\n你 > " + input);
      await run(input);
    }
    return;
  }
  console.log("直接用中文描述情况。/photo 添加照片，/new 开始新案例，/exit 退出。");
  const rl = readline.createInterface({ input: process.stdin, output: process.stdout, terminal: Boolean(process.stdin.isTTY) });
  let photo;
  rl.setPrompt("你 > ");
  if (process.stdin.isTTY) rl.prompt();
  try {
    for await (const line of rl) {
      const input = line.trim();
      if (input === "/exit") break;
      if (input === "/new") {
        runtime.reset();
        photo = undefined;
        console.log("已开始新案例。");
      } else if (input.startsWith("/photo ")) {
        try {
          photo = readPhoto(input.slice(7).trim().replace(/^"(.*)"$/, "$1"));
          console.log("已附上照片，请描述情况。");
        } catch {
          console.log("读取照片失败。请检查路径，并使用 8 MB 以内的 JPG、PNG 或 WebP。");
        }
      } else if (input) {
        try {
          await run(input, photo);
          photo = undefined;
        } catch (error) {
          console.log(error.message);
        }
      }
      if (process.stdin.isTTY) rl.prompt();
    }
  } finally {
    rl.close();
  }
}

main().catch((error) => { console.error(error.message); process.exitCode = 1; });
