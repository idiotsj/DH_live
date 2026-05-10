# Digital Human Tutor Realtime Page Guide

这个目录是当前项目的**主演示入口**。如果你只关心“怎么把 `Digital Human Tutor` 跑起来”，优先看这里。

## 入口文件

- `server_realtime.py`：当前推荐的实时服务入口
- `server.py`：保留的简易网页服务入口
- `static/DigitalHumanTutor.html`：当前主演示页面
- `static/DigitalHumanTutorDialog.html`：右侧对话区 iframe 页面
- `voiceapi/`：LLM、语音、运行时、会话、知识库等核心逻辑

## 当前页面能力

当前实时页已经支持：

- 数字人讲解席
- 文字 / 语音两种输入方式
- `GLM / OpenAI-compatible` 对话接入
- 本地优先、云可回退的 `ASR / TTS`
- 会话记忆与恢复
- 助教模式切换
- 课堂模式
- 教材上传与引用展示
- 运行状态、阻塞项、推荐动作可视化
- 左栏折叠式配置面板

## 启动方式

推荐在仓库根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check_realtime_runtime.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\start_realtime_demo.ps1
```

然后打开：

```text
http://localhost:8888/static/DigitalHumanTutor.html
```

如果你更习惯直接用 Python：

```bash
python web_demo/server_realtime.py --check
python web_demo/server_realtime.py
```

## 配置方式

当前版本提供两种常用配置方式：

### 1. 前端配置面板

在实时页面左栏的“连接与模型配置”里，可以直接设置：

- `GLM API Key / Base URL / Model`
- 兼容对话接口
- `GLM-TTS / 云 ASR / 云 TTS`
- 浏览器连接地址

保存后：

- 配置写入本机 `user_settings.json`
- 当前服务优先读取该文件
- 不修改系统级环境变量

### 2. 环境变量 / 脚本参数

仍然支持通过：

- `.env.example`
- `scripts/check_realtime_runtime.ps1`
- `scripts/start_realtime_demo.ps1`

来完成单机交付配置。

## 运行模式解释

页面会自动展示当前运行模式，常见情况包括：

- `完整语音`
- `语音讲解`
- `语音输入`
- `文本讲解`
- `文本问答`

当本地模型缺失、云回退未配置、或语音链路异常时，页面会给出：

- 原因
- 当前降级模式
- 推荐下一步动作

## 本地模型目录

默认本地语音模型目录结构：

```text
models/
├── sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20/
└── sherpa-onnx-vits-zh-ll/
```

如果本地模型不齐，也可以先使用：

- 文字模式
- 云 ASR / 云 TTS 回退
- mock 演示模式

## 知识库说明

当前知识库接口保留为：

- `POST /kb/upload`
- `GET /kb/list`
- `DELETE /kb/{doc_id}`
- `GET /kb/search`

支持的典型资料类型：

- `txt`
- `md`
- `pdf`（需相应依赖）

当前重点是“演示可解释、可上传、可引用”，不是完整后台系统。

## 调试与回归

建议在仓库根目录运行：

```bash
python -m pytest tests/test_realtime_runtime.py tests/test_realtime_api.py -q
```

如果前端改动较大，也建议额外检查：

```bash
node --check web_demo/static/js/dialog_realtime.js
```

## 引用说明

本目录的实时数字人页面是在原始 `DH_live` 渲染结构基础上继续改造得到，保留了部分原项目的页面组织与数字人资源装载方式。

主要引用与依赖：

- 原项目：[`kleinlee/DH_live`](https://github.com/kleinlee/DH_live)
- 语音引擎：[`k2-fsa/sherpa-onnx`](https://github.com/k2-fsa/sherpa-onnx)
- Web 后端：`FastAPI`
- OpenAI-compatible SDK：`openai`
