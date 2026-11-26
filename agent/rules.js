(function (root, factory) {
  const rules = factory();
  if (typeof module === "object" && module.exports) module.exports = rules;
  else root.Sentinel = rules;
})(globalThis, function () {
  "use strict";

  const version = "1.0.0";
  const sources = Object.freeze({
    notice: "http://ynswsjkw.yn.gov.cn/html/2026/gongshigonggao_0515/4024918.html".replace("http:", "https:"),
    cdc: "https://ynsjkj.yn.gov.cn/html/2026/jikongkepu_0716/2555.html",
    firstAid: "https://ynswsjkw.yn.gov.cn/html/2026/xuanchuankejiao_0522/4024967.html",
  });

  const policy = Object.freeze({
    seek_care: { title: "立即就医", body: "吃过野生菌后出现不适，应立即就医。即使症状已经缓解，也不要耽搁。", reason: "食用后出现过不适", emergency: true, source: "notice" },
    urgent_help: { title: "立即拨打 120 或就医", body: "若怀疑误食有毒野生菌，请立即联系急救或就医，并告知进食情况。", reason: "已食用且怀疑误食有毒野生菌", emergency: true, source: "cdc" },
    clarify: { title: "先确认有没有出现过不适", body: "如果吃过野生菌后出现不适，请立即就医。即使现在好转，也应就医。怀疑误食有毒野生菌时，立即联系急救或就医。", reason: "症状或暴露情况尚待确认", emergency: true, source: "notice" },
    general: { title: "停止食用，保留剩样", body: "如出现过不适，请立即就医。怀疑误食有毒野生菌时，立即联系急救或就医。", reason: "用户当前未报告症状", emergency: true, source: "notice" },
    withhold: { title: "不要食用这批无法确认的野生菌", body: "请停止处理这批无法确认的野生菌。单凭照片无法确认食用安全。", reason: "无法确认来源或菌种", emergency: false, source: "notice" },
  });

  const symptoms = new Set(["yes", "no", "unknown"]);
  const observations = Object.freeze({
    mixed: "画面中菌体外观不一致，可能混有不同菌类",
    unclear: "照片信息不足，无法辨别",
    non_mushroom: "照片中未能确认有野生菌",
    insufficient: "照片未提供足够的判别信息",
    unavailable: "当前无法分析照片",
  });

  function cleanText(value, max = 200) {
    return typeof value === "string"
      ? value.replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, " ").trim().slice(0, max)
      : "";
  }

  function decide(input = {}) {
    const before = input.stage === "before";
    const photo = Object.hasOwn(observations, input.observation) ? input.observation : null;
    const status = symptoms.has(input.symptoms) ? input.symptoms : "unknown";
    let code;
    if (input.stage === "after" || input.ate === true) {
      if (status === "yes" || input.hadSymptoms === true) code = "seek_care";
      else if (input.suspectedPoison === true) code = "urgent_help";
      else code = status === "no" ? "general" : "clarify";
    } else {
      code = before ? "withhold" : "clarify";
    }
    const { source, ...action } = policy[code];
    return {
      ...action,
      code,
      version,
      source: sources[source],
      observation: code === "withhold" && photo ? observations[photo] : null,
    };
  }

  const fields = Object.freeze([
    ["eatenAt", "进食时间"],
    ["food", "食用情况"],
    ["symptomText", "出现过的症状"],
    ["symptomAt", "症状开始时间"],
    ["course", "症状变化"],
    ["people", "同餐情况"],
    ["sample", "剩样情况"],
  ]);

  function makeCard(input = {}) {
    const values = fields.map(([key, label]) => ({ key, label, value: cleanText(input[key]) || "未提供" }));
    const attached = input.hasPhoto === true;
    return {
      values,
      hasPhoto: attached,
      text: ["野生菌就诊信息", "信息由用户提供，请医护人员核实。", ...values.map(({ label, value }) => `${label}：${value}`), attached ? "照片：请同时出示本机照片" : "照片：未提供"].join("\n"),
    };
  }

  // Only the positive demo sentence is filled from known scenario data.
  // Free-form in MobileClaw is extracted by the model and confirmed by the user.
  const demoFacts = Object.freeze({
    eatenAt: "今天 13:00",
    food: "家里炒的野生菌，品种不明",
    symptomText: "恶心、腹痛",
    symptomAt: "今天 16:30",
    course: "曾出现不适，后来感觉好转",
    people: "2 人同餐，1 人不适",
    sample: "还留有一份剩样",
  });

  return { version, decide, makeCard, fields, demoFacts };
});
