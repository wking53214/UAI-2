// A second implementation of the UAI-2 provider-neutral interface, portable text profile (docs/interop/UAI-2.md,
// revision 1). Written from the specification text and the conformance suite in contracts/uai2/, without reading the
// Python reference (uai/, cns_interop/providers.py). Separately written, by the same project; not independent.
//
// Node standard library only. Section numbers in comments are sections of UAI-2.md.

import http from "node:http";
import https from "node:https";
import { createHash, randomUUID } from "node:crypto";

export const SCHEMA = "uai.provenance.v1";
export const PORTABLE_LIMIT = 512; // 3.1 rule 4, 3.2
export const SIZE_CAP = 262_144; // 8.4: the value is the implementation's; this one matches the reference
const LOOPBACK = new Set(["127.0.0.1", "[::1]", "::1", "localhost"]);

// ---------------------------------------------------------------- failures (section 4)

/** 4.1: the caller's mistake, refused before any exchange. Its message never holds a key. */
export class CallerError extends Error {}

/** 4.2: anything that went wrong once the call was under way. Carries no key and no underlying error object. */
export class ExecutionFailure extends Error {
  constructor(category, reason, record = null) {
    super(`${category}: ${reason}`);
    this.category = String(category).slice(0, 80);
    this.reason = String(reason).slice(0, 200);
    this.record = record;
  }
}

const CATEGORIES = new Set(["timeout", "connection_error", "rate_limit", "authentication", "permission", "http_error",
  "response_too_large", "invalid_response", "provider_error", "identity_mismatch"]);

const fail = (category, reason) => { throw new ExecutionFailure(category, reason); };
const UTF8_STRICT = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });

// ---------------------------------------------------------------- the request (section 2.1)

const blank = (s) => typeof s !== "string" || s.trim() === "";
const isInt = (n) => typeof n === "number" && Number.isInteger(n); // a boolean is not a number in JS: never accepted

function deepFreeze(o) {
  if (o && typeof o === "object") { Object.values(o).forEach(deepFreeze); Object.freeze(o); }
  return o;
}

/** Build a ModelRequest. Refuses (CallerError) anything section 2.1 forbids; the result cannot change afterwards. */
export function modelRequest({ model, system_instruction = "", user_messages, max_output_tokens,
  generation_settings = {} } = {}) {
  if (blank(model)) throw new CallerError("model must be non-empty text (2.1)");
  if (typeof system_instruction !== "string") throw new CallerError("system_instruction must be text (2.1)");
  if (!Array.isArray(user_messages) || user_messages.length < 1) {
    throw new CallerError("user_messages must hold at least one item (2.1)");
  }
  if (user_messages.some(blank)) throw new CallerError("every user message must be non-empty text (2.1)");
  if (!isInt(max_output_tokens) || max_output_tokens <= 0) {
    throw new CallerError("max_output_tokens must be an integer greater than zero (2.1)");
  }
  if (generation_settings === null || typeof generation_settings !== "object" || Array.isArray(generation_settings)) {
    throw new CallerError("generation_settings must be a mapping (2.1)");
  }
  const settings = {};
  for (const [name, value] of Object.entries(generation_settings)) {
    if (blank(name)) throw new CallerError("a setting name must be non-empty text (2.1)");
    const ok = value === null || typeof value === "string" || typeof value === "boolean"
      || (typeof value === "number" && Number.isFinite(value));
    if (!ok) throw new CallerError("a setting value must be text, a finite number, a boolean or null (2.1)");
    settings[name] = value;
  }
  return deepFreeze({ model, system_instruction, user_messages: [...user_messages], max_output_tokens,
    generation_settings: settings });
}

// ---------------------------------------------------------------- routes (Annex A)

const encodeModelPath = (model) => {
  const parts = model.split("/");
  if (parts.some((p) => p === "" || p === "." || p === "..")) throw new CallerError("the model name is not a usable path");
  return parts.map((p) => encodeURIComponent(p).replace(/%40/g, "@")).join("/");
};

const chatBody = (model, text, withModel) => ({
  ...(withModel ? { model } : {}), messages: [{ role: "user", content: text }], max_tokens: PORTABLE_LIMIT,
});

// Each route: its label (section 5), default address, how to address it, the key header, the body (3.2), the reader.
const ROUTES = {
  anthropic: {
    label: "anthropic", base: "https://api.anthropic.com", deadline: 30,
    path: () => "/v1/messages",
    headers: (key) => ({ "x-api-key": key, "anthropic-version": "2023-06-01" }),
    body: (model, text) => ({ model, max_tokens: PORTABLE_LIMIT, messages: [{ role: "user", content: text }] }),
    read: readAnthropic,
  },
  gemini: {
    label: "google", base: "https://generativelanguage.googleapis.com", deadline: 30,
    path: (cfg) => `/v1beta/models/${encodeModelPath(cfg.model)}:generateContent`,
    headers: (key) => ({ "x-goog-api-key": key }),
    body: (_model, text) => ({ contents: [{ role: "user", parts: [{ text }] }],
      generationConfig: { maxOutputTokens: PORTABLE_LIMIT } }),
    read: readGemini,
  },
  openai: {
    label: "openai", base: "https://api.openai.com", deadline: 30,
    path: () => "/v1/chat/completions",
    headers: (key) => ({ authorization: `Bearer ${key}` }),
    body: (model, text) => chatBody(model, text, true),
    read: readChat,
  },
  "copilot-azure": {
    label: "copilot-azure-openai", base: null, deadline: 30, // the resource address is the caller's to give
    path: (cfg) => `/openai/deployments/${encodeURIComponent(cfg.model)}/chat/completions?api-version=2024-10-21`,
    headers: (key) => ({ "api-key": key }),
    body: (model, text) => chatBody(model, text, false),
    read: readChat,
  },
  groq: {
    label: "groq", base: "https://api.groq.com", deadline: 30,
    path: () => "/openai/v1/chat/completions",
    headers: (key) => ({ authorization: `Bearer ${key}` }),
    body: (model, text) => chatBody(model, text, true),
    read: readChat,
  },
  cloudflare: {
    label: "cloudflare-workers-ai", base: "https://api.cloudflare.com", deadline: 45,
    path: (cfg) => `/client/v4/accounts/${encodeURIComponent(cfg.accountId)}/ai/run/${encodeModelPath(cfg.model)}`,
    headers: (key) => ({ authorization: `Bearer ${key}` }),
    body: (_model, text) => ({ messages: [{ role: "user", content: text }], max_tokens: PORTABLE_LIMIT }),
    read: readCloudflare,
  },
};
ROUTES.copilot = ROUTES["copilot-azure"];

export const routeNames = () => ["anthropic", "gemini", "openai", "copilot-azure", "groq", "cloudflare"];

// ---------------------------------------------------------------- reading answers (sections 3.3, 3.4)

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const text = (v) => (typeof v === "string" ? v : "");
const nonNegInt = (n) => isInt(n) && n >= 0;

/** 3.3: what is wrong with this JSON text, already parsed by JSON.parse, or null. Annex B item 12: an object names a key
 * twice (JSON.parse keeps the last one; another parser keeps the first or refuses, so the answer would depend on the
 * parser). Annex B item 13: a key or string holds a lone surrogate, which is not Unicode text. */
function textProblem(text) {
  const stack = []; // a Set of keys for each open object, null for each open array
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (c === "{") stack.push(new Set());
    else if (c === "[") stack.push(null);
    else if (c === "}" || c === "]") stack.pop();
    else if (c === "\"") {
      let j = i + 1;
      while (text[j] !== "\"") j += text[j] === "\\" ? 2 : 1;
      const literal = text.slice(i, j + 1);
      const decoded = JSON.parse(literal);
      if (!decoded.isWellFormed()) return "the answer holds a lone surrogate, which is not text";
      i = j;
      let k = j + 1;
      while (k < text.length && " \t\n\r".includes(text[k])) k++;
      const keys = stack[stack.length - 1];
      if (keys && text[k] === ":") {
        if (keys.has(decoded)) return "the answer repeats a key in one object";
        keys.add(decoded);
      }
    }
  }
  return null;
}

function usage(input, output) { // 2.2: both counts, as reported, or none
  return nonNegInt(input) && nonNegInt(output) ? { input_tokens: input, output_tokens: output } : null;
}

/** Map a provider's finish value to a status; "refuse" for any ending 3.3 does not accept. */
function status(value, complete, cutOff) {
  if (value === undefined || value === null || value === "") return "unknown";
  if (value === complete) return "complete";
  if (value === cutOff) return "max_tokens";
  return "refuse";
}

function finished(content, finishValue, statusValue, modelReported, requestId, usageValue) {
  if (statusValue === "refuse") fail("invalid_response", "the provider reported an ending other than normal or cut off");
  if (typeof content !== "string") fail("invalid_response", "the answer is not text");
  return { content, completion_status: statusValue, finish_reason: text(finishValue),
    model_reported: text(modelReported), request_id: blank(requestId) ? null : requestId, usage: usageValue };
}

function readAnthropic(body) {
  if (body.error !== undefined && body.error !== null) fail("invalid_response", "the answer carries an error field"); // 4.2
  if (body.type === "error" || !Array.isArray(body.content)) fail("invalid_response", "the answer has no content list");
  const blocks = body.content.filter((b) => !(isObj(b) && (b.type === "thinking" || b.type === "redacted_thinking")));
  if (blocks.length !== 1) fail("invalid_response", `the answer has ${blocks.length} parts, not one text part`);
  const [b] = blocks;
  if (!isObj(b) || b.type !== "text") fail("invalid_response", "the answer's one part is not text");
  return finished(b.text, body.stop_reason, status(body.stop_reason, "end_turn", "max_tokens"), body.model, body.id,
    isObj(body.usage) ? usage(body.usage.input_tokens, body.usage.output_tokens) : null);
}

const GEMINI_NON_TEXT = ["functionCall", "functionResponse", "inlineData", "fileData", "executableCode",
  "codeExecutionResult"];

function readGemini(body) {
  if (body.error !== undefined && body.error !== null) fail("invalid_response", "the answer carries an error field"); // 4.2
  if (!Array.isArray(body.candidates) || body.candidates.length !== 1) {
    fail("invalid_response", "the answer does not hold exactly one candidate");
  }
  const block = isObj(body.promptFeedback) ? body.promptFeedback.blockReason : undefined;
  if (block !== undefined && block !== null) fail("invalid_response", "the prompt was blocked"); // a refusal field (3.3)
  const [c] = body.candidates;
  const parts = isObj(c) && isObj(c.content) && Array.isArray(c.content.parts) ? c.content.parts : null;
  if (!parts) fail("invalid_response", "the candidate has no parts");
  const answer = parts.filter((p) => !(isObj(p) && p.thought === true)); // reasoning is skipped (3.3)
  if (answer.length !== 1) fail("invalid_response", `the candidate has ${answer.length} parts, not one text part`);
  const [p] = answer;
  if (!isObj(p) || typeof p.text !== "string" || GEMINI_NON_TEXT.some((k) => k in p)) {
    fail("invalid_response", "the candidate's one part is not text");
  }
  const m = isObj(body.usageMetadata) ? body.usageMetadata : {};
  return finished(p.text, c.finishReason, status(c.finishReason, "STOP", "MAX_TOKENS"), body.modelVersion,
    body.responseId, usage(m.promptTokenCount, m.candidatesTokenCount));
}

/** The Chat Completions shape: OpenAI, Azure OpenAI, Groq, and newer Cloudflare models inside `result`. */
function readChoices(body) {
  if (!Array.isArray(body.choices) || body.choices.length !== 1) {
    fail("invalid_response", "the answer does not hold exactly one choice");
  }
  const [c] = body.choices;
  const msg = isObj(c) ? c.message : null;
  if (!isObj(msg)) fail("invalid_response", "the choice has no message");
  if ((Array.isArray(msg.tool_calls) && msg.tool_calls.length) || msg.function_call) {
    fail("invalid_response", "the answer is a tool call, not text");
  }
  if (msg.refusal !== undefined && msg.refusal !== null) fail("invalid_response", "the provider refused");
  if (typeof msg.content !== "string") fail("invalid_response", "the message content is not one text");
  const u = isObj(body.usage) ? usage(body.usage.prompt_tokens, body.usage.completion_tokens) : null;
  return finished(msg.content, c.finish_reason, status(c.finish_reason, "stop", "length"), body.model, body.id, u);
}

function readChat(body) {
  if (body.error !== undefined && body.error !== null) fail("invalid_response", "the answer carries an error field"); // 4.2
  return readChoices(body);
}

function readCloudflare(body, headers) {
  if (body.success !== true) fail("provider_error", "the provider reported an unsuccessful run");
  const r = body.result;
  if (!isObj(r)) fail("invalid_response", "the run carries no result");
  // An edge id (cf-ray) names Cloudflare's exchange, not the provider's request (Annex B item 7): it is kept apart,
  // in native_response, and never used as request_id.
  const edge = text(headers["cf-ray"]);
  if ("choices" in r) return { ...readChoices(r), edge_id: edge }; // newer models report their ending (3.4)
  if (Array.isArray(r.tool_calls) && r.tool_calls.length) fail("invalid_response", "the answer is a tool call, not text");
  if (typeof r.response !== "string") fail("invalid_response", "the result has no text response");
  const u = isObj(r.usage) ? usage(r.usage.prompt_tokens, r.usage.completion_tokens) : null;
  // Older catalog models never say why the answer ended: unknown, never complete (3.5).
  return { ...finished(r.response, null, "unknown", r.model, r.id, u), edge_id: edge };
}

// ---------------------------------------------------------------- transport (section 8)

const KEY_FORBIDDEN = /[\s\p{Cc}\p{Cf}]/u; // 8.5

function checkAddress(raw) {
  let u;
  try { u = new URL(raw); } catch { throw new CallerError("the provider address is not a valid URL (8.1)"); }
  if (u.username || u.password) throw new CallerError("the provider address must not carry credentials (8.1)");
  if (u.search || u.hash) throw new CallerError("the provider address must not carry a query or fragment (8.1)");
  if (u.protocol === "https:") return u;
  if (u.protocol === "http:" && LOOPBACK.has(u.hostname)) return u;
  throw new CallerError("the provider address must use https; plain http only to this machine (8.1)");
}

const sha256 = (bytes) => createHash("sha256").update(bytes).digest("hex");

/** Keys sorted at every level, so the same request always gives the same bytes. The digest is of these bytes. */
function canonicalJson(v) {
  if (Array.isArray(v)) return `[${v.map(canonicalJson).join(",")}]`;
  if (isObj(v)) return `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}:${canonicalJson(v[k])}`).join(",")}}`;
  return JSON.stringify(v);
}

function categoryForStatus(s) {
  if (s === 429) return "rate_limit";
  if (s === 401) return "authentication";
  if (s === 403) return "permission";
  return "http_error";
}

/** One exchange under one deadline (8.3): no redirect followed (8.2), reading stops at the cap (8.4). */
function exchange(url, headers, bodyBytes, deadlineMs, trace) {
  return new Promise((resolve, reject) => {
    const lib = url.protocol === "https:" ? https : http;
    let settled = false;
    const done = (fn, v) => { if (!settled) { settled = true; clearTimeout(timer); fn(v); } };
    const req = lib.request(url, {
      method: "POST", agent: false,
      headers: { ...headers, "content-type": "application/json", accept: "application/json",
        "content-length": bodyBytes.length },
    }, (res) => {
      trace.http_status = res.statusCode;
      if (res.statusCode < 200 || res.statusCode > 299) { // a redirect lands here too, and is not followed
        res.destroy();
        done(reject, new ExecutionFailure(categoryForStatus(res.statusCode),
          `the provider answered HTTP ${res.statusCode}`));
        return;
      }
      const declared = Number(res.headers["content-length"]);
      if (Number.isFinite(declared) && declared > SIZE_CAP) {
        res.destroy();
        done(reject, new ExecutionFailure("response_too_large", `the answer is larger than ${SIZE_CAP} bytes`));
        return;
      }
      const chunks = []; let size = 0;
      res.on("data", (chunk) => {
        if (settled) return;
        size += chunk.length;
        if (size > SIZE_CAP) {
          const keep = chunk.subarray(0, chunk.length - (size - SIZE_CAP));
          chunks.push(keep);
          trace.response_bytes = Buffer.concat(chunks);
          res.destroy();
          done(reject, new ExecutionFailure("response_too_large", `the answer is larger than ${SIZE_CAP} bytes`));
          return;
        }
        chunks.push(chunk);
      });
      res.on("end", () => done(resolve, { bytes: Buffer.concat(chunks), headers: res.headers }));
      res.on("error", () => done(reject, new ExecutionFailure("connection_error", "the answer was cut off in transit")));
    });
    const timer = setTimeout(() => {
      done(reject, new ExecutionFailure("timeout", `the exchange did not finish within ${deadlineMs / 1000} seconds`));
      req.destroy();
    }, deadlineMs);
    req.on("error", () => done(reject, new ExecutionFailure("connection_error", "the provider could not be reached")));
    req.end(bodyBytes);
  });
}

// ---------------------------------------------------------------- the operation (sections 2.5, 3, 5, 7)

/**
 * Configure the portable text profile for one route and one model (3.1). Refuses a bad route, key, address or
 * deadline as a CallerError (4.1, 8.1, 8.5), before any request is built. `recorder`, if given, receives the
 * settled uai.provenance.v1 record of every exchange attempted (section 7), accepted or rejected.
 */
export function portableText(route, { model, key, baseUrl = null, timeoutS = null, accountId = "", recorder = null } = {}) {
  const r = Object.prototype.hasOwnProperty.call(ROUTES, route) ? ROUTES[route] : null;
  if (!r) throw new CallerError("unknown route");
  if (blank(model)) throw new CallerError("the configured model must be non-empty text");
  if (typeof key !== "string" || key === "") throw new CallerError("an API key is required (8.5)");
  if (KEY_FORBIDDEN.test(key)) {
    throw new CallerError("the API key contains whitespace, a control character or a format character (8.5)");
  }
  const base = baseUrl ?? r.base;
  if (!base) throw new CallerError("this route needs the provider address");
  const url0 = checkAddress(base);
  if (r === ROUTES.cloudflare && blank(accountId)) throw new CallerError("Cloudflare needs an account id");
  const deadline = timeoutS ?? r.deadline;
  if (typeof deadline !== "number" || !(deadline > 0) || !Number.isFinite(deadline)) {
    throw new CallerError("the deadline must be a positive number of seconds");
  }
  const cfg = Object.freeze({ route, label: r.label, model, accountId, deadlineMs: Math.round(deadline * 1000) });
  const prefix = url0.pathname.replace(/\/+$/, "");

  return Object.freeze({
    label: cfg.label,
    model: cfg.model,
    toString: () => `[UAI-2 portable text, ${cfg.label}, ${cfg.model}]`, // 8.7: no key in the printed form
    toJSON: () => ({ provider: cfg.label, model: cfg.model }),

    /** generate(request) -> ModelResponse (2.5). One exchange at most; resolves a response or rejects. */
    async generate(request) {
      const req = modelRequest(request);
      // 3.1: the profile's rules, all checked before anything is sent.
      if (req.model !== cfg.model) throw new CallerError("the request's model is not the configured model (3.1)");
      if (req.system_instruction !== "") throw new CallerError("a system instruction is not portable (3.1)");
      if (req.user_messages.length !== 1) throw new CallerError("exactly one user message is portable (3.1)");
      if (req.max_output_tokens !== PORTABLE_LIMIT) throw new CallerError("the output limit must be 512 (3.1)");
      if (Object.keys(req.generation_settings).length) throw new CallerError("settings are not portable (3.1)");

      const path = r.path(cfg); // may refuse a model name that is not a usable path, still before sending
      const url = new URL(prefix + path, url0.origin);
      const bodyBytes = Buffer.from(canonicalJson(r.body(cfg.model, req.user_messages[0])), "utf8");
      const record = { schema: SCHEMA, call_id: randomUUID().replace(/-/g, ""), provider: cfg.label,
        model_requested: cfg.model, model_reported: "", request_sha256: sha256(bodyBytes), response_sha256: "",
        latency_ms: 0, finish_reason: "", call: "not-made", outcome: "pending", reason: "", http_status: null,
        input_tokens: null, output_tokens: null, request_id: "" };
      const trace = { http_status: null, response_bytes: null };
      const started = process.hrtime.bigint();
      const settle = (accepted, reason) => {
        record.latency_ms = Number((process.hrtime.bigint() - started) / 1_000_000n);
        record.http_status = trace.http_status;
        if (trace.response_bytes && !record.response_sha256) record.response_sha256 = sha256(trace.response_bytes);
        record.outcome = accepted ? "accepted" : "rejected";
        record.reason = reason;
        Object.freeze(record);
        if (typeof recorder === "function") recorder(record);
        return record;
      };

      let read;
      try {
        const got = await exchange(url, r.headers(key), bodyBytes, cfg.deadlineMs, trace);
        trace.response_bytes = got.bytes;
        record.response_sha256 = sha256(got.bytes);
        let body;
        // 3.3: the body is read as strict UTF-8. Bytes that are not UTF-8 are refused, never replaced with U+FFFD, and a
        // byte order mark is kept, so JSON.parse refuses it (Annex B item 11).
        let textBody;
        try { textBody = UTF8_STRICT.decode(got.bytes); } catch { fail("invalid_response", "the answer is not UTF-8"); }
        try { body = JSON.parse(textBody); } catch { fail("invalid_response", "the answer is not JSON"); }
        const problem = textProblem(textBody);
        if (problem) fail("invalid_response", problem);
        if (!isObj(body)) fail("invalid_response", "the answer is not a JSON object");
        read = r.read(body, got.headers);
      } catch (e) {
        // Annex B item 6: an error this code did not expect keeps its kind (the class name, never its message,
        // which could hold anything), instead of becoming a bare "failed".
        const f = e instanceof ExecutionFailure ? e
          : new ExecutionFailure("provider_error", `unexpected ${e?.constructor?.name ?? "error"} while reading the answer`);
        if (!CATEGORIES.has(f.category)) throw new ExecutionFailure("provider_error", "an unplaceable failure");
        record.call = f.category;
        f.record = settle(false, f.reason);
        throw f;
      }

      record.call = "ok";
      record.model_reported = read.model_reported;
      record.finish_reason = read.finish_reason;
      record.request_id = read.request_id ?? "";
      record.input_tokens = read.usage ? read.usage.input_tokens : null;
      record.output_tokens = read.usage ? read.usage.output_tokens : null;

      const response = {
        content: read.content, provider: cfg.label, model: cfg.model, completion_status: read.completion_status,
        usage: read.usage, request_id: read.request_id,
        native_response: Object.freeze({ finish_reason: read.finish_reason, model_reported: read.model_reported,
          request_sha256: record.request_sha256, response_sha256: record.response_sha256,
          ...(read.edge_id ? { edge_id: read.edge_id } : {}) }),
      };
      // 5: a wiring check, not verification of who answered. As in the reference, it cannot fail from a route,
      // because the labels are the configuration's own (Annex B item 1).
      if (response.provider !== cfg.label || response.model !== cfg.model) {
        record.call = "identity_mismatch";
        throw new ExecutionFailure("identity_mismatch", "the response's labels differ from the configuration",
          settle(false, "labels differ"));
      }
      settle(true, "");
      return Object.freeze(response);
    },
  });
}
