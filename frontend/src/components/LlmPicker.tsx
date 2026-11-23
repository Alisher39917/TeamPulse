// Place at: src/components/LlmPicker.tsx
import { useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";
import { llmProviders, LlmProvider } from "../api/llm";

// Keys live in memory only (lost on refresh, never written to disk). The provider choice is not secret.
const sessionKeys: Record<string, string> = {};
let cache: { providers: LlmProvider[]; default: string } | null = null;

export function useLlm() {
  const [providers, setProviders] = useState<LlmProvider[]>(cache?.providers ?? []);
  const [provider, setProviderState] = useState("");
  const [key, setKeyState] = useState("");
  const [loading, setLoading] = useState(!cache);

  const init = (c: { providers: LlmProvider[]; default: string }) => {
    setProviders(c.providers);
    const saved = localStorage.getItem("tp_llm_provider") || "";
    const id = c.providers.some((p) => p.id === saved) ? saved : c.default;
    setProviderState(id);
    setKeyState(sessionKeys[id] || "");
  };

  useEffect(() => {
    if (cache) { init(cache); return; }
    llmProviders().then((r) => {
      if (r.ok) { cache = r.data; init(r.data); }
      setLoading(false);
    });
  }, []);

  const setProvider = (id: string) => {
    localStorage.setItem("tp_llm_provider", id);
    setProviderState(id);
    setKeyState(sessionKeys[id] || "");
  };
  const setKey = (v: string) => { sessionKeys[provider] = v; setKeyState(v); };

  const current = providers.find((p) => p.id === provider);
  const ready = !!current && (!current.needs_key || current.configured || key.trim().length > 0);
  return {
    providers, provider, setProvider, key, setKey, current, loading, ready,
    /** spread into the request body */
    payload: { llmProvider: provider, llmApiKey: key.trim() },
  };
}

export function LlmPicker({ llm }: { llm: ReturnType<typeof useLlm> }) {
  const c = llm.current;
  return (
    <div className="grid gap-3">
      <label className="block">
        <span className="mb-1 block text-[11px] uppercase tracking-widest text-slate-500">AI provider</span>
        <select className="input" value={llm.provider} onChange={(e) => llm.setProvider(e.target.value)} disabled={llm.loading}>
          {llm.loading && <option>Loading…</option>}
          {llm.providers.map((p) => (
            <option key={p.id} value={p.id}>{p.label}{p.configured ? "  ✓ ready" : ""}</option>
          ))}
        </select>
      </label>

      {c && c.needs_key && !c.configured && (
        <label className="block">
          <span className="mb-1 flex items-center justify-between text-[11px] uppercase tracking-widest text-slate-500">
            API key
            <a href={c.key_url} target="_blank" rel="noreferrer"
               className="flex items-center gap-1 normal-case tracking-normal text-accent-400 hover:underline">
              Get a free key <ExternalLink size={11} />
            </a>
          </span>
          <input className="input" type="password" placeholder={`${c.label.split(" - ")[0]} API key`}
                 value={llm.key} onChange={(e) => llm.setKey(e.target.value)} />
        </label>
      )}
      {c && c.needs_key && c.configured && (
        <p className="text-[11px] text-emerald-400">Using the API key configured on the server. Model: {c.model}</p>
      )}
      {c && !c.needs_key && (
        <p className={`text-[11px] ${c.configured ? "text-emerald-400" : "text-amber-400"}`}>{c.note}</p>
      )}
    </div>
  );
}
