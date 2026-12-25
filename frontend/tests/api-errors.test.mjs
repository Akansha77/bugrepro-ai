import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const source = await readFile(new URL("../src/api.js", import.meta.url), "utf8");
const apiUrl = `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`;
const { ApiError, reproduceBug } = await import(apiUrl);

test("reproduce API preserves categorized provider errors for the UI", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => Response.json({
    detail: {
      code: "provider_unavailable",
      message: "Gemini is temporarily unavailable. Retry shortly.",
      retryable: true,
    },
  }, { status: 502 });
  try {
    await assert.rejects(
      reproduceBug("clone-id", "original bug description"),
      (error) => error instanceof ApiError
        && error.status === 502
        && error.code === "provider_unavailable"
        && error.retryable
        && error.message === "Gemini is temporarily unavailable. Retry shortly.",
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("reproduce API still accepts legacy string error details", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => Response.json({ detail: "Legacy error detail" }, { status: 500 });
  try {
    await assert.rejects(reproduceBug("clone-id", "bug"), (error) => error.message === "Legacy error detail");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
