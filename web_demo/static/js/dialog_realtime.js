const DEFAULT_DIALOG_API_URL = `${window.location.origin}/eb_stream`;
const DEFAULT_ASR_WS_URL = `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/asr?samplerate=16000`;

let frontendConfig = {
    dialogApiUrl: window.DH_DEMO_CONFIG?.dialogApiUrl || DEFAULT_DIALOG_API_URL,
    asrWsUrl: window.DH_DEMO_CONFIG?.asrWsUrl || DEFAULT_ASR_WS_URL,
};
let userConfigState = {};

const USER_CONFIG_FIELD_IDS = {
    demo_llm_mode: "configDemoLlmMode",
    chat_provider: "configChatProvider",
    chat_api_key: "configChatApiKey",
    chat_base_url: "configChatBaseUrl",
    chat_model: "configChatModel",
    cloud_asr_url: "configCloudAsrUrl",
    cloud_tts_url: "configCloudTtsUrl",
    zhipu_tts_api_key: "configZhipuTtsApiKey",
    zhipu_tts_base_url: "configZhipuTtsBaseUrl",
    zhipu_tts_model: "configZhipuTtsModel",
    public_base_url: "configPublicBaseUrl",
    dialog_api_url: "configDialogApiUrl",
    asr_ws_url: "configAsrWsUrl",
};

function getDialogApiUrl() {
    return frontendConfig.dialogApiUrl || DEFAULT_DIALOG_API_URL;
}

function getAsrWebsocketUrl() {
    return frontendConfig.asrWsUrl || DEFAULT_ASR_WS_URL;
}

let ws = null;
let isVoiceMode = true;
let currentSessionId = null;
let currentSessionTitle = "";
let currentSessionPersona = "default";

let asr_audio_recorder = new PCMAudioRecorder();
let isRecording = false;
let asr_input_text = "";
let isNewASR = true;
let last_voice_time = null;
let last_3_voice_samples = [];
const VAD_SILENCE_DURATION = 800;

let sse_startpoint = true;
let sse_endpoint = false;
let sse_controller = null;
let sse_data_buffer = "";

let isPlaying = false;
let audioQueue = [];
let audioContext;
let currentAudioSource = null;
let audioPlaybackGeneration = 0;
let runtimeStatus = {
    asrReady: true,
    asrMode: "local",
    asrReason: "",
    ttsReady: true,
    ttsMode: "local",
    ttsActiveMode: "local",
    ttsReason: "",
    ttsLastError: "",
    llmMode: "mock",
    llmSource: "none",
    streamingStrategy: "pipeline",
    providerConfigured: false,
    knowledgeReady: true,
    knowledgeBackend: "tfidf",
    knowledgeDocuments: 0,
    knowledgeReason: "",
    pdfSupported: false,
    personas: {},
    modelsRoot: "",
    dbPath: "",
    logPath: "",
    asrProvider: "cpu",
    ttsProvider: "cpu",
    cloudAsrConfigured: false,
    cloudTtsConfigured: false,
    asrModelPresent: false,
    ttsModelPresent: false,
    sessionPersistence: "memory",
    persistenceReady: true,
    persistenceError: "",
    sessionCount: 0,
    latency: {
        llmFirstChunkMs: null,
        ttsFirstAudioMs: null,
        turnTotalMs: null,
        averageLlmFirstChunkMs: null,
        averageTtsFirstAudioMs: null,
        averageTurnTotalMs: null,
    },
    lastErrors: [],
    runtimeMode: "检测中",
    runtimeModeDetail: "",
    blockingIssues: [],
    warnings: [],
    recommendedActions: [],
};
let voiceRuntime = {
    recorderReady: false,
    preparing: false,
    preparePromise: null,
    reason: "",
};
let voiceRoundGeneration = 0;
const DEFAULT_RUNTIME_STATUS = {
    asrReady: true,
    asrMode: "local",
    asrReason: "",
    ttsReady: true,
    ttsMode: "local",
    ttsActiveMode: "local",
    ttsReason: "",
    ttsLastError: "",
    llmMode: "mock",
    llmSource: "none",
    streamingStrategy: "pipeline",
    providerConfigured: false,
    knowledgeReady: true,
    knowledgeBackend: "tfidf",
    knowledgeDocuments: 0,
    knowledgeReason: "",
    pdfSupported: false,
    personas: {},
    modelsRoot: "",
    dbPath: "",
    logPath: "",
    asrProvider: "cpu",
    ttsProvider: "cpu",
    cloudAsrConfigured: false,
    cloudTtsConfigured: false,
    asrModelPresent: false,
    ttsModelPresent: false,
    sessionPersistence: "memory",
    persistenceReady: true,
    persistenceError: "",
    sessionCount: 0,
    latency: {
        llmFirstChunkMs: null,
        ttsFirstAudioMs: null,
        turnTotalMs: null,
        averageLlmFirstChunkMs: null,
        averageTtsFirstAudioMs: null,
        averageTurnTotalMs: null,
    },
    lastErrors: [],
    runtimeMode: "检测中",
    runtimeModeDetail: "",
    blockingIssues: [],
    warnings: [],
    recommendedActions: [],
};

const STATUS_TEXT = {
    idle: "待命",
    listening: "正在听",
    thinking: "正在思考",
    speaking: "正在讲解",
};

const PERSONA_LABELS = {
    default: "通用助教",
    math: "数学老师",
    english: "英语老师",
    coding: "编程导师",
};
const DEFAULT_KB_MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

function toNumberOrNull(value) {
    if (value === null || value === undefined || value === "") {
        return null;
    }
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
}

function normalizeRuntimeStatus(data) {
    if (!data || typeof data !== "object") {
        return {
            ...DEFAULT_RUNTIME_STATUS,
            asrReady: false,
            asrMode: "disabled",
            asrReason: "运行时状态获取失败。",
            ttsReady: false,
            ttsMode: "disabled",
            ttsActiveMode: "disabled",
            ttsReason: "运行时状态获取失败。",
            knowledgeReady: false,
            knowledgeReason: "运行时状态获取失败。",
            pdfSupported: false,
            modelsRoot: "未读取到 MODELS_ROOT",
            dbPath: "未读取到 DB_PATH",
            logPath: "未读取到日志路径",
            persistenceReady: false,
            persistenceError: "运行时状态获取失败。",
            runtimeMode: "文本问答",
            runtimeModeDetail: "当前无法读取后端状态，系统将先以文字问答方式工作。",
            blockingIssues: ["运行时状态获取失败。"],
            warnings: ["后端状态接口暂时不可达。"],
            recommendedActions: ["请刷新页面，或确认服务已经正常启动。"],
        };
    }

    return {
        ...DEFAULT_RUNTIME_STATUS,
        asrReady: Boolean(data.asr_ready),
        asrMode: data.asr_mode || "disabled",
        asrReason: data.asr_reason || "",
        ttsReady: Boolean(data.tts_ready),
        ttsMode: data.tts_mode || "disabled",
        ttsActiveMode: data.tts_active_mode || data.tts_mode || "disabled",
        ttsReason: data.tts_reason || "",
        ttsLastError: data.tts_last_error || "",
        llmMode: data.llm_mode || "mock",
        llmSource: data.llm_source || "none",
        streamingStrategy: data.streaming_strategy || "pipeline",
        providerConfigured: Boolean(data.provider_configured),
        knowledgeReady: Boolean(data.knowledge_ready),
        knowledgeBackend: data.knowledge_backend || "tfidf",
        knowledgeDocuments: Number(data.knowledge_documents || 0),
        knowledgeReason: data.knowledge_reason || "",
        pdfSupported: Boolean(data.pdf_supported),
        personas: data.personas || {},
        modelsRoot: data.models_root || "",
        dbPath: data.db_path || "",
        logPath: data.log_path || "",
        asrProvider: data.asr_provider || "cpu",
        ttsProvider: data.tts_provider || "cpu",
        cloudAsrConfigured: Boolean(data.cloud_asr_configured),
        cloudTtsConfigured: Boolean(data.cloud_tts_configured),
        asrModelPresent: Boolean(data.asr_model_present),
        ttsModelPresent: Boolean(data.tts_model_present),
        sessionPersistence: data.session_persistence || "memory",
        persistenceReady: Boolean(data.persistence_ready),
        persistenceError: data.persistence_error || "",
        sessionCount: Number(data.session_count || 0),
        latency: {
            llmFirstChunkMs: toNumberOrNull(data.latency?.llm_first_chunk_ms),
            ttsFirstAudioMs: toNumberOrNull(data.latency?.tts_first_audio_ms),
            turnTotalMs: toNumberOrNull(data.latency?.turn_total_ms),
            averageLlmFirstChunkMs: toNumberOrNull(data.latency?.average_llm_first_chunk_ms),
            averageTtsFirstAudioMs: toNumberOrNull(data.latency?.average_tts_first_audio_ms),
            averageTurnTotalMs: toNumberOrNull(data.latency?.average_turn_total_ms),
        },
        lastErrors: Array.isArray(data.last_errors) ? data.last_errors : [],
        runtimeMode: data.runtime_mode || "检测中",
        runtimeModeDetail: data.runtime_mode_detail || "",
        blockingIssues: Array.isArray(data.blocking_issues) ? data.blocking_issues : [],
        warnings: Array.isArray(data.warnings) ? data.warnings : [],
        recommendedActions: Array.isArray(data.recommended_actions) ? data.recommended_actions : [],
    };
}

const toggleButton = document.getElementById("toggle-button");
const chatContainer = document.getElementById("chat-container");
const sendButton = document.getElementById("send-button");
const textInput = document.getElementById("text-input");
const voiceInputArea = document.getElementById("voice-input-area");
const voiceInputText = voiceInputArea.querySelector("span");
let parentLayoutObserver = null;
let parentLayoutSyncBound = false;

function getParentWindow() {
    try {
        return window.parent || window;
    } catch (error) {
        return window;
    }
}

function getParentDocument() {
    try {
        return window.parent.document;
    } catch (error) {
        return document;
    }
}

function getParentElement(id) {
    return getParentDocument().getElementById(id);
}

function getUserConfigFieldElement(key) {
    const elementId = USER_CONFIG_FIELD_IDS[key];
    return elementId ? getParentElement(elementId) : null;
}

function applyLayoutInsets(leftInset, topInset, rightInset = 0) {
    document.documentElement.style.setProperty("--layout-safe-left", `${Math.max(0, Math.round(leftInset))}px`);
    document.documentElement.style.setProperty("--layout-safe-top", `${Math.max(0, Math.round(topInset))}px`);
    document.documentElement.style.setProperty("--layout-safe-right", `${Math.max(0, Math.round(rightInset))}px`);
}

function syncParentLayoutInsets() {
    applyLayoutInsets(0, 0, 0);
}

function bindParentLayoutSync() {
    if (parentLayoutSyncBound) {
        syncParentLayoutInsets();
        return;
    }

    parentLayoutSyncBound = true;
    syncParentLayoutInsets();
    window.addEventListener("resize", syncParentLayoutInsets);
    if (window.visualViewport) {
        window.visualViewport.addEventListener("resize", syncParentLayoutInsets);
    }

    const panel = getParentElement("controlPanel");
    const avatarStage = getParentElement("avatarStage");
    if (typeof ResizeObserver !== "undefined" && (panel || avatarStage)) {
        parentLayoutObserver = new ResizeObserver(() => {
            syncParentLayoutInsets();
        });
        if (panel) {
            parentLayoutObserver.observe(panel);
        }
        if (avatarStage) {
            parentLayoutObserver.observe(avatarStage);
        }
    }
}

function getDigitalHumanModule() {
    try {
        return parent && parent.Module ? parent.Module : null;
    } catch (error) {
        return null;
    }
}

function getSelectedPersona() {
    const personaDropdown = getParentElement("personaDropdown");
    return personaDropdown ? personaDropdown.value : "default";
}

function getSelectedPersonaLabel() {
    const personaDropdown = getParentElement("personaDropdown");
    if (!personaDropdown) {
        return "通用助教";
    }
    return personaDropdown.options[personaDropdown.selectedIndex].text;
}

function isTeachingModeEnabled() {
    const teachingToggle = getParentElement("teachingModeToggle");
    return Boolean(teachingToggle && teachingToggle.checked);
}

function getSelectedVoiceId() {
    const voiceDropdown = getParentElement("voiceDropdown");
    if (!voiceDropdown) {
        return 0;
    }
    const parsedValue = parseInt(voiceDropdown.value, 10);
    return Number.isNaN(parsedValue) ? 0 : parsedValue;
}

function isKnowledgeModeEnabled() {
    const knowledgeToggle = getParentElement("useKnowledgeToggle");
    return Boolean(knowledgeToggle && knowledgeToggle.checked);
}

function getKnowledgeTag() {
    const input = getParentElement("knowledgeTagInput");
    return input ? input.value.trim() : "";
}

function getKnowledgeSubject() {
    const input = getParentElement("knowledgeSubjectInput");
    return input ? input.value.trim() : "";
}

function getKnowledgeStatusElement() {
    return getParentElement("knowledgeStatusText");
}

function getKnowledgeDocsContainer() {
    return getParentElement("knowledgeDocs");
}

function getKnowledgeFileInput() {
    return getParentElement("knowledgeFileInput");
}

function getKnowledgeToggleBadgeElement() {
    return getParentElement("knowledgeToggleBadge");
}

function getKnowledgeToggleHintElement() {
    return getParentElement("knowledgeToggleHint");
}

function getRuntimeModeElement() {
    return getParentElement("runtimeModeText");
}

function getRuntimeSummaryElement() {
    return getParentElement("runtimeSummaryText");
}

function getModelsRootElement() {
    return getParentElement("modelsRootText");
}

function getDbPathElement() {
    return getParentElement("dbPathText");
}

function getLogPathElement() {
    return getParentElement("logPathText");
}

function getLlmSourceElement() {
    return getParentElement("llmSourceText");
}

function getStreamingStrategyElement() {
    return getParentElement("streamingStrategyText");
}

function getAsrModeElement() {
    return getParentElement("asrModeText");
}

function getTtsModeElement() {
    return getParentElement("ttsModeText");
}

function getSessionPersistenceElement() {
    return getParentElement("sessionPersistenceText");
}

function getSessionCountElement() {
    return getParentElement("sessionCountText");
}

function getAvgFirstChunkElement() {
    return getParentElement("avgFirstChunkText");
}

function getAvgTurnLatencyElement() {
    return getParentElement("avgTurnLatencyText");
}

function getBlockingIssuesElement() {
    return getParentElement("blockingIssuesList");
}

function getRecommendedActionsElement() {
    return getParentElement("recommendedActionsList");
}

function getRuntimeWarningsElement() {
    return getParentElement("runtimeWarningsList");
}

function getRuntimeErrorsElement() {
    return getParentElement("runtimeErrorsList");
}

function getSessionRecordsContainer() {
    return getParentElement("sessionRecords");
}

function getDemoModeChipElement() {
    return getParentElement("demoModeChip");
}

function getDemoVoiceChipElement() {
    return getParentElement("demoVoiceChip");
}

function getDemoKnowledgeChipElement() {
    return getParentElement("demoKnowledgeChip");
}

function getUserConfigStatusElement() {
    return getParentElement("userConfigStatusText");
}

function getUserConfigApplyResultElement() {
    return getParentElement("userConfigApplyResult");
}

function getUserConfigPathElement() {
    return getParentElement("userConfigPathText");
}

function setAssistantStatus(status) {
    const pill = getParentElement("assistantStatusPill");
    const normalizedStatus = status || "idle";
    const parentWindow = getParentWindow();
    if (parentWindow) {
        parentWindow.__dhAssistantState = normalizedStatus;
        if (typeof parentWindow.setDigitalHumanState === "function") {
            parentWindow.setDigitalHumanState(normalizedStatus);
        }
    }
    if (!pill) {
        return;
    }
    pill.textContent = STATUS_TEXT[normalizedStatus] || STATUS_TEXT.idle;
    pill.className = `status-pill status-${normalizedStatus}`;
}

function pcmChunkToArrayBuffer(pcmData) {
    if (!(pcmData instanceof Int16Array) || pcmData.length === 0) {
        return null;
    }
    return pcmData.buffer.slice(
        pcmData.byteOffset,
        pcmData.byteOffset + pcmData.byteLength
    );
}

function setDigitalHumanPlaybackState(active, durationMs = 0) {
    const parentWindow = getParentWindow();
    if (parentWindow && typeof parentWindow.setDigitalHumanSpeechPlayback === "function") {
        parentWindow.setDigitalHumanSpeechPlayback(Boolean(active), durationMs);
    }
}

function updateSessionBadge(text) {
    const parentWindow = getParentWindow();
    if (parentWindow) {
        parentWindow.__dhSessionBadgeText = text;
    }
}

function updateRuntimeHint(text) {
    const parentWindow = getParentWindow();
    if (parentWindow) {
        parentWindow.__dhRuntimeHintText = text;
    }
}

function updateKnowledgeStatus(text) {
    const statusElement = getKnowledgeStatusElement();
    if (statusElement) {
        statusElement.textContent = text;
    }
}

function renderKnowledgeToggleState() {
    const toggle = getParentElement("useKnowledgeToggle");
    const badge = getKnowledgeToggleBadgeElement();
    const hint = getKnowledgeToggleHintElement();
    const enabled = Boolean(toggle && toggle.checked);
    if (badge) {
        badge.textContent = enabled ? "已开启" : "未开启";
        badge.className = enabled ? "toggle-badge enabled" : "toggle-badge";
    }
    if (hint) {
        hint.textContent = enabled
            ? "开启后会优先引用已上传资料，并在回答里展示来源。"
            : "关闭时按普通助教模式回答，开启后优先引用你刚上传的资料。";
    }
}

function applyUserConfigToForm(config) {
    if (!config || typeof config !== "object") {
        return;
    }
    Object.entries(USER_CONFIG_FIELD_IDS).forEach(([key, elementId]) => {
        const element = getParentElement(elementId);
        if (!element) {
            return;
        }
        element.value = String(config[key] || "");
    });
}

function collectUserConfigFromForm() {
    const payload = {};
    Object.entries(USER_CONFIG_FIELD_IDS).forEach(([key, elementId]) => {
        const element = getParentElement(elementId);
        payload[key] = element ? String(element.value || "").trim() : "";
    });
    return payload;
}

function buildUserConfigSummary(config) {
    let llmSummary = "当前还没有配置真实对话模型";
    if (config.demo_llm_mode === "mock") {
        llmSummary = "当前固定为演示模式";
    } else if (config.chat_api_key_configured) {
        const providerLabel = config.chat_provider === "generic"
            ? "OpenAI-compatible"
            : "GLM";
        llmSummary = `${providerLabel} 已配置，模型 ${config.chat_model || "未填写"}`;
    }
    const voiceSummary = config.zhipu_tts_api_key_configured
        ? `GLM-TTS 已配置，模型 ${config.zhipu_tts_model || "glm-tts"}`
        : config.cloud_tts_url
            ? "已配置通用云 TTS 回退"
            : "当前还没有配置云语音播报";
    const routeSummary = config.dialog_api_url_effective
        ? `对话地址：${shortenDisplayText(config.dialog_api_url_effective, 46)}`
        : "当前使用默认同源对话地址";
    return `${llmSummary}；${voiceSummary}；${routeSummary}。`;
}

function updateUserConfigStatusText(config) {
    const statusElement = getUserConfigStatusElement();
    const pathElement = getUserConfigPathElement();
    if (statusElement) {
        statusElement.textContent = buildUserConfigSummary(config);
    }
    if (pathElement) {
        pathElement.textContent = config.config_path || "未读取到配置文件路径";
    }
}

function setUserConfigFeedback(message, level = "info") {
    const resultElement = getUserConfigApplyResultElement();
    if (!resultElement) {
        return;
    }
    const currentPathText = getUserConfigPathElement()
        ? getUserConfigPathElement().textContent || ""
        : userConfigState.config_path || "";
    resultElement.className = `config-status${level === "info" ? "" : ` ${level}`}`;
    resultElement.innerHTML = "";

    const parentDocument = getParentDocument();
    const title = parentDocument.createElement("strong");
    title.textContent = level === "success"
        ? "配置已应用"
        : level === "error"
            ? "配置保存失败"
            : "配置说明";
    resultElement.appendChild(title);

    const messageLine = parentDocument.createElement("span");
    messageLine.textContent = message;
    resultElement.appendChild(messageLine);

    const lineBreak = parentDocument.createElement("br");
    resultElement.appendChild(lineBreak);
    const pathLine = parentDocument.createElement("span");
    pathLine.textContent = "配置文件路径：";
    const pathCode = parentDocument.createElement("code");
    pathCode.id = "userConfigPathText";
    pathCode.className = "runtime-path";
    pathCode.textContent = currentPathText || "未读取到路径";
    pathLine.appendChild(pathCode);
    resultElement.appendChild(pathLine);
}

function canUseVoiceMode() {
    return Boolean(runtimeStatus.asrReady);
}

function hasWorkingTts() {
    return Boolean(runtimeStatus.ttsReady) && !runtimeStatus.ttsLastError;
}

function getEffectiveTtsMode() {
    return runtimeStatus.ttsActiveMode || runtimeStatus.ttsMode || "disabled";
}

function shortenDisplayText(text, maxLength = 30) {
    const normalized = String(text || "").replace(/\s+/g, " ").trim();
    if (!normalized) {
        return "";
    }
    if (normalized.length <= maxLength) {
        return normalized;
    }
    return `${normalized.slice(0, Math.max(0, maxLength - 1))}…`;
}

function formatFriendlyIssue(issue) {
    const text = String(issue || "").trim();
    if (!text) {
        return "";
    }
    if (text.includes("ASR 已显式禁用")) {
        return "当前未开启语音输入，建议使用文字提问。";
    }
    if (text.includes("TTS 已显式禁用")) {
        return "当前未开启语音播报，回答将以文字展示。";
    }
    if (text.includes("No module named 'sherpa_onnx'")) {
        if (text.includes("ASR")) {
            return "本机语音输入引擎尚未安装，当前建议使用文字提问。";
        }
        return "本机语音播报引擎尚未安装，当前将以静音输出为主。";
    }
    if (text.includes("HTTP Error 401") || text.includes("Unauthorized") || text.includes("Invalid token")) {
        return "当前服务鉴权尚未完成，请检查模型或语音服务凭据。";
    }
    if (text.startsWith("将 ASR 模型解压到")) {
        return "补充本机语音输入模型。";
    }
    if (text.startsWith("将 TTS 模型解压到")) {
        return "补充本机语音播报模型。";
    }
    if (text.includes("设置 CLOUD_ASR_URL")) {
        return "接入云端语音输入服务。";
    }
    if (text.includes("设置 CLOUD_TTS_URL") || text.includes("ZHIPU_TTS_API_KEY")) {
        return "接入云端语音播报服务。";
    }
    if (text.includes("设置 ZHIPU_API_KEY / ZHIPU_MODEL")) {
        return "接入正式模型服务。";
    }
    if (text.includes("检查 DB_PATH 是否可写")) {
        return "确认会话存储目录可写。";
    }
    if (text.includes("语音播报最近一次调用未成功完成")) {
        return "语音播报服务仍在配置中，当前将以文字输出为主。";
    }
    if (text.includes("CLOUD_ASR_URL")) {
        return "云端语音输入服务尚未配置。";
    }
    if (text.includes("CLOUD_TTS_URL")) {
        return "云端语音播报服务尚未配置。";
    }
    if (text.includes("mock") || text.includes("fallback")) {
        return "当前使用内置讲解模式。";
    }
    if (text.includes("TF-IDF")) {
        return "当前资料库已启用基础检索能力。";
    }
    return text
        .replaceAll("ASR", "语音输入")
        .replaceAll("TTS", "语音播报")
        .replaceAll("GLM provider", "模型通道")
        .replaceAll("provider", "模型服务")
        .replaceAll("mock", "内置讲解模式")
        .replaceAll("fallback", "回退模式");
}

function getPresentedRuntimeMode() {
    const effectiveTtsMode = getEffectiveTtsMode();
    if (runtimeStatus.asrReady && hasWorkingTts()) {
        return runtimeStatus.asrMode === "local" && effectiveTtsMode === "local"
            ? "完整语音"
            : "语音讲解";
    }
    if (runtimeStatus.asrReady) {
        return "语音输入";
    }
    if (hasWorkingTts()) {
        return "文本讲解";
    }
    return "文本问答";
}

function getPresentedRuntimeDetail() {
    const effectiveTtsMode = getEffectiveTtsMode();
    if (runtimeStatus.asrReady && hasWorkingTts()) {
        if (runtimeStatus.asrMode === "local" && effectiveTtsMode === "local") {
            return "当前支持语音输入与语音播报，可完成完整数字人讲解。";
        }
        if (runtimeStatus.ttsMode === "local" && effectiveTtsMode === "cloud") {
            return "当前支持语音讲解，本地播报会在需要时自动切换到云端回退。";
        }
        return runtimeStatus.asrMode === "local" && effectiveTtsMode === "local"
            ? "当前支持语音输入与语音播报，可完成完整数字人讲解。"
            : "当前支持语音讲解，部分链路由云端能力提供。";
    }
    if (runtimeStatus.asrReady) {
        return "当前支持语音输入，回答将以文字展示为主。";
    }
    if (hasWorkingTts()) {
        return "当前建议使用文字输入，回答可继续播报。";
    }
    if (runtimeStatus.ttsLastError) {
        return "当前建议使用文字输入，语音播报仍在配置中。";
    }
    return runtimeStatus.runtimeModeDetail || "当前将以文字问答方式工作。";
}

function getSpeechModeLabel(kind, ready, mode, configuredMode = mode) {
    if (kind === "tts") {
        if (!hasWorkingTts()) {
            return "静音输出";
        }
        if (mode === "cloud" && configuredMode === "local") {
            return "云端播报(回退)";
        }
        return mode === "cloud" ? "云端播报" : "本地播报";
    }
    if (!ready) {
        return "文字输入";
    }
    if (mode === "cloud") {
        return "云端输入";
    }
    return "本地输入";
}

function getLlmSourceLabel() {
    if (runtimeStatus.llmMode !== "provider") {
        return "内置讲解";
    }
    if (runtimeStatus.llmSource === "zhipu") {
        return "智谱 GLM";
    }
    if (runtimeStatus.llmSource === "generic") {
        return "兼容模型接口";
    }
    return "未连接";
}

function getPersonaDisplayLabel(persona) {
    if (runtimeStatus.personas && runtimeStatus.personas[persona]) {
        return runtimeStatus.personas[persona];
    }
    return PERSONA_LABELS[persona] || persona || "通用助教";
}

function getStreamingStrategyLabel() {
    if (runtimeStatus.streamingStrategy === "pipeline") {
        return "实时分段";
    }
    return "顺序返回";
}

function getSessionPersistenceLabel() {
    if (runtimeStatus.sessionPersistence === "sqlite" && runtimeStatus.persistenceReady) {
        return "自动保存";
    }
    return "临时会话";
}

function formatLatency(value) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) {
        return "待采集";
    }
    return `${Math.round(Number(value))} ms`;
}

function formatSessionTime(timestamp) {
    if (!timestamp) {
        return "刚刚";
    }
    const date = new Date(Number(timestamp) * 1000);
    if (Number.isNaN(date.getTime())) {
        return "刚刚";
    }
    return date.toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
    });
}

function buildSessionBadgeText(sessionId, personaLabel, title) {
    const safeTitle = shortenDisplayText(title || sessionId || "新会话", 28);
    return `${personaLabel} · ${safeTitle}`;
}

function getPrimaryNextAction() {
    if (Array.isArray(runtimeStatus.recommendedActions) && runtimeStatus.recommendedActions.length) {
        return formatFriendlyIssue(runtimeStatus.recommendedActions[0]);
    }
    return "";
}

function getKnowledgeBackendLabel() {
    if (runtimeStatus.knowledgeBackend === "chroma") {
        return "增强检索";
    }
    return "基础检索";
}

function getKnowledgeRuntimeSummary() {
    const docsText = runtimeStatus.knowledgeDocuments > 0
        ? `已接入 ${runtimeStatus.knowledgeDocuments} 份资料`
        : "当前尚未接入资料";
    const pdfText = runtimeStatus.pdfSupported ? "支持 txt、md、pdf" : "当前支持 txt、md";
    const modeText = runtimeStatus.knowledgeDocuments > 0
        ? "可结合资料讲解"
        : "可随时上传资料补充讲解";
    return `${docsText}，${pdfText}，${modeText}`;
}

function syncKnowledgeUploadCapabilities() {
    const fileInput = getKnowledgeFileInput();
    if (!fileInput) {
        return;
    }
    fileInput.accept = runtimeStatus.pdfSupported ? ".txt,.md,.pdf" : ".txt,.md";
}

function renderRuntimeList(element, items, fallbackText) {
    if (!element) {
        return;
    }
    element.innerHTML = "";
    const parentDocument = getParentDocument();
    const values = Array.isArray(items) && items.length ? items : [fallbackText];
    element.className = values.length === 1 && values[0] === fallbackText
        ? "runtime-list empty"
        : "runtime-list";

    values.forEach((value) => {
        const item = parentDocument.createElement("li");
        item.textContent = value;
        element.appendChild(item);
    });
}

function renderRuntimeChecklist() {
    const runtimeModeElement = getRuntimeModeElement();
    const runtimeSummaryElement = getRuntimeSummaryElement();
    const modelsRootElement = getModelsRootElement();
    const dbPathElement = getDbPathElement();
    const logPathElement = getLogPathElement();
    const llmSourceElement = getLlmSourceElement();
    const streamingStrategyElement = getStreamingStrategyElement();
    const asrModeElement = getAsrModeElement();
    const ttsModeElement = getTtsModeElement();
    const sessionPersistenceElement = getSessionPersistenceElement();
    const sessionCountElement = getSessionCountElement();
    const avgFirstChunkElement = getAvgFirstChunkElement();
    const avgTurnLatencyElement = getAvgTurnLatencyElement();
    if (runtimeModeElement) {
        runtimeModeElement.textContent = getPresentedRuntimeMode();
    }
    if (runtimeSummaryElement) {
        runtimeSummaryElement.textContent = `${getPresentedRuntimeDetail()} ${getPrimaryNextAction() ? `建议：${getPrimaryNextAction()}` : ""}`.trim();
    }
    if (modelsRootElement) {
        modelsRootElement.textContent = runtimeStatus.modelsRoot || "未检测到模型目录";
    }
    if (dbPathElement) {
        dbPathElement.textContent = runtimeStatus.dbPath || "当前未启用持久化数据库";
    }
    if (logPathElement) {
        logPathElement.textContent = runtimeStatus.logPath || "当前未读取到日志路径";
    }
    if (llmSourceElement) {
        llmSourceElement.textContent = getLlmSourceLabel();
    }
    if (streamingStrategyElement) {
        streamingStrategyElement.textContent = getStreamingStrategyLabel();
    }
    if (asrModeElement) {
        asrModeElement.textContent = getSpeechModeLabel("asr", runtimeStatus.asrReady, runtimeStatus.asrMode);
    }
    if (ttsModeElement) {
        ttsModeElement.textContent = getSpeechModeLabel(
            "tts",
            runtimeStatus.ttsReady,
            getEffectiveTtsMode(),
            runtimeStatus.ttsMode
        );
    }
    if (sessionPersistenceElement) {
        sessionPersistenceElement.textContent = getSessionPersistenceLabel();
    }
    if (sessionCountElement) {
        sessionCountElement.textContent = `${runtimeStatus.sessionCount || 0} 个`;
    }
    if (avgFirstChunkElement) {
        avgFirstChunkElement.textContent = formatLatency(runtimeStatus.latency.averageLlmFirstChunkMs);
    }
    if (avgTurnLatencyElement) {
        avgTurnLatencyElement.textContent = formatLatency(runtimeStatus.latency.averageTurnTotalMs);
    }

    renderRuntimeList(
        getBlockingIssuesElement(),
        runtimeStatus.blockingIssues.map((item) => formatFriendlyIssue(item)).filter(Boolean),
        "当前能力已经就绪，可直接开始使用。"
    );
    renderRuntimeList(
        getRecommendedActionsElement(),
        runtimeStatus.recommendedActions.map((item) => formatFriendlyIssue(item)).filter(Boolean),
        "当前无需额外操作，按现状即可继续使用。"
    );
    renderRuntimeList(
        getRuntimeWarningsElement(),
        runtimeStatus.warnings.length
            ? runtimeStatus.warnings.map((item) => formatFriendlyIssue(item)).filter(Boolean)
            : [getPresentedRuntimeDetail()],
        "当前运行状态稳定。"
    );
    renderRuntimeList(
        getRuntimeErrorsElement(),
        runtimeStatus.lastErrors.map((item) => formatFriendlyIssue(item)).filter(Boolean),
        "最近没有新的异常记录。"
    );
    syncParentLayoutInsets();
}

function getVoiceUnavailableMessage() {
    if (runtimeStatus.asrReason) {
        const nextAction = getPrimaryNextAction();
        return nextAction
            ? `当前语音输入暂不可用：${formatFriendlyIssue(runtimeStatus.asrReason)} 建议：${nextAction}`
            : `当前语音输入暂不可用：${formatFriendlyIssue(runtimeStatus.asrReason)}`;
    }
    if (voiceRuntime.reason) {
        return `当前语音输入暂不可用：${voiceRuntime.reason}`;
    }
    if (Array.isArray(runtimeStatus.blockingIssues) && runtimeStatus.blockingIssues.length) {
        const nextAction = getPrimaryNextAction();
        return nextAction
            ? `当前语音输入暂不可用：${formatFriendlyIssue(runtimeStatus.blockingIssues[0])} 建议：${nextAction}`
            : `当前语音输入暂不可用：${formatFriendlyIssue(runtimeStatus.blockingIssues[0])}`;
    }
    return "当前机器尚未启用语音输入，请先使用文字提问。";
}

function describeRuntimeStatus() {
    const voiceText = getSpeechModeLabel("asr", runtimeStatus.asrReady, runtimeStatus.asrMode);
    const ttsText = getSpeechModeLabel(
        "tts",
        hasWorkingTts(),
        getEffectiveTtsMode(),
        runtimeStatus.ttsMode
    );
    const llmText = runtimeStatus.llmMode === "provider"
        ? `已连接 ${getLlmSourceLabel()}`
        : "当前使用内置讲解模式";
    const modeText = getPresentedRuntimeMode();
    const persistenceText = getSessionPersistenceLabel();
    const reasonText = runtimeStatus.blockingIssues.length
        ? `${formatFriendlyIssue(runtimeStatus.blockingIssues[0])}`
        : getPresentedRuntimeDetail();
    const actionText = getPrimaryNextAction()
        ? `建议：${getPrimaryNextAction()}。`
        : "";
    const routeText = runtimeStatus.ttsMode !== getEffectiveTtsMode() && hasWorkingTts()
        ? "语音播报已自动切换到可用回退链路。"
        : "";
    const latencyText = runtimeStatus.latency.averageTurnTotalMs
        ? `平均整轮耗时约 ${formatLatency(runtimeStatus.latency.averageTurnTotalMs)}。`
        : "";
    const demoModeChip = getDemoModeChipElement();
    const demoVoiceChip = getDemoVoiceChipElement();
    const demoKnowledgeChip = getDemoKnowledgeChipElement();
    syncKnowledgeUploadCapabilities();
    updateRuntimeHint(
        `${modeText}：${voiceText}、${ttsText}、${llmText}、${persistenceText}。${reasonText}${routeText}${actionText}${latencyText}`
    );
    updateKnowledgeStatus(getKnowledgeRuntimeSummary());
    if (demoModeChip) {
        demoModeChip.textContent = `运行模式：${modeText}`;
    }
    if (demoVoiceChip) {
        demoVoiceChip.textContent = `语音：${voiceText} / ${ttsText}`;
    }
    if (demoKnowledgeChip) {
        demoKnowledgeChip.textContent = `教材：${getKnowledgeRuntimeSummary()}`;
    }
    const parentWindow = getParentWindow();
    if (parentWindow && typeof parentWindow.updateAvatarRoleCopy === "function") {
        parentWindow.updateAvatarRoleCopy();
    }
    renderKnowledgeToggleState();
    renderRuntimeChecklist();
}

function escapeHtml(text) {
    const htmlEscapes = {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        "\"": "&quot;",
        "'": "&#39;",
    };
    return String(text).replace(/[&<>"']/g, (char) => htmlEscapes[char]);
}

function renderMessageHtml(message) {
    return escapeHtml(message).replace(/\n/g, "<br>");
}

function addMessage(message, isUser, isNew, replace = false) {
    const safeHtml = renderMessageHtml(message);

    if (isNew || !chatContainer.lastElementChild) {
        const messageElement = document.createElement("div");
        messageElement.classList.add("message", isUser ? "user" : "ai");

        const messageStack = document.createElement("div");
        messageStack.classList.add("message-stack");

        const messageRole = document.createElement("div");
        messageRole.classList.add("message-role");
        messageRole.textContent = isUser ? "你的提问" : "助教讲解";

        const messageContent = document.createElement("div");
        messageContent.classList.add("message-content");
        messageContent.innerHTML = safeHtml;

        messageStack.appendChild(messageRole);
        messageStack.appendChild(messageContent);
        messageElement.appendChild(messageStack);
        chatContainer.appendChild(messageElement);
    } else {
        const lastMessageContent = chatContainer.lastElementChild.querySelector(".message-content");
        if (!lastMessageContent) {
            return;
        }
        if (replace) {
            lastMessageContent.innerHTML = safeHtml;
        } else {
            lastMessageContent.innerHTML += safeHtml;
        }
    }
    chatContainer.scrollTop = chatContainer.scrollHeight;
}

function formatSourcesText(sources) {
    if (!Array.isArray(sources) || !sources.length) {
        return "";
    }
    const sourceText = sources
        .map((source) => {
            const parts = [source.file_name || "未命名资料"];
            if (source.tag) {
                parts.push(`标签：${source.tag}`);
            }
            return parts.join("（") + (source.tag ? "）" : "");
        })
        .join("；");
    return `\n\n参考资料：${sourceText}`;
}

function renderWelcomeCard() {
    const personaLabel = getSelectedPersonaLabel();
    const teachingTip = isTeachingModeEnabled()
        ? "当前已开启课堂模式，我会更强调分步讲解和老师带着推演的节奏。"
        : "你可以先问一个问题，再连续追问上一轮内容。";
    const knowledgeTip = runtimeStatus.knowledgeDocuments > 0
        ? `当前已接入 ${runtimeStatus.knowledgeDocuments} 份资料，开启教材增强后会优先引用资料内容。`
        : "如需做资料讲解，可以先上传教材再开启教材增强。";

    chatContainer.innerHTML = "";
    addMessage(
        `你好，我是本轮的${personaLabel}。${teachingTip}${knowledgeTip}`,
        false,
        true
    );
    syncParentLayoutInsets();
}

function setVoiceMode() {
    if (!canUseVoiceMode()) {
        setTextMode();
        addMessage(`${getVoiceUnavailableMessage()} 已自动切回文字提问。`, false, true);
        return;
    }
    isVoiceMode = true;
    toggleButton.innerHTML = '<i class="material-icons">keyboard</i>';
    textInput.style.display = "none";
    sendButton.style.display = "none";
    voiceInputArea.style.display = "flex";
    voiceInputText.textContent = "点击开始语音提问";
    setAssistantStatus("idle");
    const parentWindow = getParentWindow();
    if (parentWindow && typeof parentWindow.updateAvatarRoleCopy === "function") {
        parentWindow.updateAvatarRoleCopy();
    }
}

function setTextMode() {
    isVoiceMode = false;
    toggleButton.innerHTML = '<i class="material-icons">mic</i>';
    textInput.style.display = "block";
    sendButton.style.display = "block";
    voiceInputArea.style.display = "none";
    setAssistantStatus("idle");
    const parentWindow = getParentWindow();
    if (parentWindow && typeof parentWindow.updateAvatarRoleCopy === "function") {
        parentWindow.updateAvatarRoleCopy();
    }
}

async function ensureVoiceRecorderReady(options = {}) {
    const { silent = false } = options;

    if (!runtimeStatus.asrReady) {
        voiceRuntime.recorderReady = false;
        voiceRuntime.preparePromise = null;
        voiceRuntime.reason = runtimeStatus.asrReason || "语音识别当前不可用。";
        return false;
    }

    if (voiceRuntime.recorderReady) {
        return voiceRuntime.recorderReady;
    }
    if (voiceRuntime.preparePromise) {
        return voiceRuntime.preparePromise;
    }

    voiceRuntime.preparing = true;
    voiceRuntime.preparePromise = (async () => {
        try {
            await asr_audio_recorder.prepare();
            voiceRuntime.recorderReady = true;
            voiceRuntime.reason = "";
            return true;
        } catch (error) {
            console.error("recorder prepare failed", error);
            voiceRuntime.recorderReady = false;
            voiceRuntime.reason = "麦克风没有就绪，请授权浏览器访问麦克风后重试。";
            if (!silent) {
                addMessage(`${voiceRuntime.reason} 你也可以先切换到文字提问继续使用。`, false, true);
            }
            return false;
        } finally {
            voiceRuntime.preparing = false;
            voiceRuntime.preparePromise = null;
        }
    })();
    return voiceRuntime.preparePromise;
}

function initAudioContext() {
    if (!audioContext || audioContext.state === "closed") {
        audioContext = new (window.AudioContext || window.webkitAudioContext)();
    } else if (audioContext.state === "suspended") {
        audioContext.resume();
    }
}

function getKnowledgeRequestOptions() {
    return {
        use_knowledge: isKnowledgeModeEnabled(),
        knowledge_tag: getKnowledgeTag(),
        knowledge_subject: getKnowledgeSubject(),
        knowledge_grade: "",
        knowledge_chapter: "",
    };
}

function renderKnowledgeDocs(documents) {
    const parentDocument = getParentDocument();
    const container = getKnowledgeDocsContainer();
    if (!container) {
        return;
    }

    container.innerHTML = "";
    if (!documents.length) {
        const emptyState = parentDocument.createElement("div");
        emptyState.className = "knowledge-empty";
        emptyState.textContent = "当前还没有资料文件。上传讲义后，回答会优先结合资料内容进行讲解。";
        container.appendChild(emptyState);
        syncParentLayoutInsets();
        return;
    }

    documents.forEach((doc) => {
        const row = parentDocument.createElement("div");
        row.className = "knowledge-doc";

        const main = parentDocument.createElement("div");
        main.className = "knowledge-doc-main";

        const title = parentDocument.createElement("strong");
        title.textContent = doc.file_name || "未命名资料";
        main.appendChild(title);

        const meta = parentDocument.createElement("span");
        const metaParts = [];
        if (doc.metadata && doc.metadata.tag) {
            metaParts.push(`标签：${doc.metadata.tag}`);
        }
        if (doc.metadata && doc.metadata.subject) {
            metaParts.push(`学科：${doc.metadata.subject}`);
        }
        if (doc.characters) {
            metaParts.push(`${doc.characters} 字符`);
        }
        meta.textContent = metaParts.length ? metaParts.join(" · ") : "已完成索引";
        main.appendChild(meta);

        const removeButton = parentDocument.createElement("button");
        removeButton.textContent = "移除";
        removeButton.addEventListener("click", async () => {
            try {
                await deleteKnowledgeDocument(doc.doc_id);
            } catch (error) {
                addMessage("移除资料失败，请稍后重试。", false, true);
            }
        });

        row.appendChild(main);
        row.appendChild(removeButton);
        container.appendChild(row);
    });
    syncParentLayoutInsets();
}

function renderSessionHistory(detail) {
    chatContainer.innerHTML = "";
    const messages = Array.isArray(detail.messages) ? detail.messages : [];

    if (!messages.length) {
        renderWelcomeCard();
        return;
    }

    messages.forEach((message) => {
        const isUser = message.role === "user";
        addMessage(message.content || "", isUser, true);
        if (!isUser && Array.isArray(message.sources) && message.sources.length) {
            addMessage(formatSourcesText(message.sources), false, false);
        }
    });
}

function renderSessionList(sessions) {
    const container = getSessionRecordsContainer();
    const parentDocument = getParentDocument();
    if (!container) {
        return;
    }

    container.innerHTML = "";
    if (!Array.isArray(sessions) || !sessions.length) {
        const emptyState = parentDocument.createElement("div");
        emptyState.className = "knowledge-empty";
        emptyState.textContent = "当前还没有历史会话。开始提问后，这里会自动保留最近的问答记录。";
        container.appendChild(emptyState);
        syncParentLayoutInsets();
        return;
    }

    sessions.forEach((session) => {
        const row = parentDocument.createElement("div");
        row.className = currentSessionId === session.session_id ? "session-item active" : "session-item";

        const main = parentDocument.createElement("div");
        main.className = "session-item-main";

        const title = parentDocument.createElement("strong");
        title.textContent = session.title || session.session_id || "未命名会话";
        main.appendChild(title);

        const meta = parentDocument.createElement("span");
        meta.textContent = `${getPersonaDisplayLabel(session.persona)} · ${session.message_count || 0} 条消息 · ${formatSessionTime(session.updated_at)}`;
        main.appendChild(meta);

        const actions = parentDocument.createElement("div");
        actions.className = "session-actions";

        const restoreButton = parentDocument.createElement("button");
        restoreButton.textContent = "打开";
        restoreButton.addEventListener("click", async () => {
            try {
                await restoreSession(session.session_id);
            } catch (error) {
                addMessage("打开历史会话失败，请稍后重试。", false, true);
            }
        });

        const deleteButton = parentDocument.createElement("button");
        deleteButton.textContent = "移除";
        deleteButton.addEventListener("click", async () => {
            try {
                await deleteStoredSession(session.session_id);
            } catch (error) {
                addMessage("移除历史会话失败，请稍后重试。", false, true);
            }
        });

        actions.appendChild(restoreButton);
        actions.appendChild(deleteButton);

        row.appendChild(main);
        row.appendChild(actions);
        container.appendChild(row);
    });
    syncParentLayoutInsets();
}

async function refreshSessionList(options = {}) {
    const { silent = false } = options;
    const response = await fetch(`${window.location.origin}/session/list?limit=20`);
    if (!response.ok) {
        throw new Error(`获取会话列表失败 ${response.status}`);
    }
    const sessions = await response.json();
    if (
        !Number.isFinite(runtimeStatus.sessionCount)
        || runtimeStatus.sessionCount < sessions.length
    ) {
        runtimeStatus.sessionCount = sessions.length;
    }
    renderSessionList(sessions);
    renderRuntimeChecklist();
    if (!silent && !sessions.length) {
        updateRuntimeHint("当前还没有历史会话，可以先开始新的提问。");
    }
    return sessions;
}

async function restoreSession(sessionId, options = {}) {
    const { quiet = false } = options;
    await user_abort();

    const response = await fetch(`${window.location.origin}/session/${sessionId}`);
    if (!response.ok) {
        throw new Error(`恢复会话失败 ${response.status}`);
    }

    const detail = await response.json();
    currentSessionId = detail.session_id;
    currentSessionTitle = detail.title || detail.session_id || "";
    currentSessionPersona = detail.persona || "default";

    const personaDropdown = getParentElement("personaDropdown");
    if (personaDropdown && detail.persona) {
        personaDropdown.value = detail.persona;
    }

    renderSessionHistory(detail);
    updateSessionBadge(
        buildSessionBadgeText(
            currentSessionId,
            getPersonaDisplayLabel(currentSessionPersona),
            currentSessionTitle
        )
    );
    setAssistantStatus("idle");

    await fetchRuntimeStatus();
    await refreshSessionList({ silent: true });

    if (!quiet && (!detail.messages || !detail.messages.length)) {
        addMessage("这个会话里还没有消息，你可以直接继续提问。", false, true);
    }

    return detail;
}

async function deleteStoredSession(sessionId) {
    const response = await fetch(`${window.location.origin}/session/${sessionId}`, {
        method: "DELETE",
    });
    if (!response.ok) {
        throw new Error(`删除会话失败 ${response.status}`);
    }

    const deletingCurrentSession = currentSessionId === sessionId;
    if (deletingCurrentSession) {
        currentSessionId = null;
        currentSessionTitle = "";
        currentSessionPersona = getSelectedPersona();
        renderWelcomeCard();
    }

    await fetchRuntimeStatus();
    const sessions = await refreshSessionList({ silent: true });

    if (deletingCurrentSession) {
        if (sessions.length) {
            await restoreSession(sessions[0].session_id, { quiet: true });
        } else {
            await createSession({ resetView: true });
        }
    }
}

async function syncCurrentSessionSummary() {
    if (!currentSessionId) {
        return null;
    }

    const response = await fetch(`${window.location.origin}/session/${currentSessionId}`);
    if (!response.ok) {
        return null;
    }

    const detail = await response.json();
    currentSessionTitle = detail.title || currentSessionId;
    currentSessionPersona = detail.persona || currentSessionPersona;
    updateSessionBadge(
        buildSessionBadgeText(
            currentSessionId,
            getPersonaDisplayLabel(currentSessionPersona),
            currentSessionTitle
        )
    );
    return detail;
}

async function createSession(options = {}) {
    const { resetView = false, refreshSessions = true } = options;
    const response = await fetch(`${window.location.origin}/session/new`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ persona: getSelectedPersona() }),
    });

    if (!response.ok) {
        throw new Error(`创建会话失败 ${response.status}`);
    }

    const data = await response.json();
    currentSessionId = data.session_id;
    currentSessionTitle = data.title || data.session_id || "";
    currentSessionPersona = data.persona || getSelectedPersona();
    updateSessionBadge(
        buildSessionBadgeText(
            currentSessionId,
            data.persona_name || getPersonaDisplayLabel(currentSessionPersona),
            currentSessionTitle
        )
    );

    if (resetView) {
        renderWelcomeCard();
    }

    if (refreshSessions) {
        await refreshSessionList({ silent: true });
    }

    return data;
}

async function fetchRuntimeStatus() {
    try {
        const response = await fetch(`${window.location.origin}/runtime/status`);
        if (!response.ok) {
            throw new Error(`runtime status failed: ${response.status}`);
        }
        const data = await response.json();
        runtimeStatus = normalizeRuntimeStatus(data);
        describeRuntimeStatus();
        return data;
    } catch (error) {
        runtimeStatus = normalizeRuntimeStatus(null);
        updateRuntimeHint("暂时无法读取系统状态，当前将先以文字问答方式工作。");
        updateKnowledgeStatus("暂时无法读取资料库状态，稍后可以刷新页面重试。");
        renderRuntimeChecklist();
        return null;
    }
}

async function fetchFrontendConfig() {
    try {
        const response = await fetch(`${window.location.origin}/frontend/config`, {
            cache: "no-store",
        });
        if (!response.ok) {
            return;
        }
        const payload = await response.json();
        frontendConfig = {
            dialogApiUrl: payload.dialog_api_url || frontendConfig.dialogApiUrl || DEFAULT_DIALOG_API_URL,
            asrWsUrl: payload.asr_ws_url || frontendConfig.asrWsUrl || DEFAULT_ASR_WS_URL,
        };
    } catch (error) {
        console.debug("frontend config fallback", error);
    }
}

async function fetchUserConfig(options = {}) {
    const { silent = false } = options;
    try {
        const response = await fetch(`${window.location.origin}/user/config`, {
            cache: "no-store",
        });
        if (!response.ok) {
            throw new Error(`user config failed: ${response.status}`);
        }
        const payload = await response.json();
        userConfigState = payload;
        applyUserConfigToForm(payload);
        updateUserConfigStatusText(payload);
        if (!silent) {
            setUserConfigFeedback("已读取当前本机配置，你可以直接修改后保存。", "info");
        }
        return payload;
    } catch (error) {
        setUserConfigFeedback("当前还没有成功读取配置面板数据，请稍后刷新页面重试。", "error");
        throw error;
    }
}

async function saveCurrentUserConfig() {
    const saveButton = getParentElement("saveUserConfigButton");
    const payload = collectUserConfigFromForm();

    if (saveButton) {
        saveButton.disabled = true;
        saveButton.textContent = "保存中...";
    }

    try {
        const response = await fetch(`${window.location.origin}/user/config`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        if (!response.ok) {
            throw new Error(`保存配置失败 ${response.status}`);
        }

        userConfigState = await response.json();
        applyUserConfigToForm(userConfigState);
        updateUserConfigStatusText(userConfigState);
        await fetchFrontendConfig().catch(() => null);
        await fetchRuntimeStatus().catch(() => null);
        if (!canUseVoiceMode()) {
            setTextMode();
        } else if (isVoiceMode) {
            voiceInputText.textContent = "点击开始语音提问";
        }
        setUserConfigFeedback("新的配置已经写入本机文件，并重新应用到当前服务。运行状态和后续提问都会优先使用这些设置。", "success");
        return userConfigState;
    } finally {
        if (saveButton) {
            saveButton.disabled = false;
            saveButton.textContent = "保存并应用";
        }
    }
}

async function refreshKnowledgeDocs(options = {}) {
    const { silent = false } = options;
    const response = await fetch(`${window.location.origin}/kb/list`);
    if (!response.ok) {
        throw new Error(`获取教材列表失败 ${response.status}`);
    }
    const data = await response.json();
    renderKnowledgeDocs(data);
    runtimeStatus.knowledgeDocuments = data.length;
    describeRuntimeStatus();
    if (!silent && data.length > 0) {
        updateKnowledgeStatus(`已接入 ${data.length} 份资料，可随时开启教材增强。`);
    }
    return data;
}

async function uploadKnowledgeDocument() {
    const fileInput = getKnowledgeFileInput();
    const uploadButton = getParentElement("uploadKnowledgeButton");
    if (!fileInput || !fileInput.files || !fileInput.files.length) {
        addMessage("请先选择一份资料文件，再开始上传。", false, true);
        return;
    }

    const selectedFile = fileInput.files[0];
    const fileName = selectedFile.name || "";
    const lowerName = fileName.toLowerCase();
    if (selectedFile.size === 0) {
        addMessage("当前资料文件为空，请换一份有实际内容的 txt、md 或 pdf 文件。", false, true);
        return;
    }
    if (selectedFile.size > DEFAULT_KB_MAX_UPLOAD_BYTES) {
        addMessage("当前资料文件过大，请控制在 10 MB 以内再上传。", false, true);
        return;
    }
    if (lowerName.endsWith(".pdf") && !runtimeStatus.pdfSupported) {
        addMessage("当前环境尚未启用 PDF 解析，请先上传 txt 或 md 文件。", false, true);
        return;
    }

    const formData = new FormData();
    formData.append("file", selectedFile);
    formData.append("tag", getKnowledgeTag());
    formData.append("subject", getKnowledgeSubject());
    formData.append("grade", "");
    formData.append("chapter", "");

    if (uploadButton) {
        uploadButton.disabled = true;
        uploadButton.textContent = "上传中...";
    }

    try {
        const response = await fetch(`${window.location.origin}/kb/upload`, {
            method: "POST",
            body: formData,
        });
        if (!response.ok) {
            let detail = "上传失败";
            try {
                const errorPayload = await response.json();
                detail = errorPayload.detail || detail;
            } catch (error) {
                detail = `${detail} ${response.status}`;
            }
            throw new Error(detail);
        }

        const payload = await response.json();
        fileInput.value = "";
        await fetchRuntimeStatus();
        await refreshKnowledgeDocs({ silent: true });
        addMessage(`资料《${payload.file_name || "未命名资料"}》已加入资料库，开启教材增强后会优先引用其中内容。`, false, true);
    } finally {
        if (uploadButton) {
            uploadButton.disabled = false;
            uploadButton.textContent = "上传教材";
        }
    }
}

async function deleteKnowledgeDocument(docId) {
    const response = await fetch(`${window.location.origin}/kb/${docId}`, {
        method: "DELETE",
    });
    if (!response.ok) {
        throw new Error(`移除资料失败 ${response.status}`);
    }
    await fetchRuntimeStatus();
    await refreshKnowledgeDocs({ silent: true });
    addMessage("资料已移除，后续回答将不再引用这份内容。", false, true);
}

async function ensureSession() {
    if (currentSessionId) {
        return currentSessionId;
    }
    const data = await createSession();
    return data.session_id;
}

async function resetCurrentSession() {
    await user_abort();
    if (!currentSessionId) {
        await createSession({ resetView: true });
        setAssistantStatus("idle");
        return;
    }

    const response = await fetch(`${window.location.origin}/session/${currentSessionId}/reset`, {
        method: "POST",
    });
    if (!response.ok) {
        throw new Error(`重置会话失败 ${response.status}`);
    }
    const payload = await response.json();
    currentSessionTitle = payload.title || currentSessionId;
    currentSessionPersona = payload.persona || currentSessionPersona;

    renderWelcomeCard();
    addMessage("本轮上下文已清空，你可以从新的问题继续开始。", false, true);
    updateSessionBadge(
        buildSessionBadgeText(
            currentSessionId,
            getPersonaDisplayLabel(currentSessionPersona),
            currentSessionTitle
        )
    );
    await fetchRuntimeStatus();
    await refreshSessionList({ silent: true });
    setAssistantStatus("idle");
}

async function running_audio_recorder() {
    const module = getDigitalHumanModule();
    if (!module) {
        addMessage("数字人画面仍在准备中，请稍后再试语音输入。", false, true);
        voiceInputText.textContent = "画面准备中";
        setAssistantStatus("idle");
        return;
    }

    const recorderReady = await ensureVoiceRecorderReady();
    if (!recorderReady) {
        setTextMode();
        voiceInputText.textContent = "语音待开启";
        return;
    }

    const roundGeneration = voiceRoundGeneration;
    await asr_audio_recorder.start(async (pcmData) => {
        if (roundGeneration !== voiceRoundGeneration) {
            return;
        }
        if (!(pcmData instanceof Int16Array) || pcmData.length === 0) {
            return;
        }

        last_3_voice_samples.push(pcmData);
        if (last_3_voice_samples.length > 3) {
            last_3_voice_samples = last_3_voice_samples.slice(-3);
        }

        const uint8Data = new Uint8Array(
            pcmData.buffer,
            pcmData.byteOffset,
            pcmData.byteLength
        );
        const arrayBufferPtr = module._malloc(uint8Data.byteLength);
        module.HEAPU8.set(uint8Data, arrayBufferPtr);

        const speech_score = module._getAudioVad(arrayBufferPtr, uint8Data.byteLength);
        module._free(arrayBufferPtr);

        const current_time = Date.now();
        if (speech_score > 0.5) {
            if (!ws || ws.readyState !== WebSocket.OPEN) {
                await asr_realtime_ws();
            }
            if (roundGeneration !== voiceRoundGeneration) {
                return;
            }
            if (!isRecording) {
                isRecording = true;
                voiceInputText.textContent = "正在聆听";
                if (last_3_voice_samples.length >= 2) {
                    const firstChunk = pcmChunkToArrayBuffer(last_3_voice_samples[0]);
                    const secondChunk = pcmChunkToArrayBuffer(last_3_voice_samples[1]);
                    if (ws && ws.readyState === WebSocket.OPEN && firstChunk) {
                        ws.send(firstChunk);
                    }
                    if (ws && ws.readyState === WebSocket.OPEN && secondChunk) {
                        ws.send(secondChunk);
                    }
                }
            }
            const currentChunk = pcmChunkToArrayBuffer(pcmData);
            if (ws && ws.readyState === WebSocket.OPEN && currentChunk) {
                ws.send(currentChunk);
            }
            last_voice_time = current_time;
        } else if (isRecording) {
            if (last_voice_time && (current_time - last_voice_time) > VAD_SILENCE_DURATION) {
                isRecording = false;
                last_voice_time = null;
                voiceInputText.textContent = "正在整理问题";
                await asr_audio_recorder.stop();
                if (ws && ws.readyState === WebSocket.OPEN) {
                    ws.send("vad");
                }
            } else {
                const currentChunk = pcmChunkToArrayBuffer(pcmData);
                if (ws && ws.readyState === WebSocket.OPEN && currentChunk) {
                    ws.send(currentChunk);
                }
            }
        }
    });
}

async function start_new_round(options = {}) {
    const { autoRecord = false } = options;
    voiceRoundGeneration += 1;
    isRecording = false;
    isNewASR = true;
    asr_input_text = "";
    last_voice_time = null;
    last_3_voice_samples = [];

    if (!isVoiceMode) {
        setAssistantStatus("idle");
        return;
    }

    voiceInputText.textContent = autoRecord ? "正在聆听，请开始说话" : "点击开始语音提问";
    setAssistantStatus(autoRecord ? "listening" : "idle");

    if (autoRecord) {
        if (!canUseVoiceMode() || !(await ensureVoiceRecorderReady({ silent: true }))) {
            setTextMode();
            addMessage(`${getVoiceUnavailableMessage()} 当前已切换到文字提问。`, false, true);
            return;
        }
        if (!ws) {
            await asr_realtime_ws();
        }
        await running_audio_recorder();
    }
}

async function asr_realtime_ws() {
    try {
        if (ws && ws.readyState !== WebSocket.CLOSED) {
            ws.close();
        }

        ws = new WebSocket(getAsrWebsocketUrl());
        const connectionPromise = new Promise((resolve, reject) => {
            ws.onopen = () => {
                voiceRuntime.reason = "";
                resolve();
            };

            ws.onerror = (error) => {
                reject(error);
            };
        });

        ws.onmessage = async (event) => {
            const data = JSON.parse(event.data);
            if (data.idx === -1) {
                if (data.text && !asr_input_text.trim()) {
                    addMessage(data.text, false, true);
                    voiceInputText.textContent = "当前使用文字提问";
                    setAssistantStatus("idle");
                    return;
                }
                if (asr_input_text.trim()) {
                    await sendTextMessage(asr_input_text, { showUserBubble: false });
                }
                return;
            }

            const text = data.text || "";
            if (text) {
                asr_input_text = text;
                addMessage(text, true, isNewASR, true);
                isNewASR = false;
            }
        };

        ws.onclose = () => {
            ws = null;
        };

        await connectionPromise;
    } catch (error) {
        ws = null;
        voiceRuntime.reason = "语音通道暂时不可用，请稍后重试或切换到文字模式。";
        addMessage("语音通道暂时不可用，请先切换到文字提问。", false, true);
        voiceInputText.textContent = "语音待开启";
        setAssistantStatus("idle");
        throw error;
    }
}

async function handleResponseStream(responseBody) {
    const reader = responseBody.getReader();
    const decoder = new TextDecoder();

    try {
        while (true) {
            const { done, value } = await reader.read();
            if (done) {
                return;
            }
            const chunk = decoder.decode(value, { stream: true });
            sse_data_buffer += chunk;
            const chunks = sse_data_buffer.split("\n");

            for (let i = 0; i < chunks.length - 1; i++) {
                if (!chunks[i].trim()) {
                    continue;
                }
                try {
                    const data = JSON.parse(chunks[i]);
                    if (data.session_id) {
                        currentSessionId = data.session_id;
                    }
                    if (data.text) {
                        addMessage(data.text, false, sse_startpoint);
                        sse_startpoint = false;
                    }

                    if (data.audio) {
                        const audioUint8Array = base64ToUint8Array(data.audio);
                        audioQueue.push(audioUint8Array);
                        if (!isPlaying) {
                            setAssistantStatus("speaking");
                        }
                    }

                    if (data.endpoint && data.sources && data.sources.length) {
                        addMessage(formatSourcesText(data.sources), false, false);
                    }

                    sse_endpoint = Boolean(data.endpoint);
                    playAudio();
                } catch (error) {
                    console.error("Error parsing chunk:", error);
                }
            }
            sse_data_buffer = chunks[chunks.length - 1];
        }
    } catch (error) {
        console.error("流处理异常:", error);
    }
}

async function sendTextMessage(inputValue, options = {}) {
    const { showUserBubble = false } = options;
    const message = (inputValue || "").trim();

    if (!message) {
        if (isVoiceMode) {
            await start_new_round({ autoRecord: true });
        }
        return;
    }

    if (showUserBubble) {
        addMessage(message, true, true);
    }

    await ensureSession();

    sendButton.innerHTML = '<i class="material-icons">stop</i>';
    initAudioContext();
    sse_controller = new AbortController();
    sse_startpoint = true;
    sse_endpoint = false;
    sse_data_buffer = "";
    textInput.value = "";
    setAssistantStatus("thinking");

    const knowledgeOptions = getKnowledgeRequestOptions();
    const requestBody = {
        input_mode: "text",
        prompt: message,
        voice_id: getSelectedVoiceId(),
        voice_speed: "",
        session_id: currentSessionId,
        persona: getSelectedPersona(),
        teaching_mode: isTeachingModeEnabled(),
        ...knowledgeOptions,
    };

    updateSessionBadge(
        buildSessionBadgeText(
            currentSessionId,
            getSelectedPersonaLabel(),
            currentSessionTitle || message
        )
    );

    try {
        const response = await fetch(getDialogApiUrl(), {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(requestBody),
            signal: sse_controller.signal,
        });

        if (!response.ok) {
            throw new Error(`HTTP错误 ${response.status}`);
        }
        await handleResponseStream(response.body);
        await syncCurrentSessionSummary();
        await fetchRuntimeStatus();
        await refreshSessionList({ silent: true });
    } catch (error) {
        if (error.name === "AbortError") {
            console.log("请求中止");
        } else {
            console.error("请求错误:", error);
            addMessage("当前请求没有成功返回，请稍后再试一次。", false, true);
        }
        await finishAssistantTurn();
    }
}

function base64ToUint8Array(base64) {
    const byteCharacters = atob(base64);
    const byteNumbers = new Uint8Array(byteCharacters.length);
    for (let i = 0; i < byteCharacters.length; i++) {
        byteNumbers[i] = byteCharacters.charCodeAt(i);
    }
    return byteNumbers;
}

async function finishAssistantTurn() {
    sendButton.innerHTML = '<i class="material-icons">send</i>';
    sse_controller = null;
    sse_endpoint = false;
    sse_data_buffer = "";
    audioPlaybackGeneration += 1;
    setDigitalHumanPlaybackState(false, 0);
    if (isVoiceMode && canUseVoiceMode()) {
        isRecording = false;
        voiceInputText.textContent = "点击继续语音提问";
        setAssistantStatus("idle");
    } else {
        setAssistantStatus("idle");
    }
}

async function user_abort() {
    voiceRoundGeneration += 1;
    audioPlaybackGeneration += 1;
    if (isVoiceMode) {
        try {
            await asr_audio_recorder.stop();
        } catch (error) {
            console.debug("Recorder stop skipped:", error);
        }
        if (ws) {
            ws.close();
            ws = null;
        }
    }
    isRecording = false;
    asr_input_text = "";
    last_voice_time = null;
    last_3_voice_samples = [];

    if (sse_controller) {
        sse_controller.abort();
        sse_controller = null;
    }
    if (currentAudioSource) {
        try {
            currentAudioSource.onended = null;
            currentAudioSource.stop(0);
        } catch (error) {
            console.debug("Audio source stop skipped:", error);
        }
        try {
            currentAudioSource.disconnect();
        } catch (error) {
            console.debug("Audio source disconnect skipped:", error);
        }
        currentAudioSource = null;
    }
    if (audioContext && audioContext.state !== "closed") {
        await audioContext.close().catch(() => null);
    }
    audioContext = null;
    const module = getDigitalHumanModule();
    if (module) {
        module._clearAudio();
    }
    audioQueue = [];
    isPlaying = false;
    setDigitalHumanPlaybackState(false, 0);
    sendButton.innerHTML = '<i class="material-icons">send</i>';
    voiceInputText.textContent = "点击开始语音提问";
    setAssistantStatus("idle");
}

async function playAudio() {
    if (isPlaying) {
        return;
    }

    if (audioQueue.length > 0) {
        if (!audioContext || audioContext.state === "closed") {
            initAudioContext();
        }
        if (!audioContext) {
            return;
        }

        const arrayBuffer = audioQueue.shift();
        const playbackGeneration = audioPlaybackGeneration;
        isPlaying = true;
        setAssistantStatus("speaking");
        const module = getDigitalHumanModule();

        if (module) {
            const view = new Uint8Array(arrayBuffer);
            const arrayBufferPtr = module._malloc(arrayBuffer.byteLength);
            module.HEAPU8.set(view, arrayBufferPtr);
            module._setAudioBuffer(arrayBufferPtr, arrayBuffer.byteLength);
            module._free(arrayBufferPtr);
        }

        const rawBuffer = arrayBuffer.buffer.slice(
            arrayBuffer.byteOffset,
            arrayBuffer.byteOffset + arrayBuffer.byteLength
        );
        audioContext.decodeAudioData(
            rawBuffer,
            (audioBuffer) => {
                if (!audioContext || audioContext.state === "closed" || playbackGeneration !== audioPlaybackGeneration) {
                    isPlaying = false;
                    setDigitalHumanPlaybackState(false, 0);
                    return;
                }
                const source = audioContext.createBufferSource();
                currentAudioSource = source;
                source.buffer = audioBuffer;
                source.connect(audioContext.destination);
                setDigitalHumanPlaybackState(true, audioBuffer.duration * 1000);
                source.start(0);
                source.onended = async () => {
                    if (currentAudioSource === source) {
                        currentAudioSource = null;
                    }
                    isPlaying = false;
                    setDigitalHumanPlaybackState(false, 0);
                    if (playbackGeneration !== audioPlaybackGeneration) {
                        return;
                    }
                    await playAudio();
                };
            },
            async (error) => {
                console.error("Decode audio error", error);
                if (playbackGeneration !== audioPlaybackGeneration) {
                    return;
                }
                if (currentAudioSource) {
                    try {
                        currentAudioSource.disconnect();
                    } catch (disconnectError) {
                        console.debug("Audio source cleanup skipped:", disconnectError);
                    }
                    currentAudioSource = null;
                }
                isPlaying = false;
                setDigitalHumanPlaybackState(false, 0);
                await playAudio();
            }
        );
    } else if (sse_endpoint) {
        setDigitalHumanPlaybackState(false, 0);
        await finishAssistantTurn();
    }
}

async function bindDemoControls() {
    const newSessionButton = getParentElement("newSessionButton");
    const resetSessionButton = getParentElement("resetSessionButton");
    const saveUserConfigButton = getParentElement("saveUserConfigButton");
    const reloadUserConfigButton = getParentElement("reloadUserConfigButton");
    const personaDropdown = getParentElement("personaDropdown");
    const teachingModeToggle = getParentElement("teachingModeToggle");
    const useKnowledgeToggle = getParentElement("useKnowledgeToggle");
    const uploadKnowledgeButton = getParentElement("uploadKnowledgeButton");
    const refreshKnowledgeButton = getParentElement("refreshKnowledgeButton");

    if (newSessionButton) {
        newSessionButton.onclick = async () => {
            try {
                await user_abort();
                await createSession({ resetView: true });
                await fetchRuntimeStatus();
            } catch (error) {
                addMessage("创建新会话失败，请稍后再试。", false, true);
            }
        };
    }

    if (resetSessionButton) {
        resetSessionButton.onclick = async () => {
            try {
                await resetCurrentSession();
            } catch (error) {
                addMessage("清空记忆失败，请稍后再试。", false, true);
            }
        };
    }

    if (saveUserConfigButton) {
        saveUserConfigButton.onclick = async () => {
            try {
                await user_abort();
                await saveCurrentUserConfig();
            } catch (error) {
                setUserConfigFeedback("保存配置时出错，请检查地址和密钥格式后重试。", "error");
                addMessage("配置保存失败，请检查填写内容后重试。", false, true);
            }
        };
    }

    if (reloadUserConfigButton) {
        reloadUserConfigButton.onclick = async () => {
            try {
                await fetchUserConfig();
            } catch (error) {
                addMessage("重新读取配置失败，请稍后刷新页面重试。", false, true);
            }
        };
    }

    if (personaDropdown) {
        personaDropdown.onchange = () => {
            updateSessionBadge(
                buildSessionBadgeText(
                    currentSessionId || "未创建",
                    getSelectedPersonaLabel(),
                    currentSessionTitle || currentSessionId || "新会话"
                )
            );
            const parentWindow = getParentWindow();
            if (parentWindow && typeof parentWindow.updateAvatarRoleCopy === "function") {
                parentWindow.updateAvatarRoleCopy();
            }
        };
    }

    if (teachingModeToggle) {
        teachingModeToggle.onchange = () => {
            const suffix = teachingModeToggle.checked ? "课堂模式已开启" : "课堂模式已关闭";
            updateSessionBadge(
                `${buildSessionBadgeText(
                    currentSessionId || "未创建",
                    getSelectedPersonaLabel(),
                    currentSessionTitle || currentSessionId || "新会话"
                )} · ${suffix}`
            );
            const parentWindow = getParentWindow();
            if (parentWindow && typeof parentWindow.updateAvatarRoleCopy === "function") {
                parentWindow.updateAvatarRoleCopy();
            }
        };
    }

    if (useKnowledgeToggle) {
        useKnowledgeToggle.onchange = () => {
            const enabled = useKnowledgeToggle.checked;
            const statusText = enabled
                ? "教材增强已开启，后续回答会优先结合资料内容。"
                : "教材增强已关闭，后续回答将按通用讲解方式进行。";
            renderKnowledgeToggleState();
            updateKnowledgeStatus(`${getKnowledgeRuntimeSummary()}。${statusText}`);
        };
    }

    if (uploadKnowledgeButton) {
        uploadKnowledgeButton.onclick = async () => {
            try {
                await uploadKnowledgeDocument();
            } catch (error) {
                addMessage(`资料上传失败：${error.message}`, false, true);
            }
        };
    }

    if (refreshKnowledgeButton) {
        refreshKnowledgeButton.onclick = async () => {
            try {
                await fetchRuntimeStatus();
                await refreshKnowledgeDocs();
            } catch (error) {
                addMessage("刷新资料列表失败，请稍后重试。", false, true);
            }
        };
    }

    document.querySelectorAll(".quick-prompt").forEach((button) => {
        button.addEventListener("click", async () => {
            const prompt = button.getAttribute("data-prompt");
            if (!prompt) {
                return;
            }
            await user_abort();
            addMessage(prompt, true, true);
            await sendTextMessage(prompt);
        });
    });
}

document.addEventListener("DOMContentLoaded", async () => {
    if (!window.isSecureContext) {
        alert("本项目使用了 WebCodecs API，请在 localhost 或 HTTPS 环境下运行。");
    }

    bindParentLayoutSync();
    try {
        await fetchUserConfig({ silent: true });
    } catch (error) {
        console.debug("user config fallback", error);
    }
    await fetchFrontendConfig();
    await fetchRuntimeStatus();
    await bindDemoControls();
    renderKnowledgeToggleState();
    try {
        await refreshKnowledgeDocs({ silent: true });
    } catch (error) {
        updateKnowledgeStatus("暂时无法读取资料列表，稍后可以刷新重试。");
    }
    renderWelcomeCard();

    if (canUseVoiceMode()) {
        const recorderReady = await ensureVoiceRecorderReady({ silent: true });
        if (recorderReady) {
            setVoiceMode();
        } else {
            setTextMode();
            updateRuntimeHint(`${getPresentedRuntimeMode()}：${getVoiceUnavailableMessage()}`);
        }
    } else {
        setTextMode();
    }

    try {
        const sessions = await refreshSessionList({ silent: true });
        if (sessions.length) {
            await restoreSession(sessions[0].session_id, { quiet: true });
        } else {
            await createSession();
        }
    } catch (error) {
        updateSessionBadge("会话创建失败，请稍后重试");
        addMessage("会话服务暂时不可用，请刷新页面后重试。", false, true);
    }
});

toggleButton.addEventListener("click", async () => {
    await user_abort();
    if (isVoiceMode) {
        setTextMode();
    } else {
        if (!(await ensureVoiceRecorderReady())) {
            setTextMode();
            return;
        }
        setVoiceMode();
    }
});

voiceInputArea.addEventListener("click", async (event) => {
    event.preventDefault();
    if (!canUseVoiceMode()) {
        addMessage(getVoiceUnavailableMessage(), false, true);
        setTextMode();
        return;
    }
    await user_abort();
    try {
        await start_new_round({ autoRecord: true });
    } catch (error) {
        console.error("voice round failed", error);
    }
});

sendButton.addEventListener("click", async () => {
    const icon = sendButton.querySelector("i.material-icons");
    if (icon && icon.textContent.trim() === "stop") {
        await user_abort();
        return;
    }
    const inputValue = textInput.value.trim();
    if (inputValue) {
        addMessage(inputValue, true, true);
        await sendTextMessage(inputValue);
    }
});

textInput.addEventListener("keypress", async (event) => {
    if (event.key === "Enter") {
        event.preventDefault();
        const inputValue = textInput.value.trim();
        if (inputValue) {
            addMessage(inputValue, true, true);
            await sendTextMessage(inputValue);
        }
    }
});

window.addEventListener("beforeunload", () => {
    if (parentLayoutObserver) {
        parentLayoutObserver.disconnect();
    }
    asr_audio_recorder.destroy().catch(() => null);
});
