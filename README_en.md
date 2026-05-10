<div align="center">
  <img src="preview/web.jpg" width="240" alt="AI Digital Human Tutor Preview" />

# AI Digital Human Tutor

A single-machine real-time digital human teaching assistant  
built on top of `DH_live` and adapted for demo and pilot delivery

[Chinese](README.md) | [English](README_en.md)
</div>

## Overview

This repository is a practical, demo-first version of an AI digital human tutor system. It keeps the existing digital human rendering pipeline and iframe-based UI structure, and adds a real-time assistant workflow around it:

- `GLM / OpenAI-compatible` LLM integration
- `mock / provider / fallback` LLM modes
- local-first speech with cloud fallback
- session memory, persona switching, teaching mode
- knowledge upload, retrieval, and source citations
- runtime diagnostics, health checks, logs, and latency metrics
- a frontend configuration panel for common user settings

The current version is designed primarily for:

- `localhost` demos
- Windows CPU pilot delivery
- competition submissions
- acting as a prototype baseline before a cleaner rebuild

## Quick Start

### Install dependencies

```bash
pip install -r requirements.txt
```

### Run preflight checks

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check_realtime_runtime.ps1
```

### Start the realtime demo

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_realtime_demo.ps1
```

Open:

```text
http://localhost:8888/static/MiniLive_RealTime.html
```

## Frontend Configuration

The left sidebar now includes a collapsible configuration section. End users can configure:

- `GLM API Key / Base URL / Model`
- generic `OpenAI-compatible` chat endpoint
- `GLM-TTS / cloud ASR / cloud TTS`
- browser-side connection URLs

Saved values are written to a local `user_settings.json` file and applied by the backend at runtime. This does **not** modify system-wide environment variables.

## Main Demo Capabilities

- text question -> streamed answer -> TTS -> avatar playback
- voice question -> ASR -> LLM -> TTS -> digital human response
- session memory and reset
- personas: `default / math / english / coding`
- teaching mode and knowledge-enhanced answers
- explicit runtime degradation hints for speech and model readiness

## Repository Structure

```text
DH_live/
├── scripts/
├── docs/
├── web_demo/
│   ├── server_realtime.py
│   ├── static/
│   ├── voiceapi/
│   └── README.md
├── tests/
├── .env.example
├── README.md
└── README_en.md
```

## Runtime Modes

Depending on local models and cloud fallback availability, the system can run as:

- `Full voice`
- `Voice tutoring`
- `Voice input`
- `Text with TTS`
- `Text-only`

## Docs

See the `docs/` directory for pilot delivery materials:

- `docs/realtime_trial_install.md`
- `docs/realtime_trial_runtime.md`
- `docs/realtime_trial_acceptance.md`
- `docs/competition_submission.md`

## Reference Notice

This repository is a continued adaptation built on the open-source `DH_live` project. It preserves parts of the original rendering structure, asset layout, and related implementation ideas.

References and acknowledgements:

- Original project: [`kleinlee/DH_live`](https://github.com/kleinlee/DH_live)
- Speech engine support: [`k2-fsa/sherpa-onnx`](https://github.com/k2-fsa/sherpa-onnx)
- Web backend: `FastAPI`
- OpenAI-compatible SDK: `openai`

Please review the licenses and usage terms of upstream projects, models, assets, and third-party components before redistribution or commercial use.

## License

This repository currently follows the `MIT License`.  
Third-party components and upstream assets remain subject to their own licenses and usage restrictions.
