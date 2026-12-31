// Run just the reviewed doFetch function. All "responses" are local test doubles.
import { strict as assert } from "node:assert";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import { runInNewContext } from "node:vm";

const source = readFileSync(process.argv[2], "utf8").replaceAll("\r\n", "\n");
const start = source.indexOf("async function doFetch(");
assert.notEqual(start, -1);
const fn = source.slice(start, source.indexOf("\n}", start) + 2);
const signature = createHash("sha256").update(fn).digest("hex");
assert.equal(signature, "f1d22b4b41ee3d8f8e09013fd38829c45d300477685a5583c93574a296dc0d58",
  "Unreviewed doFetch version. No code executed.");
const program = stripTypeScriptTypes(fn) + "\ndoFetch";

const cases = [
  // Connection goes down before the server sees the request.
  ["before_request", 2, 1, true],
  // The server accepted it, but the response headers did not arrive.
  ["before_headers", 2, 2, true],
  // Headers reached the browser, but the body was cut off.
  ["during_body", 1, 1, false],
  ["ok", 1, 1, true]
];

const results = [];
for (const [stage, expectedCalls, expectedAccepted, expectedOK] of cases) {
  const payload = JSON.stringify({ amount: 15, origin: "synthetic" });
  let calls = 0;
  let received = 0;
  const delays = [];
  const bodies = [];
  const run = runInNewContext(program, {
    csrfToken: () => "",
    window: { dispatchEvent() {} },
    Event: class {},
    setTimeout: (done, ms) => { delays.push(ms); done(); },
    fetch: async (_path, init) => {
      calls++;
      bodies.push(init.body);
      if (calls === 1 && stage === "before_request") throw Error("not received");
      received++;
      if (calls === 1 && stage === "before_headers") throw Error("no headers");
      return {
        ok: true,
        json: async () => {
          if (stage === "during_body") throw Error("body interrupted");
          return { ok: true };
        }
      };
    }
  });
  let ok;
  try {
    ok = (await run("/mock", { method: "POST", body: payload })).ok;
  } catch (error) {
    assert.equal(error.message, "body interrupted");
    ok = false;
  }
  assert.equal(calls, expectedCalls);
  assert.equal(received, expectedAccepted);
  assert.equal(ok, expectedOK);
  assert.deepEqual(delays, expectedCalls === 2 ? [800] : []);
  assert.ok(bodies.every(body => body === payload));
  results.push({ stage, calls, received, ok });
}
console.log(JSON.stringify(results));
