import { getApiBase } from "./client";

export interface SSECallbacks {
  /** Fired on every (re)connection. Server replays full history, so consumers should reset stream-derived state. */
  onOpen?: () => void;
  onNodeState: (data: Record<string, unknown>) => void;
  onSandboxLog: (data: Record<string, unknown>) => void;
  onHitlInterrupt: (data: Record<string, unknown>) => void;
  onRunFinished: (data: Record<string, unknown>) => void;
  onError?: (err: Event) => void;
}

export function subscribeRunStream(threadId: string, callbacks: SSECallbacks): () => void {
  const source = new EventSource(`${getApiBase()}/api/v1/runs/${encodeURIComponent(threadId)}/stream`);

  const safeParse = (raw: string): Record<string, unknown> => {
    try {
      return JSON.parse(raw) as Record<string, unknown>;
    } catch {
      return { raw };
    }
  };

  source.onopen = () => {
    callbacks.onOpen?.();
  };

  source.addEventListener("node_state", (event) => {
    callbacks.onNodeState(safeParse((event as MessageEvent<string>).data));
  });
  source.addEventListener("sandbox_log", (event) => {
    callbacks.onSandboxLog(safeParse((event as MessageEvent<string>).data));
  });
  source.addEventListener("hitl_interrupt", (event) => {
    callbacks.onHitlInterrupt(safeParse((event as MessageEvent<string>).data));
  });
  source.addEventListener("run_finished", (event) => {
    callbacks.onRunFinished(safeParse((event as MessageEvent<string>).data));
    source.close();
  });

  source.onerror = (err) => {
    callbacks.onError?.(err);
  };

  return () => {
    source.close();
  };
}
