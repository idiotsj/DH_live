# 实时助教运行检查说明

## 必看接口
- `GET /runtime/status`
- `GET /healthz`

## 关键字段
- `llm_mode / llm_source`
  - `provider` 表示正在走真实 GLM 或兼容 provider
  - `mock / fallback` 只适合安装验收或兜底
- `asr_mode / tts_mode`
  - `local` 表示本地模型
  - `cloud` 表示云回退
- `session_persistence`
  - `sqlite` 表示会话重启后可恢复
  - `memory` 表示当前仍是纯内存
- `latency`
  - `llm_first_chunk_ms`
  - `tts_first_audio_ms`
  - `turn_total_ms`
  - `average_*`
- `last_errors`
  - 最近几条错误摘要，适合现场排查

## 推荐查看顺序
1. 先看 `blocking_issues`
2. 再看 `recommended_actions`
3. 再看 `session_persistence / db_path`
4. 最后看 `latency / log_path`

## 试点建议
- `provider + sqlite + local/cloud speech ready` 才算进入真实试点态
- 如果 `mock` 仍在主路径，说明当前更接近演示机而不是试点机
