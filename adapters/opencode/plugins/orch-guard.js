import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

const installed = new URL("../core/guard.py", import.meta.url);
const source = new URL("../../../core/guard.py", import.meta.url);
const guard = fileURLToPath(existsSync(installed) ? installed : source);

function evaluate(event, payload, python) {
  return new Promise((resolve, reject) => {
    const child = spawn(python, [guard, "--host", "opencode", "--event", event], {
      stdio: ["pipe", "pipe", "pipe"],
      timeout: 15000,
    });
    let stdout = "";
    let stderr = "";
    child.stdout.setEncoding("utf8").on("data", (chunk) => { stdout += chunk; });
    child.stderr.setEncoding("utf8").on("data", (chunk) => { stderr += chunk; });
    child.once("error", reject);
    child.stdin.on("error", reject);
    child.once("close", (code) => {
      if (code !== 0) {
        reject(new Error(`OrchLedger guard failed (${code}): ${stderr.trim()}`));
        return;
      }
      try {
        resolve(JSON.parse(stdout));
      } catch (error) {
        reject(error);
      }
    });
    child.stdin.end(JSON.stringify(payload));
  });
}

async function server({ directory }) {
  const python = process.env.ORCHLEDGER_PYTHON || process.env.ORCH_SUITE_PYTHON || (process.platform === "win32" ? "python" : "python3");
  const payload = (input, args) => ({
    cwd: directory,
    session_id: input.sessionID,
    tool_use_id: input.callID,
    tool_name: input.tool,
    tool_input: args,
  });
  return {
    "tool.execute.before": async (input, output) => {
      const decision = await evaluate("PreToolUse", payload(input, output.args), python);
      if (decision.action === "deny") throw new Error(decision.reason);
    },
    "tool.execute.after": async (input, output) => {
      const decision = await evaluate("PostToolUse", {
        ...payload(input, input.args),
        tool_response: output.metadata,
        exit_code: output.metadata?.exit,
      }, python);
      if (decision.action === "replan" || decision.action === "deny") {
        output.output += "\n\nOrchLedger: " + decision.reason;
      }
    },
  };
}

export default { id: "orchledger.guard", server };
