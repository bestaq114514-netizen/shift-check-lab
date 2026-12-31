// No mini-program account is needed. The adapter models a request/response surface.
import { strict as assert } from "node:assert";
import { spawn, execFileSync } from "node:child_process";
import { once } from "node:events";
import { fileURLToPath } from "node:url";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { mkdtempSync, rmSync } from "node:fs";
import { createInterface } from "node:readline";

const here = fileURLToPath(new URL(".", import.meta.url));
const build = mkdtempSync(join(tmpdir(), "seat-demo-"));
let child;
const rounds = 50;
const entrants = Array.from({length:20}, (_, i) => "synthetic-" + i);

function newest(shown, incoming) {
  return !shown || incoming.version >= shown.version ? incoming : shown;
}

try {
  execFileSync("javac", ["-encoding", "UTF-8", "-d", build, "SeatDemo.java"],
    {cwd:here, windowsHide:true, stdio:"inherit"});
  child = spawn("java", ["-cp", build, "SeatDemo"], {windowsHide:true, stdio:["ignore","pipe","inherit"]});
  const lines = createInterface({input:child.stdout});
  const startup = AbortSignal.timeout(12000);
  const [port] = await Promise.race([
    once(lines,"line",{signal:startup}),
    once(child,"exit",{signal:startup}).then(() => {throw Error("startup failed")})
  ]);
  assert.match(port,/^\d{1,5}$/);
  let total=0;
  for(let i=0;i<rounds;i++) {
    const post=async (op,key)=>{
      total++;
      const reply=await fetch("http://127.0.0.1:"+port+"/"+op,{
        method:"POST",headers:{"X-Demo-Event":String(i),"X-Demo-Request":key},
        signal:AbortSignal.timeout(7000)
      });
      assert.equal(reply.status,200);
      return reply.json();
    };
    const replies = await Promise.all(entrants.map(k=>post("reserve",k)));
    const winners=replies.filter(r=>r.code==="confirmed");
    assert.equal(winners.length,1);
    assert.equal(replies.filter(r=>r.code==="full").length,19);
    const winnerKey=entrants[replies.indexOf(winners[0])];
    const loserKey=entrants.find(k=>k!==winnerKey);
    for (const reply of replies) {
      assert.equal(reply.version,1);
      assert.equal(reply.remaining,0);
      assert.equal(reply.receipt,reply.code==="confirmed" ? 1 : 0);
    }
    assert.equal(winners[0].remaining,0);
    const duplicate=await post("reserve",winnerKey);
    assert.deepEqual(duplicate,winners[0]);
    const stale=await post("lookup",winnerKey);
    assert.deepEqual(stale,winners[0]);
    const cancelled=await Promise.all([post("cancel",winnerKey),post("cancel",winnerKey)]);
    assert.deepEqual(cancelled[0],cancelled[1]);
    assert.equal(cancelled[0].remaining,1);
    assert.equal(cancelled[0].version,2);
    assert.equal(cancelled[0].code,"cancelled");
    assert.equal(cancelled[0].receipt,winners[0].receipt);
    const replacement=await post("reserve",loserKey);
    assert.equal(replacement.code,"confirmed");
    assert.equal(replacement.remaining,0);
    assert.equal(replacement.version,3);
    assert.notEqual(replacement.receipt,winners[0].receipt);
    const lateCancel=await post("cancel",winnerKey);
    assert.equal(lateCancel.code,"cancelled");
    assert.equal(lateCancel.remaining,0);
    assert.equal(lateCancel.receipt,winners[0].receipt);
    assert.equal(lateCancel.version,3);
    const lateReserve=await post("reserve",winnerKey);
    assert.equal(lateReserve.code,"cancelled");
    assert.equal(lateReserve.version,3);
    assert.deepEqual(lateReserve,lateCancel);
    const view=newest(lateCancel,stale);
    assert.equal(view.code,"cancelled");
    assert.equal(view.remaining,0);
    assert.deepEqual(await post("lookup",loserKey),replacement);
  }
  console.log(JSON.stringify({rounds,entrants:entrants.length,requests:total,pass:true}));
} finally {
  if(child?.pid && child.exitCode===null && child.signalCode===null) {
    const done=once(child,"exit");
    child.kill();
    await done;
  }
  rmSync(build,{recursive:true,force:true});
}
