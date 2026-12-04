// The Node side of the UAI-2 conformance protocol (contracts/uai2/README.md), for the implementation in uai2.mjs.
//
//   python contracts/uai2/run_conformance.py --cmd "node interop/node/uai2_conformance_adapter.mjs"
import { createInterface } from "node:readline";
import * as U2 from "./uai2.mjs";

async function answer(op) {
  if (op.op === "routes") return { routes: U2.routeNames() };
  if (op.op !== "generate") return { caller_error: "unknown operation" };
  let record = null;
  try {
    const provider = U2.portableText(op.route, { model: op.model, key: op.key, baseUrl: op.base_url,
      timeoutS: op.timeout_s, accountId: op.account_id, recorder: (r) => { record = r; } });
    const r = await provider.generate(op.request);
    return { response: { content: r.content, provider: r.provider, model: r.model,
      completion_status: r.completion_status, usage: r.usage, request_id: r.request_id }, record };
  } catch (e) {
    if (e instanceof U2.CallerError) return { caller_error: e.message };
    if (e instanceof U2.ExecutionFailure) return { failure: { category: e.category, reason: e.reason } };
    // Never print the error itself: its message could hold anything. Its kind is enough to find it.
    return { failure: { category: "provider_error", reason: `adapter: unexpected ${e?.constructor?.name ?? "error"}` } };
  }
}

const rl = createInterface({ input: process.stdin });
for await (const line of rl) {
  let op;
  try { op = JSON.parse(line); } catch { console.log(JSON.stringify({ caller_error: "the line is not JSON" })); continue; }
  console.log(JSON.stringify(await answer(op)));
}
