import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { connectResult, noteAfterCheck, parseStatus, withoutResult } from "./openrouter.ts";

describe("parseStatus", () => {
  it("reads the backend's reply", () => {
    assert.deepEqual(parseStatus({ available: true, connected: true }), { available: true, connected: true });
    assert.deepEqual(parseStatus({ available: true, connected: false }), { available: true, connected: false });
  });
  it("is never connected when connecting is switched off", () => {
    assert.deepEqual(parseStatus({ available: false, connected: true }), { available: false, connected: false });
  });
  for (const body of [null, undefined, "text", [], {}, { available: "true", connected: 1 }]) {
    it(`treats ${JSON.stringify(body)} as not available`, () => {
      assert.deepEqual(parseStatus(body), { available: false, connected: false });
    });
  }
});

describe("connectResult", () => {
  it("reads the two results the backend sends", () => {
    assert.equal(connectResult("https://site.example/?openrouter=connected"), "connected");
    assert.equal(connectResult("https://site.example/?openrouter=failed"), "failed");
  });
  it("ignores a missing or unknown result", () => {
    assert.equal(connectResult("https://site.example/"), null);
    assert.equal(connectResult("https://site.example/?openrouter=<b>hi</b>"), null);
  });
});

describe("withoutResult", () => {
  it("removes only the result", () => {
    assert.equal(withoutResult("https://site.example/?openrouter=connected"), "/");
    assert.equal(withoutResult("https://site.example/?a=1&openrouter=failed#top"), "/?a=1#top");
  });
});

describe("noteAfterCheck", () => {
  it("drops notes that a new status has settled", () => {
    assert.equal(noteAfterCheck("connect-failed", true), null);
    assert.equal(noteAfterCheck("disconnected", true), null);
    assert.equal(noteAfterCheck("disconnect-failed", false), null);
  });
  it("keeps notes that still apply", () => {
    assert.equal(noteAfterCheck("connect-failed", false), "connect-failed");
    assert.equal(noteAfterCheck("disconnected", false), "disconnected");
    assert.equal(noteAfterCheck("disconnect-failed", true), "disconnect-failed");
  });
  it("has nothing to keep without a note", () => {
    assert.equal(noteAfterCheck(null, true), null);
    assert.equal(noteAfterCheck(null, false), null);
  });
});
