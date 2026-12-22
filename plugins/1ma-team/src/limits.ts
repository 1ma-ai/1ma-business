/** The service decides; this only saves sending what it would refuse. */
export const LIMIT = 100 * 1024 * 1024;

/** One id for everything a person or an agent does at once. */
export const operation = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
