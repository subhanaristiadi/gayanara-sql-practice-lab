"""Regression checks for the connection banner; no network or database required."""

import subprocess
from pathlib import Path

HEALTH_BLOCK_START = "let backendHealthVersion = 0;"
HEALTH_BLOCK_END = "function init() {"


def extract_health_block(source: str) -> str:
    """Return the INIT section of index.html that holds the connection banner code.

    It is taken from the real source, so these checks cannot drift from the code
    that ships: the retry helpers and status constants come along automatically.
    """
    start = source.index(HEALTH_BLOCK_START)
    end = source.index(HEALTH_BLOCK_END, start)
    return source[start:end]


def main():
    source = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
    harness = """
const assert = require('node:assert/strict');
const elements = {health: {}, retryConnectionBtn: {hidden: true}};
const document = {getElementById: id => elements[id]};
const getBackendBase = () => 'https://example.invalid';
let fetch;
let now = 0;
const performance = {now: () => now};
"""
    harness += extract_health_block(source) + "\n"
    harness += """
(async () => {
  // Advance a virtual monotonic clock instead of waiting minutes per scenario.
  // Request timeouts still abort pending requests, and completed ones are cleared.
  const realSetTimeout = setTimeout;
  globalThis.setTimeout = (fn, ms) => realSetTimeout(() => { now += ms; fn(); }, 0);
  delay = async ms => { now += ms; };

  const wakeAt = now + 60000;
  let coldStartAttempts = 0;
  fetch = async () => {
    coldStartAttempts++;
    if (now < wakeAt) return {ok: false, status: 503, json: async () => { throw new SyntaxError('HTML startup page'); }};
    return {ok: true, json: async () => ({status: 'ok'})};
  };
  await checkBackendHealth();
  assert.equal(elements.health.className, 'health connected');
  assert.equal(elements.retryConnectionBtn.hidden, true);
  assert.ok(coldStartAttempts > 4);
  console.log('PASS fast 503 responses do not exhaust retries before a 60-second cold start');

  const corsWakeAt = now + 60000;
  fetch = async () => {
    if (now < corsWakeAt) throw new TypeError('Failed to fetch');
    return {ok: true, json: async () => ({status: 'ok'})};
  };
  await checkBackendHealth();
  assert.equal(elements.health.className, 'health connected');
  console.log('PASS transient network/CORS startup failures recover automatically');

  const failureStart = now;
  fetch = async () => { throw new Error('Network unavailable'); };
  await checkBackendHealth();
  assert.equal(elements.retryConnectionBtn.hidden, false);
  assert.match(elements.health.textContent, /Connection unavailable/);
  assert.equal(now - failureStart, 120000);
  console.log('PASS persistent failure stops after two minutes and offers a retry');

  const timeoutStart = now;
  fetch = (_url, {signal}) => new Promise((_resolve, reject) => {
    signal.addEventListener('abort', () => reject(new Error('Request timed out')), {once: true});
  });
  await checkBackendHealth();
  assert.equal(elements.health.className, 'health unavailable');
  assert.equal(now - timeoutStart, 120000);
  console.log('PASS hanging requests are aborted within the overall deadline');

  fetch = async () => ({ok: false, json: async () => ({status: 'error'})});
  await checkBackendHealth();
  assert.equal(elements.retryConnectionBtn.hidden, false);
  assert.equal(elements.health.className, 'health unavailable');
  console.log('PASS HTTP error does not claim the database is connected');

  fetch = async () => ({ok: true, json: async () => ({status: 'error'})});
  await checkBackendHealth();
  assert.equal(elements.retryConnectionBtn.hidden, false);
  console.log('PASS unhealthy response does not claim a successful connection');

  fetch = async () => ({ok: true, json: async () => ({status: 'ok'})});
  await checkBackendHealth();
  assert.equal(elements.health.className, 'health connected');
  assert.equal(elements.retryConnectionBtn.hidden, true);
  console.log('PASS successful retry restores the connected banner');

  let rejectOldCheck;
  fetch = () => new Promise((resolve, reject) => { rejectOldCheck = reject; });
  const pending = checkBackendHealth();
  markBackendConnected();
  rejectOldCheck(new Error('Old request timed out'));
  await pending;
  assert.equal(elements.health.className, 'health connected');
  assert.equal(elements.retryConnectionBtn.hidden, true);
  console.log('PASS late health failure cannot overwrite a successful query');

  let resolveCheck;
  let requests = 0;
  fetch = () => { requests++; return new Promise(resolve => { resolveCheck = resolve; }); };
  const first = checkBackendHealth();
  const second = checkBackendHealth();
  assert.equal(first, second);
  assert.equal(requests, 1);
  resolveCheck({ok: true, json: async () => ({status: 'ok'})});
  await first;
  assert.equal(elements.health.className, 'health connected');
  assert.equal(elements.retryConnectionBtn.hidden, true);
  console.log('PASS repeated checks share one request without resetting the startup window');
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    subprocess.run(["node", "-"], input=harness, encoding="utf-8", check=True)


if __name__ == "__main__":
    main()
