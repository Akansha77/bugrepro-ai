import test from "node:test";
import assert from "node:assert/strict";
import { createRetrySession } from "../src/components/retry-session.mjs";

test("retry resubmits the original input and retains last successful report on failure", async () => {
  const inputs = [];
  let failNext = false;
  const session = createRetrySession(async (input) => {
    inputs.push({ ...input });
    if (failNext) throw Object.assign(new Error("provider unavailable"), { retryable: true });
    return { outcome: "not_reproduced" };
  });
  const submitted = { repositoryUrl: "https://github.com/a/b", bugDescription: "Observed issue" };
  await session.submit(submitted);
  failNext = true;
  submitted.bugDescription = "mutated by caller";
  await session.retry();

  const state = session.getState();
  assert.deepEqual(inputs[1], { repositoryUrl: "https://github.com/a/b", bugDescription: "Observed issue" });
  assert.deepEqual(state.input, inputs[0]);
  assert.deepEqual(state.report, { outcome: "not_reproduced" });
  assert.equal(state.error.message, "provider unavailable");
});

test("a running request blocks duplicate submissions", async () => {
  let release;
  let calls = 0;
  const session = createRetrySession(() => {
    calls += 1;
    return new Promise((resolve) => { release = resolve; });
  });
  const first = session.submit({ repositoryUrl: "repo", bugDescription: "bug" });
  const duplicate = await session.submit({ repositoryUrl: "other", bugDescription: "other" });
  assert.equal(duplicate, null);
  assert.equal(calls, 1);
  release({ ok: true });
  await first;
  assert.equal(session.getState().running, false);
});
