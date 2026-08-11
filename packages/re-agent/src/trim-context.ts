/**
 * Shared context-window management for the agent loop (mcp-server.ts) and the
 * autonomous reimpl pipeline (pire-reimpl.ts). Uses percentages of the model's
 * configured context length so it works with any model/2k-2M context size.
 *
 * - getContextCharLimit(): 75% of the context window (tokens → chars)
 * - MAX_TOOL_OUTPUT:      per-tool-result cap (5% of budget, min 2000,
 *                         max 20000, overridable via settings max_output →
 *                         PIRE_MAX_OUTPUT, clamped to 20000)
 * - trimContextMessages():   multi-stage compression: truncate → stub → drop old
 */
import { type ChatMessage, loadLLMConfig } from "./llm.js";

function getContextCharLimit(): number {
	const llm = loadLLMConfig();
	const ctxLen = llm?.contextLength && llm.contextLength > 0 ? llm.contextLength : 32000;
	return Math.floor(ctxLen * 4 * 0.75); // tokens → chars, use 75% of window
}

// Per-tool-output cap: keep it small — 5% of context budget, min 2000, max 20000.
// Honors the user's settings max_output (exported by cli.ts as PIRE_MAX_OUTPUT).
// Large outputs (objdump -d, readelf -a) should be truncated early, not fill context.
const DEFAULT_MAX_TOOL_OUTPUT = Math.min(20000, Math.max(2000, Math.floor(getContextCharLimit() * 0.05)));
const MAX_TOOL_OUTPUT = Math.min(20000, parseInt(process.env.PIRE_MAX_OUTPUT || "0", 10) || DEFAULT_MAX_TOOL_OUTPUT);

const CONTEXT_CHAR_LIMIT = parseInt(process.env.PIRE_CONTEXT_LIMIT || "0", 10) || getContextCharLimit();
const PRESERVE_RECENT = 8;

function getToolResultHeadTail(): { head: number; tail: number } {
	// 5% of context budget each (head + tail = 10% total per tool result)
	const slice = Math.max(200, Math.floor(CONTEXT_CHAR_LIMIT * 0.05));
	return { head: slice, tail: slice };
}

function estimateMessageChars(messages: ChatMessage[]): number {
	let total = 0;
	for (const msg of messages) {
		if (typeof msg.content === "string") total += msg.content.length;
		if (msg.tool_calls) {
			for (const tc of msg.tool_calls) total += (tc.function?.arguments?.length ?? 0) + 100;
		}
	}
	return total;
}

/** Multi-stage context compression: truncate → stub → drop old messages.
 *  Triggers at 60% of context budget to stay ahead of growth. */
function trimContextMessages(messages: ChatMessage[]): ChatMessage[] {
	if (messages.length <= PRESERVE_RECENT) return messages;
	let totalChars = estimateMessageChars(messages);
	const triggerLimit = Math.floor(CONTEXT_CHAR_LIMIT * 0.6);
	if (totalChars <= triggerLimit) return messages;
	const result = messages.map((m) => ({ ...m }));
	const cutoff = result.length - PRESERVE_RECENT;
	const { head: toolHead, tail: toolTail } = getToolResultHeadTail();

	// Stage 1: Truncate old tool results to head+tail
	for (let i = 0; i < cutoff && totalChars > triggerLimit; i++) {
		const msg = result[i];
		if (msg.role === "tool" && typeof msg.content === "string" && msg.content.length > toolHead + toolTail) {
			const originalLen = msg.content.length;
			msg.content =
				msg.content.slice(0, toolHead) +
				`\n... (truncated ${originalLen - toolHead - toolTail} chars) ...\n` +
				msg.content.slice(-toolTail);
			totalChars -= originalLen - msg.content.length;
		}
	}

	// Stage 2: Replace old tool results with 1-line stubs
	for (let i = 0; i < cutoff && totalChars > triggerLimit; i++) {
		const msg = result[i];
		if (msg.role === "tool" && typeof msg.content === "string" && msg.content.length > 100) {
			const originalLen = msg.content.length;
			const firstLine = msg.content.split("\n")[0]?.slice(0, 80) ?? "";
			msg.content = `[compressed: ${firstLine}...]`;
			totalChars -= originalLen - msg.content.length;
		}
	}

	// Stage 3: Compress old assistant messages
	for (let i = 0; i < cutoff && totalChars > triggerLimit; i++) {
		const msg = result[i];
		if (msg.role === "assistant" && typeof msg.content === "string" && msg.content.length > 200) {
			const originalLen = msg.content.length;
			msg.content = `${msg.content.split("\n")[0]?.slice(0, 120) ?? ""} [...]`;
			totalChars -= originalLen - msg.content.length;
			if (msg.tool_calls) {
				totalChars -= msg.tool_calls.reduce((sum, tc) => sum + (tc.function?.arguments?.length ?? 0) + 100, 0);
				delete msg.tool_calls;
			}
		}
	}

	// Stage 4: Compress old user messages
	for (let i = 0; i < cutoff && totalChars > triggerLimit; i++) {
		const msg = result[i];
		if (msg.role === "user" && typeof msg.content === "string" && msg.content.length > 200) {
			const originalLen = msg.content.length;
			msg.content = `${msg.content.split("\n")[0]?.slice(0, 120) ?? ""} [...]`;
			totalChars -= originalLen - msg.content.length;
		}
	}

	return result;
}

export { MAX_TOOL_OUTPUT, trimContextMessages };
