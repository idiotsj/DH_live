# 实时助教试点安装说明

## 目标
本文档面向 Windows CPU 试点机，目标是把 `DH_live` 安装成可运行的单机 `Digital Human Tutor` 服务。

## 推荐步骤
1. 进入仓库根目录。
2. 准备一份 `.env` 文件，至少补齐：
   - `ZHIPU_API_KEY`
   - `ZHIPU_MODEL`
   - `DB_PATH`
   - `RUNTIME_LOG_DIR`
   - 如果前端和后端不是同一地址，补齐 `PUBLIC_BASE_URL`
   - 可选的 `CLOUD_ASR_URL / CLOUD_TTS_URL`
   - 如果要使用 GLM-TTS，补齐 `ZHIPU_TTS_API_KEY / ZHIPU_TTS_MODEL`
3. 执行安装脚本：
   - `powershell -ExecutionPolicy Bypass -File .\scripts\install_realtime_runtime.ps1 -EnvFile .\trial.env`
4. 如需本地语音，把模型解压到：
   - `models\sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20`
   - `models\sherpa-onnx-vits-zh-ll`
5. 运行检查：
   - `powershell -ExecutionPolicy Bypass -File .\scripts\check_realtime_runtime.ps1 -EnvFile .\trial.env`
6. 启动服务：
   - `powershell -ExecutionPolicy Bypass -File .\scripts\start_realtime_demo.ps1 -EnvFile .\trial.env`

## 通过标准
- `--check` 输出里有 `db_path`、`log_path`、`session_persistence`
- `runtime_mode` 不是空值
- `blocking_issues` 可以解释当前为何降级
- 打开 `http://localhost:8888/static/DigitalHumanTutor.html` 后页面能进入对话页
