export const failed = "Couldn’t do that. Try again.";
export const updating = "Updating, try again in a few minutes";

export async function post<Reply>(body: object): Promise<Reply | { error: string }> {
  try {
    const response = await fetch(location.pathname, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
      redirect: "error",
    });
    return (await response.json()) as Reply;
  } catch {
    return { error: "Unavailable" };
  }
}
