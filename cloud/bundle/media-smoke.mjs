import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { BOT_USER } from "../../core/e2e/bots/telegram.mjs";

// A one-page PDF. The answer occurs only in the file, never in the caption.
function invoice() {
  const stream = "BT /F1 14 Tf 40 200 Td (Invoice total 753) Tj ET\n";
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
    "<< /Length " + stream.length + " >>\nstream\n" + stream + "endstream",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  let pdf = "%PDF-1.4\n";
  const xref = ["0000000000 65535 f "];
  for (const object of objects) {
    xref.push(String(pdf.length).padStart(10, "0") + " 00000 n ");
    pdf += xref.length - 1 + " 0 obj\n" + object + "\nendobj\n";
  }
  const trailer = "\ntrailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n";
  return Buffer.from(pdf + "xref\n0 6\n" + xref.join("\n") + trailer + pdf.length + "\n%%EOF\n");
}

export function mediaReply({ messages, tools }) {
  const history = JSON.stringify(messages);
  if (!/PHOTO_TURN|INVOICE_TURN|PLAIN_TURN|TABLE_TURN/u.test(history)) return;
  for (const message of messages) {
    if (Array.isArray(message.content))
      assert.ok(message.content.every((part) => part.type === "text"));
  }
  if (history.includes("TABLE_TURN")) return tableReply(messages);
  if (history.includes("PLAIN_TURN"))
    return history.includes("PHOTO_TURN") && history.includes("INVOICE_TURN")
      ? "History retained"
      : "Missing history";
  if (!history.includes("INVOICE_TURN"))
    return history.includes("does not support image input") ? "Photo received" : "Photo missing";
  const result = messages.find((m) => m.role === "tool" && m.tool_call_id === "call_invoice");
  if (result)
    return JSON.stringify(result.content).includes("Invoice total 753")
      ? "Total is 753"
      : "Invoice unreadable";
  const path = history.match(/\/bridge\/attachments\/invoice\.pdf/u)?.[0];
  if (!path || !tools?.some((tool) => tool.function.name === "shell")) return "Invoice unreadable";
  return {
    role: "assistant",
    content: null,
    tool_calls: [
      {
        id: "call_invoice",
        type: "function",
        function: {
          name: "shell",
          arguments: JSON.stringify({ command: "pdftotext " + path + " -" }),
        },
      },
    ],
  };
}

// The table is made in the sandbox and has to reach the chat from there.
const TABLE = `python3 -c '
import docx, openpyxl
book = openpyxl.Workbook()
book.active["A1"] = 753
book.save("/workspace/totals.xlsx")
'`;
const READ_CELL = `
import io, re, sys, zipfile
book = zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read()))
assert book.testzip() is None
print(re.search(r"<v>(.*?)</v>", book.read("xl/worksheets/sheet1.xml").decode())[1])
`;
function tableReply(messages) {
  const result = (id) =>
    JSON.stringify(messages.find((m) => m.role === "tool" && m.tool_call_id === id)?.content);
  const call = (id, name, input) => ({
    role: "assistant",
    content: null,
    tool_calls: [{ id, type: "function", function: { name, arguments: JSON.stringify(input) } }],
  });
  const sent = result("call_send");
  if (sent) return sent.includes("telegram") ? "Table sent" : "Table refused";
  if (!result("call_table")) return call("call_table", "shell", { command: TABLE });
  const code =
    'return await tools.conversation.bot_send_file({ path: "/workspace/totals.xlsx", caption: "Totals" })';
  return call("call_send", "execute", { code });
}

export async function mediaTurns(telegram, owner, until) {
  const wait = (label, answers) =>
    until(
      label,
      () =>
        telegram
          .sent()
          .find(({ params }) => params.chat_id === owner.id && answers.includes(params.text))
          ?.params.text,
      45000,
    ).catch(() => "No answer");
  const photo = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
    "base64",
  );
  telegram.sendFiles(
    owner,
    {
      caption: "PHOTO_TURN What does this show?",
      photo: [{ file_id: "photo", width: 1, height: 1, file_size: photo.length }],
    },
    { photo },
  );
  const first = await wait("photo", ["Photo received", "Photo missing"]);
  telegram.sendFiles(
    owner,
    {
      caption: "INVOICE_TURN What is the total?",
      document: { file_id: "invoice", file_name: "invoice.pdf", mime_type: "application/pdf" },
    },
    { invoice: invoice() },
  );
  const second = await wait("invoice", ["Total is 753", "Invoice unreadable"]);
  telegram.send(owner, "PLAIN_TURN Do you remember both?");
  const third = await wait("follow-up", ["History retained", "Missing history"]);
  assert.deepEqual([first, second, third], ["Photo received", "Total is 753", "History retained"]);
  console.log("Telegram photo, PDF text and follow-up succeeded in one conversation");
}

// The file as it was uploaded, without the form around it.
function uploaded(raw, name) {
  const boundary = Buffer.concat([Buffer.from("\r\n"), raw.subarray(0, raw.indexOf("\r\n"))]);
  const start = raw.indexOf("\r\n\r\n", raw.indexOf(`filename="${name}"`)) + 4;
  return raw.subarray(start, raw.indexOf(boundary, start));
}

// Asked in the group by someone other than the owner: the file has to come back there.
export async function tableTurn(telegram, group, staff, until) {
  telegram.sendIn(group, staff, "@" + BOT_USER.username + " TABLE_TURN Send the totals as a table");
  const answer = () =>
    telegram
      .sent()
      .find(
        ({ params }) => params.chat_id === group.id && /^Table (sent|refused)/u.test(params.text),
      )?.params.text;
  assert.equal(await until("table", answer, 45000), "Table sent");
  const [document, ...rest] = telegram.sent("sendDocument");
  assert.equal(rest.length, 0);
  assert.match(document.raw.toString("latin1"), /name="chat_id"\r\n\r\n-555\r\n/u);
  const cell = execFileSync("python3", ["-I", "-c", READ_CELL], {
    input: uploaded(document.raw, "totals.xlsx"),
    encoding: "utf8",
  });
  assert.equal(cell.trim(), "753");
  console.log("A table made in the sandbox reached the group that asked for it");
}
