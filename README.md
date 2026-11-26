# 「菌子哨兵」云南吃菌安全官

面向云南家庭与游客的野生菌**院前安全**工作台。它不做“认菌神器”，而是把从“这锅能不能下”到“不舒服怎么办、去哪家医院、带什么去”的院前 6 小时做成一个可执行的闭环：

- **餐前**：照片 / 描述 → 风险提醒，不确认就拦下，不给“可食”结论
- **餐后**：症状与时间线 → 红橙黄绿四级判定 → 立即就医 / 急诊 / 观察
- **执行**：行动卡、就医去向、七项就诊信息卡、留痕记录
- **底座**：本地规则引擎确定性输出，断网也能做高危判断；模型只负责理解与整理

## 目录

```
app/        可运行的工作台（FastAPI + 前端构建产物 + 菌种库）
source/     前端源码（React + Vite）
agent/      独立 Agent（终端版，Node.js）
demo/       家庭端单文件评审演示（浏览器直接打开）
Dockerfile  容器镜像
requirements.txt / requirements-lite.txt
```

## 本地运行

```bash
cd app
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 4173
# 打开 http://127.0.0.1:4173
```

Windows 也可以直接运行 `app/launch.py --open`。

## Docker

```bash
docker build -t mushroom-sentinel .
docker run --rm -p 7860:7860 mushroom-sentinel
# 打开 http://127.0.0.1:7860
```

## 部署到免费服务器（Hugging Face Spaces）

1. New → Space → SDK 选 **Docker** → Public → 创建
2. 上传本仓库全部文件（Dockerfile 在根目录）
3. 等构建完成，访问 `https://<用户名>-<space名>.hf.space`
4. 可选 Secrets：`DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL`、`VISION_API_KEY`、`VISION_BASE_URL`、`VISION_MODEL_NAME`
   不配置也能用本地规则、就诊卡与断网高危判断

Render 免费版（512MB）请把构建命令换成 `pip install -r requirements-lite.txt`，并设置环境变量 `SENTINEL_ALLOW_PUBLIC=1`。

## 配置

复制 `app/.env.example` 为 `.env`，填入模型与视觉服务配置。**不要提交 `.env`。**

## 安全边界

- 只输出“就医层级”和下一步动作，不输出诊断与用药
- 照片与描述无法确认菌种安全时，一律不给“可食”结论
- 演示使用模拟案例；真实紧急情况请联系 120

## 相关材料

演示视频、项目计划书与二维码见项目交付包。
