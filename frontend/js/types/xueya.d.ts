/**
 * Core domain & global ambient type declarations for 星途 (Xingtu) frontend & shared modules.
 * Used with jsconfig.json (`checkJs: true`) for static type checking without requiring a build step.
 */

export {};

declare global {
  interface XueyaSource {
    id: string;
    title: string;
    location?: string;
    quote: string;
    keywords?: string[];
    sample?: boolean;
    url?: string;
    documentId?: string;
    page?: number;
    start?: number;
    end?: number;
  }

  interface XueyaMcpToolCall {
    tool: string;
    status: 'running' | 'ok' | 'error';
    args?: Record<string, unknown>;
    summary?: string;
    latencyMs?: number;
    error?: string;
  }

  interface XueyaMessage {
    id?: string;
    role: 'user' | 'ai';
    text: string;
    title?: string;
    sources?: XueyaSource[];
    mcpCalls?: XueyaMcpToolCall[];
    trace?: XueyaMcpToolCall[];
    reasoning?: string;
    pending?: boolean;
    error?: boolean;
    createdAt?: string;
    artifacts?: Record<string, unknown>;
  }

  interface XueyaQuestion {
    id: string;
    topic: string;
    sourceId: string;
    prompt?: string;
    options?: string[];
    answer?: number;
  }

  interface XueyaAnswerRecord {
    questionId: string;
    correct: boolean;
    createdAt?: string;
  }

  interface XueyaLearningContext {
    library: XueyaSource[];
    questions: XueyaQuestion[];
    records: XueyaAnswerRecord[];
    baseDate: string;
    examDate: string;
    minutes: number;
    previousSourceIds: string[];
  }

  interface XueyaLearningAPI {
    documents: unknown[];
    sources: XueyaSource[];
    questions: XueyaQuestion[];
    memoryInterval(wrongCount: number): number;
    memoryCards(records: XueyaAnswerRecord[], base?: string, pool?: XueyaQuestion[]): unknown[];
    today(): string;
    validDate(value: string): boolean;
    addDays(value: string, n: number): string;
    daysUntil(date: string, base?: string): number | null;
    wrongQuestions(records: XueyaAnswerRecord[], pool?: XueyaQuestion[]): XueyaQuestion[];
    buildPlan(examDate: string, minutes: number, records: XueyaAnswerRecord[], base?: string, pool?: XueyaQuestion[]): unknown[];
    [key: string]: unknown;
  }

  interface Window {
    XueyaCourse?: { documents: unknown[]; sources: XueyaSource[]; questions: XueyaQuestion[] };
    XueyaRag?: Record<string, unknown>;
    XueyaLocalAnswer?: Record<string, unknown>;
    XueyaLearning?: XueyaLearningAPI;
    XueyaSSE?: {
      readSSE(stream: ReadableStream<Uint8Array>, options?: { signal?: AbortSignal }): AsyncGenerator<string, void, unknown>;
    };
    XueyaContext?: {
      CONTEXT_LIMITS: Readonly<{ sources: number; quote: number; questions: number; records: number }>;
      normalizeContext(input?: Record<string, unknown>): XueyaLearningContext;
    };
    XueyaTasks?: {
      conversationReply(question: string, mode?: string): string | null;
      routeTask(question: string, mode?: string): string;
      requiresCourseEvidence(question: string, mode?: string): boolean;
      refersToPrevious(question: string): boolean;
      [key: string]: unknown;
    };
    XueyaMCPTrace?: {
      render(message: { mcpCalls?: XueyaMcpToolCall[]; trace?: XueyaMcpToolCall[] }): string;
      renderInline(calls: XueyaMcpToolCall[]): string;
    };
    XueyaPlatform?: Record<string, unknown>;
    XueyaRich?: { escape(input: unknown): string; [key: string]: unknown };
    XueyaAsk?: (question: string) => unknown;
    toast?: (text: string, options?: Record<string, unknown>) => unknown;
  }
}
