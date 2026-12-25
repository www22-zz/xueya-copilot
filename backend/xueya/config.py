"""Environment is read only by the host; never sent to the frontend."""
from dataclasses import dataclass
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[2]
# Bumped together with the inline constant in frontend/index.html. A stale page
# compares this against /api/health and reloads once after a deployment.
UI_BUILD = '2026-12-21-qa-audit-1'


@dataclass(frozen=True)
class Config:
    root: Path = ROOT
    data_dir: Path = ROOT / ".xueya-data"
    port: int = 4173
    api_key: str = ""
    tavily_api_key: str = ""
    base_url: str = "https://opencode.ai/inference/go/openai/v1"
    model: str = "deepseek-v4.1-flash"
    session_id: str = "xueya-copilot"
    # Audio/TTS stays on a separately configured native-audio provider; model IDs
    # below are external provider identifiers and are intentionally kept as-is.
    # Text models use the main DeepSeek endpoint above.
    audio_base_url: str = ""
    audio_api_key: str = ""
    audio_model: str = "mimo-v2.5-tts"
    asr_model: str = "mimo-v2.5-asr"
    # Image understanding/analysis uses a separately configured vision provider;
    # its model IDs are external provider identifiers.
    image_base_url: str = ""
    image_api_key: str = ""
    image_model: str = "mimo-v2.6-flash"
    # Native Kimi video input on OpenCode, with the existing ASR and text model.
    video_base_url: str = ""
    video_api_key: str = ""
    video_model: str = "kimi-k3.1-pro"
    api_slots: int = 2
    platform_enabled: bool = True
    auto_import_demo: bool = False
    auto_import_stack: bool = False
    auto_import_corpus: bool = False
    preserve_legacy_data: bool = False
    rag_general_fallback: bool = False
    tool_timeout: float = 5.0
    max_output_tokens: int = 4096
    # Host-owned answer-latency controls. Dataclass defaults keep the legacy
    # behavior for callers that build Config directly (tests/tools);
    # load_config() below opts the running host into the faster values unless
    # the operator overrides them in .env.
    answer_output_tokens: int = 4096
    # Independent total deadline for streaming model generation. Tool/reviewer
    # calls may pass their own shorter timeout explicitly; cancellation and the
    # provider read timeout remain enforced.
    stream_timeout_seconds: float = 60.0
    retrieval_limit: int = 6
    review_shards: int = 2
    review_shard_min_claims: int = 4
    answer_repair_enabled: bool = False
    answer_repair_tokens: int = 1024
    draft_streaming: bool = False
    early_review: bool = False
    early_review_failfast: bool = False
    api_queue_timeout: float = 0.0
    answer_cache_ttl: int = 0
    planner_thinking_disabled: bool = False
    answer_thinking_disabled: bool = False
    # Explicit provider capability for the answer-level thinking field:
    # 'enabled' only after checking the upstream API; 'unknown' never pretends
    # that omitting the field enables reasoning.
    answer_thinking_capability: str = "unknown"
    prose_review: bool = True
    general_route_min_score: float = 0.0
    run_model_calls: int = 10
    run_tool_calls: int = 12
    run_output_tokens: int = 32768
    run_timeout: float = 300.0
    run_budget_cny: str = '0'
    input_cny_per_million: str = '0'
    output_cny_per_million: str = '0'
    agent_planning_enabled: bool = True
    agent_max_rounds: int = 8
    agent_max_replans: int = 2
    agent_no_progress_limit: int = 2
    agent_decision_tokens: int = 1536
    agent_durable_enabled: bool = True
    agent_interactive_enabled: bool = True
    agent_rollout_percent: int = 100
    # Local access protection for billable AI/parse endpoints. Tests constructing
    # Config directly keep the legacy no-token behavior; the production host opts in
    # through XUEYA_REQUIRE_LOCAL_TOKEN (see load_config).
    require_local_token: bool = False
    # Stage-01 catalog schema/API are opt-in until the production migration is approved.
    catalog_enabled: bool = False
    # Performance switches default off for compatibility; opt in in an
    # isolated environment or after explicit production approval.
    retrieval_snapshot_cache: bool = False
    retrieval_parallel: bool = False
    embedding_query_cache: bool = False
    embedding_query_cache_ttl: float = 600.0
    embedding_query_cache_max_entries: int = 128
    embedding_connection_reuse: bool = False
    evidence_version_fastpath: bool = False
    text_reserved_slots: int = 0
    # Opt-in model-decided on-demand RAG (native tools + tool_choice=auto).
    # Default off: legacy retrieve-then-answer remains the production default.
    qa_auto_rag: bool = False

    def __post_init__(self):
        from .common import require
        from .execution_budget import decimal_setting
        require(type(self.auto_import_demo) is bool, 'INVALID_DEMO_IMPORT_CONFIG')
        require(type(self.preserve_legacy_data) is bool, 'INVALID_PRESERVATION_CONFIG')
        require(type(self.rag_general_fallback) is bool, 'INVALID_GENERAL_FALLBACK_CONFIG')
        for value in (self.max_output_tokens, self.run_model_calls, self.run_tool_calls, self.run_output_tokens):
            require(type(value) is int and value > 0, 'AI_INVALID_BUDGET_CONFIG')
        import math
        require(math.isfinite(self.run_timeout) and self.run_timeout > 0, 'AI_INVALID_BUDGET_CONFIG')
        require(math.isfinite(self.stream_timeout_seconds) and 5 <= self.stream_timeout_seconds <= 600, 'AI_INVALID_BUDGET_CONFIG')
        for value in (self.run_budget_cny, self.input_cny_per_million, self.output_cny_per_million):
            decimal_setting(value)
        require(type(self.agent_planning_enabled) is bool, 'AI_INVALID_BUDGET_CONFIG')
        require(type(self.agent_max_rounds) is int and 1 <= self.agent_max_rounds <= 24, 'AI_INVALID_BUDGET_CONFIG')
        require(type(self.agent_max_replans) is int and 0 <= self.agent_max_replans <= 4, 'AI_INVALID_BUDGET_CONFIG')
        require(type(self.agent_no_progress_limit) is int and 1 <= self.agent_no_progress_limit <= 4, 'AI_INVALID_BUDGET_CONFIG')
        require(type(self.agent_decision_tokens) is int and 1 <= self.agent_decision_tokens <= 16384, 'AI_INVALID_BUDGET_CONFIG')
        require(type(self.agent_durable_enabled) is bool and type(self.agent_interactive_enabled) is bool, 'AI_INVALID_BUDGET_CONFIG')
        require(type(self.agent_rollout_percent) is int and 0 <= self.agent_rollout_percent <= 100, 'AI_INVALID_BUDGET_CONFIG')
        require(type(self.answer_output_tokens) is int and 256 <= self.answer_output_tokens <= 16384, 'AI_INVALID_BUDGET_CONFIG')
        require(type(self.retrieval_limit) is int and 1 <= self.retrieval_limit <= 6, 'AI_INVALID_BUDGET_CONFIG')
        require(type(self.review_shards) is int and 1 <= self.review_shards <= 3, 'AI_INVALID_BUDGET_CONFIG')
        require(type(self.review_shard_min_claims) is int and 1 <= self.review_shard_min_claims <= 12, 'AI_INVALID_BUDGET_CONFIG')
        require(type(self.answer_repair_tokens) is int and 256 <= self.answer_repair_tokens <= 4096, 'AI_INVALID_BUDGET_CONFIG')
        require(type(self.answer_cache_ttl) is int and 0 <= self.answer_cache_ttl <= 604800, 'AI_INVALID_BUDGET_CONFIG')
        require(math.isfinite(self.api_queue_timeout) and 0 <= self.api_queue_timeout <= 60, 'AI_INVALID_BUDGET_CONFIG')
        for value in (self.retrieval_snapshot_cache, self.retrieval_parallel,
                      self.embedding_query_cache, self.embedding_connection_reuse,
                      self.evidence_version_fastpath, self.qa_auto_rag):
            require(type(value) is bool, 'AI_INVALID_BUDGET_CONFIG')
        require(math.isfinite(self.embedding_query_cache_ttl) and 0 < self.embedding_query_cache_ttl <= 86400,
                'AI_INVALID_BUDGET_CONFIG')
        require(type(self.embedding_query_cache_max_entries) is int and 0 < self.embedding_query_cache_max_entries <= 4096,
                'AI_INVALID_BUDGET_CONFIG')
        require(type(self.text_reserved_slots) is int and 0 <= self.text_reserved_slots <= self.api_slots,
                'AI_INVALID_BUDGET_CONFIG')
        require(math.isfinite(self.general_route_min_score) and self.general_route_min_score >= 0, 'AI_INVALID_BUDGET_CONFIG')
        for value in (self.answer_repair_enabled, self.draft_streaming, self.early_review, self.early_review_failfast,
                      self.planner_thinking_disabled, self.answer_thinking_disabled, self.prose_review,
                      self.require_local_token, self.catalog_enabled):
            require(type(value) is bool, 'AI_INVALID_BUDGET_CONFIG')
        require(self.answer_thinking_capability in ('enabled', 'disabled', 'unknown'), 'AI_INVALID_BUDGET_CONFIG')


def load_config() -> Config:
    env = dict(os.environ)
    file = ROOT / ".env"
    if file.exists():
        for line in file.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                env.setdefault(key.strip(), value.strip().strip("\"'"))
    key = env.get("DEEPSEEK_API_KEY", "")
    if key == "replace_with_your_key":
        key = ""
    audio_key = env.get("AUDIO_API_KEY", "").strip()
    if audio_key == "replace_with_your_key":
        audio_key = ""
    audio_base = env.get("AUDIO_BASE_URL", "").strip()
    return Config(data_dir=Path(env.get("XUEYA_DATA_DIR", ROOT / ".xueya-data")).resolve(),
                  port=int(env.get("PORT", 4173)), api_key=key,
                  tavily_api_key=env.get("TAVILY_API_KEY", "").strip("\"'"),
                  base_url=env.get("DEEPSEEK_BASE_URL", Config.base_url), model=env.get("DEEPSEEK_MODEL", Config.model),
                  session_id=env.get("DEEPSEEK_SESSION_ID", Config.session_id),
                  # Audio/TTS/ASR must never inherit the text provider key or base URL;
                  # leaving AUDIO_API_KEY empty disables external audio cleanly.
                  audio_base_url=audio_base,
                  audio_api_key=audio_key,
                  audio_model=env.get("AUDIO_MODEL", Config.audio_model),
                  asr_model=env.get("ASR_MODEL", Config.asr_model),
                  # Image chat needs an explicit vision-capable provider.  Never inherit
                  # the text/audio gateway just because it has a key; the capability
                  # check and the provider actually used must be the same.
                  image_base_url=env.get("IMAGE_BASE_URL", "").strip(),
                  image_api_key=env.get("IMAGE_API_KEY", "").strip(),
                  image_model=env.get("IMAGE_MODEL", Config.image_model),
                  video_base_url=env.get("VIDEO_BASE_URL", "").strip(),
                  video_api_key=env.get("VIDEO_API_KEY", "").strip(),
                  video_model=env.get("VIDEO_MODEL", Config.video_model),
                  api_slots=max(1, min(8, int(env.get("API_MAX_CONCURRENT", 4)))),
                  platform_enabled=env.get("XUEYA_PLATFORM_ENABLED", "1") != "0",
                  auto_import_demo=env.get('XUEYA_AUTO_IMPORT_DEMO', '0') == '1',
                  auto_import_stack=env.get('XUEYA_AUTO_IMPORT_STACK', '1') == '1',
                  auto_import_corpus=env.get('XUEYA_AUTO_IMPORT_CORPUS', '1') == '1',
                  preserve_legacy_data=env.get('XUEYA_PRESERVE_LEGACY_DATA', '0') == '1',
                  rag_general_fallback=env.get('AI_RAG_GENERAL_FALLBACK', '0') == '1',
                  tool_timeout=max(.05, min(60, float(env.get("MCP_TOOL_TIMEOUT_MS", 5000))/1000)),
                  max_output_tokens=int(env.get('AI_MAX_OUTPUT_TOKENS', 4096)),
                  answer_output_tokens=max(256, min(16384, int(env.get('AI_ANSWER_OUTPUT_TOKENS', '3072')))),
                  stream_timeout_seconds=max(5.0, min(600.0, float(env.get('AI_STREAM_TIMEOUT_SECONDS', '60')))),
                  retrieval_limit=max(1, min(6, int(env.get('AI_ANSWER_SOURCE_LIMIT', '4')))),
                  review_shards=max(1, min(3, int(env.get('AI_REVIEW_SHARDS', '2')))),
                  review_shard_min_claims=max(1, min(12, int(env.get('AI_REVIEW_SHARD_MIN_CLAIMS', '4')))),
                  answer_repair_enabled=env.get('AI_ANSWER_REPAIR', '1') == '1',
                  answer_repair_tokens=max(256, min(4096, int(env.get('AI_ANSWER_REPAIR_TOKENS', '1024')))),
                  draft_streaming=env.get('AI_DRAFT_STREAMING', '1') == '1',
                  early_review=env.get('AI_EARLY_REVIEW', '1') == '1',
                  early_review_failfast=env.get('AI_EARLY_REVIEW_FAILFAST', '1') == '1',
                  api_queue_timeout=max(0.0, min(60.0, float(env.get('AI_API_QUEUE_TIMEOUT_SECONDS', '12')))),
                  answer_cache_ttl=max(0, min(604800, int(env.get('AI_ANSWER_CACHE_TTL_SECONDS', '86400')))),
                  planner_thinking_disabled=env.get('AI_PLANNER_NO_THINKING', '1') == '1',
                  answer_thinking_disabled=env.get('AI_ANSWER_NO_THINKING', '0') == '1',
                  answer_thinking_capability=str(env.get('AI_THINKING_CAPABILITY', 'unknown')).strip().lower() or 'unknown',
                  prose_review=env.get('AI_PROSE_REVIEW', '0') == '1',
                  general_route_min_score=max(0.0, float(env.get('AI_GENERAL_ROUTE_MIN_SCORE', '0'))),
                  run_model_calls=int(env.get('AI_RUN_MAX_MODEL_CALLS', 10)),
                  run_tool_calls=int(env.get('AI_RUN_MAX_TOOL_CALLS', 12)),
                  run_output_tokens=int(env.get('AI_RUN_MAX_OUTPUT_TOKENS', 32768)),
                  run_timeout=float(env.get('AI_RUN_TIMEOUT_SECONDS', 300)),
                  run_budget_cny=env.get('AI_RUN_BUDGET_CNY', '0'),
                  input_cny_per_million=env.get('AI_INPUT_CNY_PER_MILLION', '0'),
                  output_cny_per_million=env.get('AI_OUTPUT_CNY_PER_MILLION', '0'),
                  agent_planning_enabled=env.get('AI_AGENT_PLANNING_ENABLED', '1') == '1',
                  agent_max_rounds=int(env.get('AI_AGENT_MAX_ROUNDS', 8)),
                  agent_max_replans=int(env.get('AI_AGENT_MAX_REPLANS', 2)),
                  agent_no_progress_limit=int(env.get('AI_AGENT_NO_PROGRESS_LIMIT', 2)),
                  agent_decision_tokens=int(env.get('AI_AGENT_DECISION_TOKENS', 1536)),
                  agent_durable_enabled=env.get('AI_AGENT_DURABLE_ENABLED', '1') == '1',
                  agent_interactive_enabled=env.get('AI_AGENT_INTERACTIVE_ENABLED', '1') == '1',
                  agent_rollout_percent=int(env.get('AI_AGENT_ROLLOUT_PERCENT', 100)),
                  require_local_token=env.get('XUEYA_REQUIRE_LOCAL_TOKEN', '1') == '1',
                  catalog_enabled=env.get('XUEYA_CATALOG_ENABLED', '1') == '1',
                  retrieval_snapshot_cache=env.get('XUEYA_RETRIEVAL_SNAPSHOT_CACHE', '0') == '1',
                  retrieval_parallel=env.get('XUEYA_RETRIEVAL_PARALLEL', '0') == '1',
                  embedding_query_cache=env.get('XUEYA_EMBEDDING_QUERY_CACHE', '0') == '1',
                  embedding_query_cache_ttl=max(0.1, min(86400.0, float(env.get('XUEYA_EMBEDDING_QUERY_CACHE_TTL_SECONDS', '600')))),
                  embedding_query_cache_max_entries=max(1, min(4096, int(env.get('XUEYA_EMBEDDING_QUERY_CACHE_MAX_ENTRIES', '128')))),
                  embedding_connection_reuse=env.get('XUEYA_EMBEDDING_CONNECTION_REUSE', '0') == '1',
                  evidence_version_fastpath=env.get('XUEYA_EVIDENCE_VERSION_FASTPATH', '0') == '1',
                  text_reserved_slots=max(0, min(8, int(env.get('XUEYA_TEXT_RESERVED_SLOTS', '0')))),
                  qa_auto_rag=env.get('XUEYA_QA_AUTO_RAG', '0') == '1')
