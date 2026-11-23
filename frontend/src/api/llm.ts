// Place at: src/api/llm.ts
import { call } from "./client";

export type LlmProvider = {
  id: string; label: string; needs_key: boolean; configured: boolean;
  model: string; key_url: string; note: string;
};
export const llmProviders = () =>
  call<{ providers: LlmProvider[]; default: string }>("/llm/providers", undefined, "GET");
