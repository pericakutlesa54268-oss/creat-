const photoWarning = "仅凭照片无法判断菌种、毒性或是否可食。来源或品种拿不准，先别吃。";

function drawLines(ctx, value, x, y, maxWidth, lineHeight) {
  let line = "";
  for (const character of value) {
    if (line && ctx.measureText(line + character).width > maxWidth) {
      ctx.fillText(line, x, y);
      y += lineHeight;
      line = "";
    }
    line += character;
  }
  if (line) ctx.fillText(line, x, y);
  return y + lineHeight;
}

export async function savePhotoRiskCard(url) {
  const photo = new Image();
  photo.src = url;
  await photo.decode();
  const canvas = document.createElement("canvas");
  canvas.width = 900;
  canvas.height = 1060;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("无法生成图片");

  const font = '"Microsoft YaHei", "PingFang SC", sans-serif';
  ctx.fillStyle = "#142d24";
  ctx.fillRect(0, 0, 900, 1060);
  ctx.fillStyle = "#b9d8c0";
  ctx.font = "600 26px " + font;
  ctx.fillText("菌子哨兵 · 照片记录", 56, 67);
  ctx.fillStyle = "#f5f4e7";
  ctx.font = "700 54px " + font;
  ctx.fillText("野生菌安全提示", 56, 141);

  const frame = { x: 56, y: 178, width: 788, height: 452 };
  ctx.fillStyle = "#203f34";
  ctx.fillRect(frame.x, frame.y, frame.width, frame.height);
  const scale = Math.min(frame.width / photo.naturalWidth, frame.height / photo.naturalHeight);
  const width = photo.naturalWidth * scale;
  const height = photo.naturalHeight * scale;
  ctx.drawImage(photo, frame.x + (frame.width - width) / 2, frame.y + (frame.height - height) / 2, width, height);

  ctx.fillStyle = "#f5f4e7";
  ctx.font = "700 35px " + font;
  ctx.fillText("照片记录 · 未作鉴定", 56, 695);
  ctx.font = "400 30px " + font;
  let next = drawLines(ctx, photoWarning, 56, 757, 788, 46);
  ctx.fillStyle = "#ffd5c7";
  ctx.font = "600 32px " + font;
  next = drawLines(ctx, "食用野生菌后出现不适，请立即就医。", 56, next + 28, 788, 47);
  ctx.fillStyle = "#b9d8c0";
  ctx.font = "400 24px " + font;
  ctx.fillText("安全依据：云南省卫生健康委员会防范野生菌中毒科普", 56, next + 22);

  const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
  if (!blob) throw new Error("无法生成图片");
  const download = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = download;
  link.download = "菌子哨兵-野生菌安全提示.png";
  link.click();
  setTimeout(() => URL.revokeObjectURL(download), 1000);
}

export { photoWarning };
