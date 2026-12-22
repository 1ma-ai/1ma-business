const count = (n) => Number.isSafeInteger(n) && n >= 0;
function check(condition) {
  if (!condition) throw Error("Invalid model stream");
}

async function* events(source) {
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let pending = "";
  let bytes = 0;
  for await (const chunk of source) {
    bytes += chunk.byteLength;
    check(bytes <= 4 * 1024 * 1024);
    pending += decoder.decode(chunk, { stream: true });
    const blocks = pending.split(/\r?\n\r?\n/u);
    pending = blocks.pop();
    for (const block of blocks) {
      const data = block
        .split(/\r?\n/u)
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trimStart())
        .join("\n");
      if (data) yield data;
    }
  }
}

function tokens({ prompt_tokens: p, completion_tokens: c, total_tokens: total }) {
  check(count(p) && count(c) && count(p + c) && (total === undefined || total === p + c));
  return { prompt_tokens: p, completion_tokens: c, total_tokens: p + c };
}

function fields(value, names) {
  const out = {};
  for (const name of names) {
    if (value[name] == null) continue;
    check(typeof value[name] === "string");
    out[name] = value[name];
  }
  return out;
}

function tool(part) {
  const { index } = part;
  check(count(index) && (part.type == null || part.type === "function"));
  const result = { index, ...fields(part, ["id", "type"]) };
  if (part.function) result.function = fields(part.function, ["name", "arguments"]);
  return result;
}

const textFields = ["content", "reasoning_content", "reasoning"];
function text(chunk) {
  check(chunk.type === "text" && typeof chunk.text === "string");
  return chunk.text;
}
function delta(part) {
  const { content } = part;
  const result = fields(part, ["role", "reasoning_content", "reasoning"]);
  check(result.role === undefined || result.role === "assistant");
  if (Array.isArray(content)) {
    // Mistral can close a thinking block and start the answer in one event.
    for (const chunk of content) {
      if (chunk.type === "thinking") {
        check(Array.isArray(chunk.thinking));
        result.reasoning_content =
          (result.reasoning_content ?? "") + chunk.thinking.map(text).join("");
      } else result.content = (result.content ?? "") + text(chunk);
    }
  } else if (content != null) {
    check(typeof content === "string");
    result.content = content;
  }
  if (part.tool_calls != null) result.tool_calls = part.tool_calls.map(tool);
  return result;
}

function collect(message, part) {
  for (const name of textFields)
    if (part[name] != null) message[name] = (message[name] ?? "") + part[name];
  for (const { index, id, type, function: fn } of part.tool_calls ?? []) {
    const calls = (message.tool_calls ??= []);
    check(index <= calls.length);
    const call = (calls[index] ??= { type: "function", function: { name: "", arguments: "" } });
    if (id) call.id = id;
    if (type) call.type = type;
    if (fn?.name) call.function.name += fn.name;
    if (fn?.arguments) call.function.arguments += fn.arguments;
  }
}

// A completion is billable on the reported counts only after its terminal event.
export async function completion(source, key, id, emit) {
  const base = { id: "chatcmpl-" + id, model: "company", created: Math.floor(Date.now() / 1000) };
  const message = { role: "assistant", content: null };
  const escaped = JSON.stringify(key).slice(1, -1);
  let finish,
    usage,
    answered = false;
  for await (const data of events(source)) {
    if (data === "[DONE]") {
      check(finish && (answered || finish === "content_filter") && usage);
      const body = emit
        ? "data: [DONE]\n\n"
        : JSON.stringify({
            ...base,
            object: "chat.completion",
            choices: [{ index: 0, message, finish_reason: finish }],
            usage,
          });
      return { usage, body };
    }
    const chunk = JSON.parse(data);
    check(!chunk.error && !JSON.stringify(chunk).includes(escaped));
    check(Array.isArray(chunk.choices) && chunk.choices.length <= 1);
    const choices = [];
    if (chunk.choices.length) {
      const choice = chunk.choices[0];
      check(choice.index === undefined || choice.index === 0);
      const part = delta(choice.delta);
      if (finish) {
        // OpenRouter repeats the finish on its otherwise empty usage trailer.
        check(!part.tool_calls?.length && !textFields.some((name) => part[name]));
        check(choice.finish_reason == null || choice.finish_reason === finish);
      } else {
        answered ||=
          part.content !== undefined ||
          !!part.tool_calls?.length ||
          !!part.reasoning_content ||
          !!part.reasoning;
        if (!emit) collect(message, part);
        if (choice.finish_reason != null) {
          check(["stop", "length", "tool_calls", "content_filter"].includes(choice.finish_reason));
          finish = choice.finish_reason;
        }
        choices.push({ index: 0, delta: part, finish_reason: finish ?? null });
      }
    }
    if (chunk.usage != null) {
      check(finish && !usage);
      usage = tokens(chunk.usage);
    }
    if (emit)
      await emit(
        "data: " +
          JSON.stringify({ ...base, object: "chat.completion.chunk", choices, usage }) +
          "\n\n",
      );
  }
  throw Error("Incomplete model stream");
}
