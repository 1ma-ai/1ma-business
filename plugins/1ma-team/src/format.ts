/** "Dec 22", with the year when it is another one. */
export function day(time: string, now = new Date()) {
  const date = new Date(time);
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    ...(date.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }),
  }).format(date);
}

export function size(bytes: number) {
  const kilobytes = bytes / 1024;
  if (kilobytes < 1000) return `${Math.ceil(kilobytes)} KB`;
  const megabytes = kilobytes / 1024;
  return `${megabytes < 10 ? Number(megabytes.toFixed(1)) : Math.round(megabytes)} MB`;
}

export const join = (folder: string, name: string) => (folder ? `${folder}/${name}` : name);
/** Folder and name of a file, seen from the open folder; the folder as the path line writes it. */
export const placeFrom = (open: string, path: string): [folder: string, name: string] => {
  const parts = (path.startsWith(`${open}/`) ? path.slice(open.length + 1) : path).split("/");
  const name = parts.pop()!;
  return [parts.join(" / "), name];
};
/** The part of the address after the page's own; every segment is still encoded there. */
export const folderOf = (subPath: string) =>
  subPath
    .split("/")
    .filter(Boolean)
    .map((part) => {
      try {
        return decodeURIComponent(part);
      } catch {
        return part;
      }
    })
    .join("/");
