import { useCallback, useEffect, useId, useState } from "react";
import { Check, Copy, Loader2, RefreshCw } from "lucide-react";
import { apiClient } from "../../api/client";
import type { SandboxModeType, SandboxPresetId, SandboxPresetInfo } from "../../api/types";
import { useRunStore } from "../../stores/useRunStore";

const MODE_OPTIONS: { id: SandboxModeType; label: string; desc: string }[] = [
  { id: "mock", label: "模拟", desc: "零依赖，快速演示" },
  { id: "local", label: "本地副本", desc: "不开 Docker，真跑 pytest" },
  { id: "docker", label: "Docker 容器", desc: "断网只读隔离" },
];

export function SandboxSettingsTab({ offline, onClose }: { offline: boolean; onClose: () => void }) {
  const refreshHealth = useRunStore((s) => s.refreshHealth);
  const customInputId = useId();
  const customHintId = useId();

  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [mode, setMode] = useState<SandboxModeType>("local");
  const [preset, setPreset] = useState<SandboxPresetId>("debian");
  const [customImage, setCustomImage] = useState("");
  const [autoBuildDeps, setAutoBuildDeps] = useState(false);
  const [presets, setPresets] = useState<SandboxPresetInfo[]>([]);
  const [dockerAvailable, setDockerAvailable] = useState(false);
  const [dockerVersion, setDockerVersion] = useState<string | null>(null);
  const [dockerError, setDockerError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  const load = useCallback(async () => {
    if (offline) return;
    setLoading(true);
    setFeedback(null);
    try {
      const res = await apiClient.getSandboxSettings();
      setMode(res.mode);
      setPreset(res.preset);
      setCustomImage(res.custom_image);
      setAutoBuildDeps(Boolean(res.auto_build_deps_image));
      setPresets(res.presets);
      setDockerAvailable(res.docker_available);
      setDockerVersion(res.docker_version ?? null);
      setDockerError(res.docker_error ?? null);
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "读取沙箱设置失败" });
    } finally {
      setLoading(false);
    }
  }, [offline]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCopy = async (id: string, cmd: string) => {
    try {
      await navigator.clipboard.writeText(cmd);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId((cur) => (cur === id ? null : cur)), 1600);
    } catch {
      // Clipboard unavailable in restricted context
    }
  };

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setFeedback(null);
    setSaving(true);
    try {
      const res = await apiClient.updateSandboxSettings({
        mode,
        preset,
        custom_image: preset === "custom" ? customImage.trim() : "",
        auto_build_deps_image: autoBuildDeps,
      });
      setPresets(res.presets);
      setDockerAvailable(res.docker_available);
      setDockerVersion(res.docker_version ?? null);
      setDockerError(res.docker_error ?? null);
      setFeedback({
        ok: true,
        text:
          res.mode === "docker"
            ? `已切换为 Docker 沙箱（${res.image}）`
            : res.mode === "local"
              ? "已切换为本地临时副本（无需 Docker）"
              : "已切换为模拟沙箱",
      });
      void refreshHealth();
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "保存沙箱设置失败" });
    } finally {
      setSaving(false);
    }
  };

  const activePreset = presets.find((p) => p.id === preset);

  if (loading && presets.length === 0) {
    return (
      <div className="flex items-center justify-center gap-2 py-10 text-xs text-zinc-400">
        <Loader2 className="h-4 w-4 animate-spin" /> 检测沙箱与 Docker 状态…
      </div>
    );
  }

  return (
    <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
      <fieldset className="space-y-2">
        <legend className="text-xs text-zinc-400">执行模式</legend>
        <div className="grid grid-cols-3 gap-2">
          {MODE_OPTIONS.map((opt) => (
            <label
              key={opt.id}
              className={`flex cursor-pointer flex-col gap-1 rounded-lg border px-2.5 py-2 text-xs transition-colors ${
                mode === opt.id
                  ? "border-white/[0.22] bg-white/[0.07] text-zinc-100"
                  : "border-white/[0.07] bg-white/[0.02] text-zinc-400 hover:bg-white/[0.04]"
              }`}
            >
              <span className="flex items-center gap-1.5 font-medium">
                <input
                  type="radio"
                  name="sandbox_mode"
                  value={opt.id}
                  checked={mode === opt.id}
                  onChange={() => {
                    setMode(opt.id);
                    setFeedback(null);
                  }}
                  className="accent-zinc-200"
                />
                {opt.label}
              </span>
              <span className="text-[11px] text-zinc-500">{opt.desc}</span>
            </label>
          ))}
        </div>
      </fieldset>

      {/* Docker engine status strip */}
      <div className="flex items-center justify-between gap-2 rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-[11px]">
        <div className="flex min-w-0 items-center gap-2">
          <span
            className={`h-1.5 w-1.5 shrink-0 rounded-full ${dockerAvailable ? "bg-emerald-400" : "bg-zinc-500"}`}
          />
          <span className={dockerAvailable ? "text-emerald-200" : "text-zinc-400"}>
            {offline
              ? "未连接后端，无法检测 Docker"
              : dockerAvailable
                ? `Docker ${dockerVersion ?? ""} 在线`
                : dockerError ?? "Docker 未启动（平时用「本地副本」即可）"}
          </span>
        </div>
        {!offline && (
          <button
            type="button"
            onClick={() => void load()}
            disabled={loading}
            className="flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-zinc-400 transition-colors hover:bg-white/[0.06] hover:text-zinc-200 disabled:opacity-50"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            重检
          </button>
        )}
      </div>

      {/* Linux distro preset selector */}
      <fieldset className="space-y-2">
        <legend className="text-xs text-zinc-400">Docker Linux 发行版预设</legend>
        <div className="space-y-1.5">
          {presets.map((p) => {
            const selected = preset === p.id;
            return (
              <label
                key={p.id}
                className={`flex cursor-pointer items-center justify-between gap-3 rounded-lg border px-3 py-2 text-xs transition-colors ${
                  selected
                    ? "border-white/[0.2] bg-white/[0.07] text-zinc-100"
                    : "border-white/[0.06] bg-white/[0.02] text-zinc-400 hover:bg-white/[0.04]"
                }`}
              >
                <span className="flex min-w-0 items-center gap-2">
                  <input
                    type="radio"
                    name="sandbox_preset"
                    value={p.id}
                    checked={selected}
                    onChange={() => {
                      setPreset(p.id);
                      setFeedback(null);
                    }}
                    className="accent-zinc-200"
                  />
                  <span className="min-w-0">
                    <span className="font-medium text-zinc-200">{p.label}</span>
                    <span className="ml-2 font-mono text-[11px] text-zinc-500">{p.base_image}</span>
                    <span className="block text-[11px] text-zinc-500">{p.description}</span>
                  </span>
                </span>
                <span
                  className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] ${
                    dockerAvailable
                      ? p.installed
                        ? "bg-emerald-400/15 text-emerald-300"
                        : "bg-white/[0.06] text-zinc-400"
                      : "bg-white/[0.04] text-zinc-500"
                  }`}
                >
                  {dockerAvailable ? (p.installed ? "已构建" : "未构建") : "待检测"}
                </span>
              </label>
            );
          })}

          <label
            className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-xs transition-colors ${
              preset === "custom"
                ? "border-white/[0.2] bg-white/[0.07] text-zinc-100"
                : "border-white/[0.06] bg-white/[0.02] text-zinc-400 hover:bg-white/[0.04]"
            }`}
          >
            <input
              type="radio"
              name="sandbox_preset"
              value="custom"
              checked={preset === "custom"}
              onChange={() => {
                setPreset("custom");
                setFeedback(null);
              }}
              className="accent-zinc-200"
            />
            <span>自定义本地镜像</span>
          </label>
        </div>
      </fieldset>

      {preset === "custom" && (
        <div className="space-y-1.5">
          <label htmlFor={customInputId} className="block text-xs text-zinc-400">
            镜像标签
          </label>
          <p id={customHintId} className="text-[11px] text-zinc-500">
            需预先存在于本地 Docker，且包含 <code className="font-mono text-zinc-400">python</code>、<code className="font-mono text-zinc-400">git</code> 与 <code className="font-mono text-zinc-400">pytest</code>。
          </p>
          <input
            id={customInputId}
            name="custom_image"
            type="text"
            required
            value={customImage}
            onChange={(e) => setCustomImage(e.target.value)}
            aria-describedby={customHintId}
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            placeholder="my-sandbox:py313"
            className="wb-input w-full rounded-lg border border-white/[0.09] bg-[var(--wb-code)] px-3 py-2 font-mono text-[13px] text-zinc-100 placeholder:text-zinc-600 outline-none transition-colors focus:border-white/[0.28]"
          />
        </div>
      )}

      {activePreset && (!dockerAvailable || !activePreset.installed) && (
        <div className="space-y-1.5 rounded-lg border border-white/[0.07] bg-[var(--wb-code)] p-3">
          <div className="flex items-center justify-between gap-2 text-[11px] text-zinc-500">
            <span>构建该镜像命令（在项目根目录执行）</span>
            <button
              type="button"
              onClick={() => void handleCopy(activePreset.id, activePreset.build_cmd)}
              className="flex items-center gap-1 rounded px-1.5 py-0.5 text-zinc-400 transition-colors hover:bg-white/[0.08] hover:text-zinc-100"
            >
              {copiedId === activePreset.id ? <Check className="h-3 w-3 text-emerald-300" /> : <Copy className="h-3 w-3" />}
              {copiedId === activePreset.id ? "已复制" : "复制"}
            </button>
          </div>
          <code className="block overflow-x-auto whitespace-nowrap font-mono text-[11px] text-zinc-300">
            {activePreset.build_cmd}
          </code>
        </div>
      )}

      {mode === "docker" && (
        <label className="flex cursor-pointer items-start gap-2 rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-xs text-zinc-300">
          <input
            type="checkbox"
            checked={autoBuildDeps}
            onChange={(e) => setAutoBuildDeps(e.target.checked)}
            className="mt-0.5 h-3.5 w-3.5 accent-zinc-200"
          />
          <span>
            自动构建并缓存项目依赖镜像（<code className="font-mono text-[11px] text-zinc-200">prwb-deps:&lt;sha&gt;</code>）
            <span className="mt-0.5 block text-[11px] text-zinc-500">
              开启后若仓库存在 requirements.txt / pyproject.toml，仅在构建阶段联网安装一次，单测执行阶段仍保持严格断网只读隔离。
            </span>
          </span>
        </label>
      )}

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

      <div className="flex items-center justify-end gap-2 pt-1">
        <button
          type="button"
          onClick={onClose}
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
    </form>
  );
}
