import { setNonce } from "get-nonce";
import { createRoot } from "react-dom/client";
import { Join } from "./join";
import { reload } from "./operations";
import { Team } from "./team";

// The lock of the scrolling under a dialog writes a style of its own.
setNonce((document.currentScript as HTMLScriptElement).nonce!);
const root = document.getElementById("root")!;
const { page, company = "" } = root.dataset;
// Another link pasted into the same tab changes nothing else.
if (page === "join") addEventListener("hashchange", () => location.reload());
else void reload();
createRoot(root).render(page === "join" ? <Join company={company} /> : <Team company={company} />);
