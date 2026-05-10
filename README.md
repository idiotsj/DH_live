<div align="center">
  <img src="preview/web.jpg" width="240" alt="Digital Human Tutor Preview" />

# Digital Human Tutor

基于 `DH_live` 持续改造的单机实时 `Digital Human Tutor` 系统  
面向 `Windows CPU` 演示、试点和比赛展示

[中文版](README.md) | [English](README_en.md)
</div>

## 项目简介

这是一个以“**能真实演示、能单机运行、能持续迭代**”为目标的 `Digital Human Tutor` 项目。当前版本保留了数字人渲染和 iframe 页面结构，在此基础上补齐了：

- `GLM / OpenAI-compatible` 对话接入
- `mock / provider / fallback` 三种 LLM 运行模式
- 本地优先、云可回退的 `ASR / TTS`
- 多轮会话记忆、角色模式、课堂模式
- 教材上传、基础检索与引用展示
- 运行检查、健康检查、日志与延迟指标
- 前端折叠式配置面板，可直接修改模型和接口配置

当前项目最适合的使用方式是：

- 本机 `localhost` 演示
- Windows 单机试点交付
- 比赛作品展示
- 后续作为重构版正式产品的原型基线

## 当前效果

当前可展示的完整闭环包括：

- 文字提问 -> LLM 流式回答 -> TTS 播报 -> 数字人口型联动
- 语音提问 -> ASR -> LLM -> TTS -> 数字人讲解
- 会话记忆与清空上下文
- 助教模式切换：`通用 / 数学 / 英语 / 编程`
- 教材增强开关、资料上传与引用来源
- 运行状态解释：本地全链路、云回退、静音播报、文字模式

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

如果你准备使用教材上传里的 `pdf` 能力，也请确保已经安装相应依赖。

### 2. 启动前检查

推荐先运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check_realtime_runtime.ps1
```

它会检查：

- 本地模型目录
- LLM 配置
- 云 ASR / TTS 回退
- 当前可进入的运行模式
- 阻塞项与建议操作

### 3. 启动实时演示

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_realtime_demo.ps1
```

打开：

```text
http://localhost:8888/static/DigitalHumanTutor.html
```

## 前端配置方式

当前版本已经支持**在前端左栏直接改配置**，不必手改 JS。

在页面左栏的“连接与模型配置”中，可以直接设置：

- `GLM API Key / Base URL / Model`
- 兼容 `OpenAI-compatible` 对话接口
- `GLM-TTS / 云 ASR / 云 TTS`
- 浏览器连接地址 `PUBLIC_BASE_URL / DIALOG_API_URL / ASR_WS_URL`

保存后：

- 配置会写入本机 `user_settings.json`
- 当前服务会优先读取这份配置
- 不会修改系统级环境变量
- 运行状态区会立即刷新

## 推荐演示路线

建议录视频或现场演示时按这个顺序：

1. 打开页面，展示数字人主界面和运行状态
2. 用数学模式提一个问题
3. 追问“我刚才问了什么”展示记忆
4. 切到英语或编程模式展示风格变化
5. 上传一份教材，打开教材增强再问一次
6. 如果本地语音不可用，展示页面如何自动解释并回退到文字模式

## 目录说明

```text
DH_live/
├── app.py
├── scripts/                    # 安装、检查、启动、打包脚本
├── docs/                       # 试点安装、运行、验收文档
├── web_demo/
│   ├── server.py               # 原始简易网页服务
│   ├── server_realtime.py      # 当前主实时入口
│   ├── static/                 # 页面、样式、脚本、数字人资源
│   ├── voiceapi/               # llm / speech / runtime / session / kb
│   └── README.md               # 实时页面与运行说明
├── tests/                      # 接口与运行时回归测试
├── .env.example                # 单机配置模板
└── README.md
```

## 运行模式说明

系统会根据当前依赖与配置自动进入以下模式之一：

- `完整语音`：本地 ASR + 本地 TTS 均可用
- `语音讲解`：部分链路使用云回退
- `语音输入`：仅 ASR 可用，回答以文字为主
- `文本讲解`：仅 TTS 可用，建议文字提问
- `文本问答`：语音链路不可用时的安全降级模式

## 试点交付相关文档

`docs/` 目录已整理好单机试点所需材料：

- `docs/realtime_trial_install.md`
- `docs/realtime_trial_runtime.md`
- `docs/realtime_trial_acceptance.md`
- `docs/competition_submission.md`

## 开发与回归

常用检查命令：

```bash
python -m pytest tests/test_realtime_runtime.py tests/test_realtime_api.py -q
python web_demo/server_realtime.py --check
```

## 引用与说明

本仓库是在原始开源项目 `DH_live` 基础上继续改造和工程化推进的版本，仓库内保留了原项目的部分渲染结构、资源组织方式和相关实现思路。

引用与致谢：

- 原项目：[`kleinlee/DH_live`](https://github.com/kleinlee/DH_live)
- 语音能力依赖：[`k2-fsa/sherpa-onnx`](https://github.com/k2-fsa/sherpa-onnx)
- Web 服务与接口：`FastAPI`
- OpenAI-compatible SDK：`openai`

如果你计划继续对外分发、商用或二次发布，请自行核对上述项目及其依赖的许可证、素材授权和使用边界。

## License

本仓库当前沿用 `MIT License`。  
第三方组件、模型、素材与上游项目请分别遵守其各自许可证与使用说明。
