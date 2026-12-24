import { renderToStaticMarkup } from "react-dom/server";
import { CardPage } from "./frame";

// The one page without a script. The service puts the company's name in its place.
export const ended = (company: string) =>
  renderToStaticMarkup(<CardPage company={company} title="Your access has ended" />);
