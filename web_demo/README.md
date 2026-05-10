# Digital Human Tutor Realtime Guide

This directory contains the main realtime demo entry for the current project. If your goal is simply to run the Digital Human Tutor demo, start here.

## Key Entry Points

- `server_realtime.py`: recommended realtime service entry
- `server.py`: simplified legacy web service entry
- `static/DigitalHumanTutor.html`: main demo page
- `static/DigitalHumanTutorDialog.html`: realtime dialog iframe page
- `static/DigitalHumanTutorSimpleDialog.html`: simplified legacy dialog page
- `voiceapi/`: LLM, speech, runtime, session, and knowledge-base logic

## Current Page Capabilities

The realtime page currently supports:

- avatar tutoring stage
- text and voice input modes
- `GLM / OpenAI-compatible` chat integration
- local-first `ASR / TTS` with cloud fallback
- session memory and recovery
- persona switching
- teaching mode
- knowledge upload and citation display
- runtime-state visualization, blocking issues, and recommended actions
- a collapsible left-rail configuration panel

## How to Start

From the repository root:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check_realtime_runtime.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\start_realtime_demo.ps1
```

Then open:

```text
http://localhost:8888/static/DigitalHumanTutor.html
```

If you prefer direct Python execution:

```bash
python web_demo/server_realtime.py --check
python web_demo/server_realtime.py
```

## Configuration Options

There are two common configuration paths.

### 1. Frontend Configuration Panel

Inside the left rail, the “Connection and Model Configuration” section lets you set:

- `GLM API Key / Base URL / Model`
- generic compatible chat endpoint settings
- `GLM-TTS / cloud ASR / cloud TTS`
- browser-side connection addresses

Saved values:

- are written to local `user_settings.json`
- are preferred by the running service
- do not modify system-wide environment variables

### 2. Environment Variables and Scripts

You can also configure the demo through:

- `.env.example`
- `scripts/check_realtime_runtime.ps1`
- `scripts/start_realtime_demo.ps1`

## Runtime Mode Notes

The page exposes the current effective mode directly. Common states include:

- `Full voice`
- `Voice tutoring`
- `Voice input`
- `Text with TTS`
- `Text-only`

When local models are missing or cloud fallback is not configured, the page explains:

- the reason
- the current downgrade mode
- the recommended next action

## Local Model Layout

Expected local speech model layout:

```text
models/
├── sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20/
└── sherpa-onnx-vits-zh-ll/
```

If local speech models are incomplete, you can still demo with:

- text-only mode
- cloud ASR / TTS fallback
- mock LLM mode

## Knowledge Module

The current knowledge-related endpoints are:

- `POST /kb/upload`
- `GET /kb/list`
- `DELETE /kb/{doc_id}`
- `GET /kb/search`

Typical supported source types:

- `txt`
- `md`
- `pdf` with the required parser support installed

The current focus is explainable demo behavior, upload flow, and visible citation output rather than a full admin system.

## Debugging and Regression

From the repository root:

```bash
python -m pytest tests/test_realtime_runtime.py tests/test_realtime_api.py -q
```

For frontend script validation:

```bash
node --check web_demo/static/js/dialog_realtime.js
```

## Attribution

The realtime page builds on the original `DH_live` rendering structure while extending it into a Digital Human Tutor product workflow.

Primary upstream references:

- Original project: [`kleinlee/DH_live`](https://github.com/kleinlee/DH_live)
- Speech engine: [`k2-fsa/sherpa-onnx`](https://github.com/k2-fsa/sherpa-onnx)
- Web backend: `FastAPI`
- OpenAI-compatible SDK: `openai`
