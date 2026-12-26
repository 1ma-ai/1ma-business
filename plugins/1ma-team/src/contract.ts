import { defineRpcContract } from "@get-bb/plugin-sdk";
import { z } from "zod";

const refused = z.object({ code: z.string() });
export const savedSchema = z.object({
  version: z.string(),
  size: z.number(),
  time: z.string(),
  who: z.string().nullable(),
});
export type Saved = z.infer<typeof savedSchema>;

const row = z.union([
  z.object({
    name: z.string(),
    folder: z.literal(true),
    locked: z.boolean().optional(),
    canOpen: z.boolean().optional(),
  }),
  savedSchema.extend({
    name: z.string(),
    folder: z.literal(false),
    /** The text of a document for agents; null: it is there, or the file is no document. */
    text: z.enum(["waiting", "unreadable"]).nullable(),
  }),
]);
export type Row = z.infer<typeof row>;

export const listSchema = z.object({
  items: z.array(row),
  people: z.array(z.string()).optional(),
  next: z.string().nullable(),
});
/** `{}`: can be saved. */
export const checkedSchema = z.union([
  savedSchema.extend({ code: z.literal("exists") }),
  refused,
  z.object({ code: z.undefined().optional() }).strict(),
]);
export type Checked = z.infer<typeof checkedSchema>;
export const checksSchema = z.object({ files: z.array(checkedSchema) });

const path = z.object({ path: z.string() }).strict();
const item = z.object({ item: z.string() }).strict();
const deleted = savedSchema.omit({ version: true, size: true }).extend({
  ...path.shape,
  ...item.shape,
  name: z.string(),
  folder: z.boolean(),
});
export type Deleted = z.infer<typeof deleted>;
const done = z.object({ code: z.string().optional() });
export const filesRpc = defineRpcContract({
  list: {
    input: z.object({ path: z.string(), after: z.string().nullable() }).strict(),
    output: z.union([refused, listSchema]),
  },
  check: {
    input: z
      .object({ files: z.array(z.object({ path: z.string(), size: z.number() }).strict()) })
      .strict(),
    output: z.union([refused, checksSchema]),
  },
  createFolder: { input: path, output: done },
  remove: { input: path, output: z.union([refused, item]) },
  untrash: { input: item, output: z.union([refused, path]) },
  trash: {
    input: z.object({ after: z.string().nullable() }).strict(),
    output: z.union([refused, listSchema.extend({ items: z.array(deleted) })]),
  },
  move: {
    input: path.extend({ to: z.string(), from: z.string().optional() }),
    output: checkedSchema,
  },
  versions: {
    input: path,
    output: z.union([refused, z.object({ versions: z.array(savedSchema) })]),
  },
  restore: {
    input: path.extend({ version: z.string(), from: z.string() }),
    output: z.union([refused, savedSchema.pick({ version: true })]),
  },
});
