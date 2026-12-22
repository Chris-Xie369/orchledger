// The installer places this directory beside the V1 adapter in plugins/.
import guard from "../orch-guard.js";

function call(event) {
  return {
    tool: event.tool,
    sessionID: event.sessionID,
    callID: event.id,
    args: event.input,
  };
}

export default {
  id: "orch-suite.guard-v2",
  async setup(ctx) {
    const hooks = await guard.server({ directory: ctx.location.directory });
    await ctx.tool.hook("execute.before", async (event) => {
      await hooks["tool.execute.before"](call(event), { args: event.input });
    });
    await ctx.tool.hook("execute.after", async (event) => {
      // V2 reports failed tool calls here too. Close their snapshots and
      // preserve the host error instead of recording a successful write.
      const failed = event.status === "error";
      const metadata = failed
        ? { isError: true, error: event.error.message }
        : { ...event.result.metadata, exit: event.result.metadata?.exit ?? event.result.output?.exitCode };
      const output = { metadata, output: "" };
      await hooks["tool.execute.after"](call(event), output);
      if (!failed && output.output) {
        event.result.content = [
          ...event.result.content,
          { type: "text", text: output.output.trim() },
        ];
      }
    });
  },
};
