# DH_Live_mini 部署说明

> [!NOTE]
> 本项目专注于在最小硬件资源（无GPU、普通2核4G CPU）环境下实现低延迟的数字人服务部署。

## 服务组件分布

| 组件   | 部署位置     |
|--------|------------|
| VAD    | Web本地     |
| ASR    | 服务器本地   |
| LLM    | 云端服务     |
| TTS    | 服务器本地   |
| 数字人  | Web本地     |

![deepseek_mermaid_20250428_94e921](https://github.com/user-attachments/assets/505a1602-86c8-4b80-b692-9f6c9dcb19ac)

## 目录结构

本项目目录结构如下：
```bash
项目根目录/
├── models/                  # 本地TTS及ASR模型
│   ├── sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20/  # ASR
│   ├── sherpa-onnx-vits-zh-ll/  # TTS                              
├── static/                  # 静态资源文件夹
│   ├── assets/              # 人物形象资源文件夹
│   ├── assets2/             # 人物2形象资源文件夹
│   ├── common/              # 公共资源文件夹
│   ├── css/                 # CSS样式文件夹
│   ├── js/                  # JavaScript脚本文件夹
│   ├── DHLiveMini.wasm      # AI推理组件
│   ├── dialog.html          # MiniLive.html包含的纯对话iframe页面
│   ├── dialog_RealTime.html # MiniLive_RealTime.html包含的纯对话iframe页面
│   └── MiniLive.html        # 数字人视频流主页面（简单demo）
│   └── MiniLive_RealTime.html # 数字人视频流主页面（实时语音对话页面，推荐！）
├── voiceapi/                # asr、llm、tts具体设置
└── server.py                # 启动网页服务的Python程序
└── server_realtime.py       # 启动实时语音对话网页服务的Python程序
```
### 运行项目
推荐先做一次运行检查，再启动实时语音服务。

如果是第一次在 Windows 单机上安装，建议先创建专用虚拟环境并完成依赖检查：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_realtime_runtime.ps1
```

```powershell
# 切换到 DH_live 根目录后执行
powershell -ExecutionPolicy Bypass -File .\scripts\check_realtime_runtime.ps1
```

如果检查结果没有阻塞项，或者你接受当前降级模式，就可以直接启动：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_realtime_demo.ps1
```

打开浏览器访问 http://localhost:8888/static/MiniLive_RealTime.html

如果你希望显式读取一份 `.env` 配置文件，可以直接这样运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check_realtime_runtime.ps1 -EnvFile .\.env.example
powershell -ExecutionPolicy Bypass -File .\scripts\start_realtime_demo.ps1 -EnvFile .\.env.example
```

如果要导出给试点机器安装的交付目录或压缩包，可以运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\package_realtime_bundle.ps1 -DestinationRoot .\dist
```

试点文档请直接查看：

- `docs/realtime_trial_install.md`
- `docs/realtime_trial_runtime.md`
- `docs/realtime_trial_acceptance.md`

如果你更习惯直接用 Python，也可以运行：

```bash
python web_demo/server_realtime.py --check
python web_demo/server_realtime.py
```


如果只是需要简单演示服务：
```bash
# 切换到DH_live根目录下
python web_demo/server.py
```
打开浏览器，访问 http://localhost:8888/static/MiniLive.html

## 配置说明

### 1. 环境变量

实时对话服务现在优先读取环境变量，建议直接参考仓库根目录下的 `.env.example`：

- `DEMO_LLM_MODE=auto|mock|provider`
- `ZHIPU_API_KEY / ZHIPU_BASE_URL / ZHIPU_MODEL`
- `MODELS_ROOT`
- `ASR_BACKEND=auto|local|cloud|disabled`
- `TTS_BACKEND=auto|local|cloud|disabled`
- `CLOUD_ASR_URL / CLOUD_TTS_URL`
- `DB_PATH / RUNTIME_LOG_DIR`

页面默认使用当前站点同源地址，不需要再手工修改 `dialog_realtime.js` 里的接口 URL。

### 2. 运行检查

`python web_demo/server_realtime.py --check` 或 `scripts/check_realtime_runtime.ps1` 会输出一份 JSON 检查报告，重点看这些字段：

- `runtime_mode`：当前是 `本地全链路 / 本地静音 / 云语音 / 文字演示`
- `models_root`：本地模型根目录
- `asr_model_present / tts_model_present`：本地模型是否完整
- `cloud_asr_configured / cloud_tts_configured`：云回退是否已配置
- `blocking_issues`：当前阻塞项
- `recommended_actions`：下一步该补什么

### 3. 模拟对话服务

server.py 提供了一个模拟对话服务的示例。它接收JSON格式的输入，并流式返回JSON格式的响应。示例代码如下：

输入 JSON：
```bash
{
    "prompt": "用户输入的对话内容"
}
```
输出 JSON（流式返回）：
```bash
{
    "text": "返回的部分对话文本",
    "audio": "base64编码的音频数据",
    "endpoint": false  // 是否为对话的最后一个片段，true表示结束
}
```
### 4. 全流程的实时语音对话

本地模型默认按以下目录结构识别，请把模型解压到 `MODELS_ROOT` 下：

```bash
models/
├── sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20/
└── sherpa-onnx-vits-zh-ll/
```

默认模型下载地址（可以替换为其他兼容模型）：

ASR model: https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20.tar.bz2

TTS model: https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/sherpa-onnx-vits-zh-ll.tar.bz2

如果本地模型缺失，但你已经准备好了云语音代理，也可以只配置：

- `CLOUD_ASR_URL`
- `CLOUD_TTS_URL`

LLM 侧按 OpenAI 兼容方式配置即可，优先推荐直接设置 `ZHIPU_*` 环境变量。下面是兼容示例：

豆包：
```bash
from openai import OpenAI
base_url = "https://ark.cn-beijing.volces.com/api/v3"
api_key = "*****************************"
model_name = "doubao-pro-32k-character-241215"

llm_client = OpenAI(
    base_url=base_url,
    api_key=api_key,
)
```

DeepSeek：
```bash
from openai import OpenAI
base_url = "https://api.deepseek.com"
api_key = ""
model_name = "deepseek-chat"

llm_client = OpenAI(
    base_url=base_url,
    api_key=api_key,
)
```

### 5. 更换人物形象

要更换人物形象，请将新形象包中的文件替换 assets 文件夹中的对应文件。确保新文件的命名和路径与原有文件一致，以避免引用错误。

### 6. WebCodecs API 使用注意事项

本项目使用了 WebCodecs API，该 API 仅在安全上下文（HTTPS 或 localhost）中可用。因此，在部署或测试时，请确保您的网页在 HTTPS 环境下运行，或者使用 localhost 进行本地测试。

### 7. Thanks
此处重点感谢以下项目，本项目大量使用了以下项目的相关代码

- [Project AIRI](https://github.com/moeru-ai/airi)
- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)
