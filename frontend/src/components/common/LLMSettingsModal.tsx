import { useEffect, useId, useRef, useState } from "react";
import { Eye, EyeOff, Loader2, X } from "lucide-react";
import { apiClient } from "../../api/client";
import type { LLMProviderType } from "../../api/types";
import { useRunStore } from "../../stores/useRunStore";
import { SandboxSettingsTab } from "./SandboxSettingsTab";

const PRESETS: { id: string; label: string; baseUrl: string; model: string }[] = [
  { id: "deepseek", label: "DeepSeek", baseUrl: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  { id: "openai", label: "OpenAI", baseUrl: "https://api.openai.com/v1", model: "gpt-4.1-mini" },
  {
    id: "dashscope",
    label: "通义千问",
    baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    model: "qwen-plus",
  },
  { id: "ollama", label: "Ollama 本地", baseUrl: "http://127.0.0.1:11434/v1", model: "qwen2.5-coder:7b" },
];

const isLoopbackUrl = (raw: string) => {
  try {
    const host = new URL(raw).hostname.toLowerCase();
    return host === "localhost" || host === "127.0.0.1" || host === "::1";
  } catch {
    return false;
  }
};

export function LLMSettingsModal() {
  const open = useRunStore((s) => s.settingsOpen);
  const setSettingsOpen = useRunStore((s) => s.setSettingsOpen);
  const backendHealthy = useRunStore((s) => s.backendHealthy);
  const refreshHealth = useRunStore((s) => s.refreshHealth);

  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const titleId = useId();
  const baseUrlId = useId();
  const baseUrlHintId = useId();
  const baseUrlErrorId = useId();
  const modelId = useId();
  const apiKeyId = useId();
  const apiKeyHintId = useId();
  const ghTokenId = useId();

  const [activeTab, setActiveTab] = useState<"llm" | "sandbox">("llm");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);

  const [provider, setProvider] = useState<LLMProviderType>("mock");
  const [baseUrl, setBaseUrl] = useState("https://api.deepseek.com/v1");
  const [model, setModel] = useState("deepseek-chat");
  const [apiKey, setApiKey] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [hasSavedKey, setHasSavedKey] = useState(false);
  const [maskedKey, setMaskedKey] = useState("");
  const [clearKey, setClearKey] = useState(false);
  const [githubToken, setGithubToken] = useState("");
  const [hasSavedGhToken, setHasSavedGhToken] = useState(false);
  const [maskedGhToken, setMaskedGhToken] = useState("");
  const [clearGhToken, setClearGhToken] = useState(false);
  const [secretsEncrypted, setSecretsEncrypted] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  // Sync React open state with native <dialog>.showModal() / .close()
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open) {
      if (!dialog.open) dialog.showModal();
    } else if (dialog.open) {
      dialog.close();
    }
  }, [open]);

  // Light-dismiss fallback only for browsers lacking native closedby="any"
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || "closedBy" in HTMLDialogElement.prototype) return;

    const isOutside = (e: PointerEvent) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    let pressedOutside = false;
    const onDown = (e: PointerEvent) => {
      pressedOutside = isOutside(e);
    };
    const onUp = (e: PointerEvent) => {
      if (pressedOutside && isOutside(e)) dialog.close();
    };
    dialog.addEventListener("pointerdown", onDown);
    dialog.addEventListener("pointerup", onUp);
    return () => {
      dialog.removeEventListener("pointerdown", onDown);
      dialog.removeEventListener("pointerup", onUp);
    };
  }, []);

  // Load current masked settings from backend on open
  useEffect(() => {
    if (!open) return;
    setFeedback(null);
    setApiKey("");
    setShowKey(false);
    setClearKey(false);
    setGithubToken("");
    setClearGhToken(false);

    if (backendHealthy === false) return;
    let cancelled = false;
    setLoading(true);
    apiClient
      .getLLMSettings()
      .then((res) => {
        if (cancelled) return;
        setProvider(res.provider);
        setBaseUrl(res.base_url);
        setModel(res.model);
        setHasSavedKey(res.has_api_key);
        setMaskedKey(res.api_key_masked);
        setHasSavedGhToken(Boolean(res.has_github_token));
        setMaskedGhToken(res.github_token_masked ?? "");
        setSecretsEncrypted(Boolean(res.secrets_encrypted));
      })
      .catch((err) => {
        if (cancelled) return;
        setFeedback({ ok: false, text: err instanceof Error ? err.message : "读取模型设置失败" });
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, backendHealthy]);

  const handleClose = () => {
    const dialog = dialogRef.current;
    if (dialog) dialog.returnValue = "";
    setSettingsOpen(false);
  };

  const handleTest = async () => {
    setFeedback(null);
    setTesting(true);
    try {
      const res = await apiClient.testLLMSettings({
        base_url: baseUrl.trim(),
        model: model.trim(),
        api_key: apiKey.trim() || undefined,
      });
      setFeedback({ ok: res.ok, text: res.message });
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "连接测试失败" });
    } finally {
      setTesting(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setFeedback(null);
    setSaving(true);
    try {
      const res = await apiClient.updateLLMSettings({
        provider,
        base_url: baseUrl.trim(),
        model: model.trim(),
        api_key: clearKey ? undefined : apiKey.trim() || undefined,
        clear_api_key: clearKey,
        github_token: clearGhToken ? undefined : githubToken.trim() || undefined,
        clear_github_token: clearGhToken,
      });
      setHasSavedKey(res.has_api_key);
      setMaskedKey(res.api_key_masked);
      setHasSavedGhToken(Boolean(res.has_github_token));
      setMaskedGhToken(res.github_token_masked ?? "");
      setSecretsEncrypted(Boolean(res.secrets_encrypted));
      setApiKey("");
      setClearKey(false);
      setGithubToken("");
      setClearGhToken(false);
      setFeedback({
        ok: true,
        text: res.provider === "openai_compatible" ? `已保存，当前使用 ${res.model}` : "已切换为模拟引擎",
      });
      void refreshHealth();
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "保存失败" });
    } finally {
      setSaving(false);
    }
  };

  const offline = backendHealthy === false;
  const isRemote = !isLoopbackUrl(baseUrl.trim());
  const inputCls =
    "wb-input w-full rounded-lg border border-white/[0.09] bg-[var(--wb-code)] px-3 py-2 font-mono text-[13px] text-zinc-100 placeholder:text-zinc-600 outline-none transition-colors focus:border-white/[0.28]";

  return (
    <dialog
      ref={dialogRef}
      {...({ closedby: "any" } as Record<string, string>)}
      aria-labelledby={titleId}
      onClose={handleClose}
      className="wb-dialog"
    >
      <div className="rounded-2xl border border-white/[0.09] bg-[#19191d] p-5 shadow-[0_24px_64px_rgba(0,0,0,0.65)]">
        <div className="mb-4 flex items-start justify-between gap-3">
          <div>
            <h1 id={titleId} className="text-[15px] font-medium text-zinc-100">
              工作台设置
            </h1>
            <p className="mt-0.5 text-xs text-zinc-500">
              {activeTab === "llm"
                ? secretsEncrypted
                  ? "密钥已通过 Windows DPAPI 加密保存在本地，界面仅显示脱敏尾号。"
                  : "配置保存在本地后端数据目录，界面仅显示脱敏尾号。"
                : "切换沙箱执行模式、依赖缓存镜像与 Docker 发行版预设。"}
            </p>
          </div>
          <button
            type="button"
            aria-label="关闭设置"
            onClick={handleClose}
            className="rounded-lg p-1.5 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mb-4 flex items-center gap-0.5 rounded-lg bg-white/[0.04] p-0.5 ring-1 ring-white/[0.06]">
          <button
            type="button"
            onClick={() => setActiveTab("llm")}
            className={`flex-1 rounded-md px-3 py-1.5 text-xs transition-colors ${
              activeTab === "llm" ? "bg-white/[0.1] font-medium text-zinc-100" : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            模型与密钥
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("sandbox")}
            className={`flex-1 rounded-md px-3 py-1.5 text-xs transition-colors ${
              activeTab === "sandbox" ? "bg-white/[0.1] font-medium text-zinc-100" : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            沙箱环境
          </button>
        </div>

        {offline && (
          <div className="mb-4 rounded-xl border border-amber-400/20 bg-amber-400/[0.06] px-3.5 py-2.5 text-xs text-amber-200">
            未检测到本地后端服务。请先启动后端后再保存或检测设置。
          </div>
        )}

        {activeTab === "sandbox" ? (
          <SandboxSettingsTab offline={offline} onClose={handleClose} />
        ) : loading ? (
          <div className="flex items-center justify-center gap-2 py-10 text-xs text-zinc-400">
            <Loader2 className="h-4 w-4 animate-spin" /> 读取当前配置…
          </div>
        ) : (
          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            <fieldset className="space-y-2">
              <legend className="text-xs text-zinc-400">运行引擎</legend>
              <div className="grid grid-cols-2 gap-2">
                <label
                  className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-xs transition-colors ${
                    provider === "mock"
                      ? "border-white/[0.2] bg-white/[0.07] text-zinc-100"
                      : "border-white/[0.07] bg-white/[0.02] text-zinc-400 hover:bg-white/[0.04]"
                  }`}
                >
                  <input
                    type="radio"
                    name="provider"
                    value="mock"
                    checked={provider === "mock"}
                    onChange={() => setProvider("mock")}
                    className="accent-zinc-200"
                  />
                  模拟引擎（无需 Key）
                </label>
                <label
                  className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-xs transition-colors ${
                    provider === "openai_compatible"
                      ? "border-white/[0.2] bg-white/[0.07] text-zinc-100"
                      : "border-white/[0.07] bg-white/[0.02] text-zinc-400 hover:bg-white/[0.04]"
                  }`}
                >
                  <input
                    type="radio"
                    name="provider"
                    value="openai_compatible"
                    checked={provider === "openai_compatible"}
                    onChange={() => setProvider("openai_compatible")}
                    className="accent-zinc-200"
                  />
                  真实模型（兼容 OpenAI）
                </label>
              </div>
            </fieldset>

            {provider === "openai_compatible" && (
              <>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="mr-1 text-[11px] text-zinc-500">常用预设</span>
                  {PRESETS.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => {
                        setBaseUrl(p.baseUrl);
                        setModel(p.model);
                        setFeedback(null);
                      }}
                      className={`rounded-md px-2 py-1 text-[11px] transition-colors ${
                        baseUrl.replace(/\/+$/, "") === p.baseUrl
                          ? "bg-white/[0.12] text-zinc-100"
                          : "bg-white/[0.04] text-zinc-400 hover:bg-white/[0.08] hover:text-zinc-200"
                      }`}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>

                <div className="space-y-1.5">
                  <label htmlFor={baseUrlId} className="block text-xs text-zinc-400">
                    Base URL
                  </label>
                  <p id={baseUrlHintId} className="text-[11px] text-zinc-500">
                    兼容 OpenAI 的接口地址，通常以 <code className="font-mono text-zinc-400">/v1</code> 结尾
                  </p>
                  <input
                    id={baseUrlId}
                    name="base_url"
                    type="url"
                    required
                    value={baseUrl}
                    onChange={(e) => setBaseUrl(e.target.value)}
                    aria-describedby={baseUrlHintId}
                    autoCorrect="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    placeholder="https://api.deepseek.com/v1"
                    className={inputCls}
                  />
                  <span id={baseUrlErrorId} className="wb-field-error text-[11px] text-rose-300">
                    请输入以 http:// 或 https:// 开头的合法地址。
                  </span>
                </div>

                <div className="space-y-1.5">
                  <label htmlFor={modelId} className="block text-xs text-zinc-400">
                    模型名称
                  </label>
                  <input
                    id={modelId}
                    name="model"
                    type="text"
                    required
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                    autoCorrect="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    placeholder="deepseek-chat"
                    className={inputCls}
                  />
                </div>

                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <label htmlFor={apiKeyId} className="text-xs text-zinc-400">
                      API Key
                    </label>
                    {hasSavedKey && !clearKey && (
                      <div className="flex items-center gap-2 text-[11px]">
                        <span className="font-mono text-zinc-500">已保存 {maskedKey}</span>
                        <button
                          type="button"
                          onClick={() => setClearKey(true)}
                          className="text-zinc-500 underline-offset-2 hover:text-rose-300 hover:underline"
                        >
                          清除
                        </button>
                      </div>
                    )}
                    {clearKey && (
                      <button
                        type="button"
                        onClick={() => setClearKey(false)}
                        className="text-[11px] text-zinc-400 underline-offset-2 hover:text-zinc-200 hover:underline"
                      >
                        保留原密钥
                      </button>
                    )}
                  </div>
                  <p id={apiKeyHintId} className="text-[11px] text-zinc-500">
                    {hasSavedKey && !clearKey
                      ? "留空则保留已保存的密钥。"
                      : isRemote
                        ? "必填；仅保存在本地后端，不会回传到浏览器。"
                        : "本地回环地址（Ollama/vLLM）可留空。"}
                  </p>
                  <div className="relative">
                    <input
                      id={apiKeyId}
                      name="api_key"
                      type={showKey ? "text" : "password"}
                      value={apiKey}
                      onChange={(e) => {
                        setApiKey(e.target.value);
                        if (clearKey && e.target.value) setClearKey(false);
                      }}
                      aria-describedby={apiKeyHintId}
                      autoComplete="new-password"
                      autoCorrect="off"
                      autoCapitalize="none"
                      spellCheck={false}
                      placeholder={hasSavedKey && !clearKey ? "留空保持不变" : "sk-..."}
                      className={`${inputCls} pr-10`}
                    />
                    <button
                      type="button"
                      aria-pressed={showKey}
                      aria-label={showKey ? "隐藏 API 密钥" : "显示 API 密钥"}
                      onClick={() => setShowKey((v) => !v)}
                      className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1.5 text-zinc-500 transition-colors hover:text-zinc-200"
                    >
                      {showKey ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                    </button>
                  </div>
                </div>
              </>
            )}

            <div className="space-y-1.5 border-t border-white/[0.06] pt-3">
              <div className="flex items-center justify-between gap-2">
                <label htmlFor={ghTokenId} className="text-xs text-zinc-400">
                  GitHub Token（可选，用于私有 PR 拉取与评论回写）
                </label>
                {hasSavedGhToken && !clearGhToken && (
                  <div className="flex items-center gap-2 text-[11px]">
                    <span className="font-mono text-zinc-500">已保存 {maskedGhToken}</span>
                    <button
                      type="button"
                      onClick={() => setClearGhToken(true)}
                      className="text-zinc-500 underline-offset-2 hover:text-rose-300 hover:underline"
                    >
                      清除
                    </button>
                  </div>
                )}
                {clearGhToken && (
                  <button
                    type="button"
                    onClick={() => setClearGhToken(false)}
                    className="text-[11px] text-zinc-400 underline-offset-2 hover:text-zinc-200 hover:underline"
                  >
                    保留原 Token
                  </button>
                )}
              </div>
              <input
                id={ghTokenId}
                name="github_token"
                type="password"
                value={githubToken}
                onChange={(e) => {
                  setGithubToken(e.target.value);
                  if (clearGhToken && e.target.value) setClearGhToken(false);
                }}
                autoComplete="new-password"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                placeholder={hasSavedGhToken && !clearGhToken ? "留空保持不变" : "ghp_... 或 github_pat_..."}
                className={inputCls}
              />
            </div>

            {feedback && (
              <div
                role="status"
                aria-live="polite"
                className={`rounded-lg border px-3 py-2 text-xs ${
                  feedback.ok
                    ? "border-emerald-400/20 bg-emerald-400/[0.06] text-emerald-200"
                    : "border-rose-400/20 bg-rose-400/[0.06] text-rose-200"
                }`}
              >
                {feedback.text}
              </div>
            )}

            <div className="flex items-center justify-between gap-2 pt-1">
              {provider === "openai_compatible" ? (
                <button
                  type="button"
                  disabled={offline || testing || saving}
                  onClick={() => void handleTest()}
                  className="flex items-center gap-1.5 rounded-lg border border-white/[0.1] bg-white/[0.03] px-3 py-2 text-xs text-zinc-200 transition-[background-color,transform] hover:bg-white/[0.08] active:scale-[0.98] disabled:opacity-40"
                >
                  {testing && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  测试连接
                </button>
              ) : (
                <span />
              )}

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleClose}
                  className="rounded-lg px-3 py-2 text-xs text-zinc-400 transition-colors hover:bg-white/[0.05] hover:text-zinc-200"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={offline || saving}
                  className="flex items-center gap-1.5 rounded-lg bg-zinc-100 px-4 py-2 text-xs font-medium text-zinc-950 transition-[background-color,transform] hover:bg-white active:scale-[0.98] disabled:opacity-50"
                >
                  {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  保存
                </button>
              </div>
            </div>
          </form>
        )}
      </div>
    </dialog>
  );
}
