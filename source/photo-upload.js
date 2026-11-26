const MAX_UPLOAD_BYTES = 768 * 1024;

function asJpeg(canvas) {
  return new Promise((resolve, reject) => {
    canvas.toBlob(blob => {
      if (blob?.type === "image/jpeg") resolve(blob);
      else reject(new Error("浏览器无法压缩成 JPEG，请换一张照片。"));
    }, "image/jpeg", 0.8);
  });
}

function asBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    const prefix = "data:image/jpeg;base64,";
    reader.onload = () => {
      const data = reader.result;
      if (typeof data === "string" && data.startsWith(prefix)) resolve(data.slice(prefix.length));
      else reject(new Error("无法读取压缩后的照片。"));
    };
    reader.onerror = () => reject(new Error("无法读取压缩后的照片。"));
    reader.readAsDataURL(blob);
  });
}

export async function compressPhoto(image) {
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d");
  if (!context) throw new Error("当前浏览器无法压缩图片。");
  for (const edge of [1280, 960, 720]) {
    const scale = Math.min(1, edge / Math.max(image.naturalWidth, image.naturalHeight));
    canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
    context.fillStyle = "#fff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const jpeg = await asJpeg(canvas);
    if (jpeg.size <= MAX_UPLOAD_BYTES) {
      return { mime_type: "image/jpeg", base64: await asBase64(jpeg) };
    }
  }
  throw new Error("压缩后的照片仍然太大，请换一张。");
}
