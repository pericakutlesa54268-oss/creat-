export async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: options.body ? { "Content-Type": "application/json" } : {},
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || "本机服务暂不可用，请重试。");
  }
  return response;
}

export async function streamTurn(turn, onEvent, signal) {
  const response = await request("/api/turn", {
    method: "POST",
    body: JSON.stringify(turn),
    signal,
  });
  if (!response.body || !response.headers.get("content-type")?.includes("text/event-stream")) {
    throw new Error("无法接收对话流。");
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  let event = "";
  let data = [];
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      const lines = (pending + value).split("\n");
      pending = lines.pop();
      for (let line of lines) {
        if (line.endsWith("\r")) line = line.slice(0, -1);
        if (line.startsWith("event:")) event = line.slice(6).trimStart();
        if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
        if (!line) {
          if (event && data.length) {
            if (event === "done") return;
            onEvent(event, JSON.parse(data.join("\n")));
          }
          event = "";
          data = [];
        }
      }
    }
    throw new Error("对话连接中断，已收到的行动卡仍可查看。");
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

export const latestCardKey = "sentinel.latest-card";
export const cardPath = id => "/api/visit-draft/" + encodeURIComponent(id);
