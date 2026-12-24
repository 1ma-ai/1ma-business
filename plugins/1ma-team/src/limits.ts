/** The service decides; this only saves sending what it would refuse. */
export const LIMIT = 100 * 1024 * 1024;

/** The most the service takes in one check: files, and bytes of the list (cloud/team/README.md). */
export const CHECKED_AT_ONCE = 100;
export const CHECKED_BYTES = 512 * 1024;

/** The most rows of a list that a command prints at once. */
export const CLI_ROWS_MAX = 200;

/** One id for everything a person or an agent does at once. */
export const operation = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
