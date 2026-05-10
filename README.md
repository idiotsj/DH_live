<div align="center">
  <img src="preview/web.jpg" width="240" alt="Digital Human Tutor Preview" />

# Digital Human Tutor

A single-machine realtime digital human tutor system  
built on top of `DH_live` for Windows CPU demo, pilot delivery, and competition showcase use cases

[English](README.md) | [Chinese Notes](README_en.md)
</div>

## Overview

Digital Human Tutor is a demo-first, pilot-oriented realtime assistant system that keeps the existing digital human rendering pipeline and iframe-based UI shell, then layers a practical tutoring workflow on top of it.

The current build includes:

- `GLM / OpenAI-compatible` chat integration
- `mock / provider / fallback` LLM runtime modes
- local-first `ASR / TTS` with cloud fallback
- session memory, persona switching, and teaching mode
- knowledge upload, retrieval, and source citation display
- runtime diagnostics, health checks, logs, and latency metrics
- a frontend configuration panel for common end-user settings

This repository is best suited for:

- `localhost` demos
- Windows CPU pilot delivery
- competition submissions
- serving as the prototype baseline before a cleaner rebuild

## Demo Capabilities

The current demo can present a full visible loop:

- text question -> streamed LLM response -> TTS playback -> avatar-linked presentation
- voice question -> ASR -> LLM -> TTS -> digital human tutoring response
- session memory and context reset
- persona switching: `default / math / english / coding`
- teaching mode and knowledge-enhanced response mode
- explicit runtime-state explanations for local, cloud, silent, and text-only modes

## Quick Start

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

If you want `pdf` upload support for the knowledge module, make sure the related parser dependencies are available as well.

### 2. Run preflight checks

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check_realtime_runtime.ps1
```

This reports:

- local model directories
- LLM configuration status
- cloud ASR / TTS fallback status
- the effective runtime mode
- blocking issues and recommended actions

### 3. Start the realtime demo

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_realtime_demo.ps1
```

Open:

```text
http://localhost:8888/static/DigitalHumanTutor.html
```

## Frontend Configuration

The left sidebar includes a collapsible configuration section so users do not need to hand-edit frontend JS.

You can configure:

- `GLM API Key / Base URL / Model`
- a generic `OpenAI-compatible` chat endpoint
- `GLM-TTS / cloud ASR / cloud TTS`
- browser-side connection URLs such as `PUBLIC_BASE_URL / DIALOG_API_URL / ASR_WS_URL`

After saving:

- values are written to local `user_settings.json`
- the current service prefers that file at runtime
- system-wide environment variables are not modified
- the runtime panel refreshes immediately

## Recommended Demo Flow

For recording or live presentation, this order works well:

1. Open the page and show the avatar stage plus runtime status.
2. Ask a math question.
3. Follow with “What did I just ask?” to show memory.
4. Switch to English or coding persona to show style changes.
5. Upload a small knowledge file and enable knowledge mode.
6. If local speech is unavailable, show how the page explains the downgrade and keeps text mode usable.

## Repository Structure

```text
DH_live/
├── app.py
├── scripts/                    # install, check, start, and packaging scripts
├── docs/                       # pilot install, runtime, and acceptance docs
├── web_demo/
│   ├── server.py               # simplified legacy web service
│   ├── server_realtime.py      # main realtime entry
│   ├── static/                 # pages, styles, scripts, avatar assets
│   ├── voiceapi/               # llm / speech / runtime / session / kb
│   └── README.md               # realtime-page focused guide
├── tests/                      # runtime and API regression tests
├── .env.example                # local config template
└── README.md
```

## Runtime Modes

Depending on available local models and cloud fallback settings, the system can enter one of these modes:

- `Full voice`
- `Voice tutoring`
- `Voice input`
- `Text with TTS`
- `Text-only`

## Pilot Delivery Docs

The `docs/` directory includes the current single-machine pilot materials:

- `docs/realtime_trial_install.md`
- `docs/realtime_trial_runtime.md`
- `docs/realtime_trial_acceptance.md`
- `docs/competition_submission.md`

## Development and Regression

Common validation commands:

```bash
python -m pytest tests/test_realtime_runtime.py tests/test_realtime_api.py -q
python web_demo/server_realtime.py --check
```

## Attribution

This repository is an adapted and extended version built on top of the open-source `DH_live` project. It preserves part of the original rendering structure, asset organization, and implementation ideas while adding the tutoring product layer around it.

References and acknowledgements:

- Original project: [`kleinlee/DH_live`](https://github.com/kleinlee/DH_live)
- Speech engine support: [`k2-fsa/sherpa-onnx`](https://github.com/k2-fsa/sherpa-onnx)
- Web backend: `FastAPI`
- OpenAI-compatible SDK: `openai`

Before redistribution or commercial use, review the licenses and usage terms of upstream projects, models, assets, and third-party dependencies.

## License

This repository currently follows the `MIT License`.  
Third-party components, models, assets, and upstream materials remain subject to their own licenses and usage restrictions.
