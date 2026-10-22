import assert from "node:assert/strict";
import test from "node:test";
import { armVoiceTurnWatchdog } from "./voice-watchdog.ts";

test("slow turns report an error without pausing or disconnecting", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const messages = [];
  armVoiceTurnWatchdog("response", 90000, () => true, (message) => messages.push(message));
  t.mock.timers.tick(90000);
  assert.equal(messages.length, 1);
  assert.match(messages[0], /taking longer/);
});

test("watchdogs from a previous connection cannot affect a new one", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const messages = [];
  let current = true;
  armVoiceTurnWatchdog("response", 90000, () => current, (message) => messages.push(message));
  current = false;
  t.mock.timers.tick(90000);
  assert.deepEqual(messages, []);
});
