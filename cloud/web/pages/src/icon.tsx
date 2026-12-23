import type { ComponentProps } from "react";
import Cancel01Icon from "@hugeicons/core-free-icons/Cancel01Icon";
import Copy01Icon from "@hugeicons/core-free-icons/Copy01Icon";
import Loading03Icon from "@hugeicons/core-free-icons/Loading03Icon";
import PlusSignIcon from "@hugeicons/core-free-icons/PlusSignIcon";
import Tick02Icon from "@hugeicons/core-free-icons/Tick02Icon";
import { HugeiconsIcon } from "@hugeicons/react";

// The app's drawings under the names the ready parts ask for. The build compares
// each one with what the app draws (check-app.mjs); another name fails the typecheck.
export const icons = {
  Check: Tick02Icon,
  Copy: Copy01Icon,
  Plus: PlusSignIcon,
  Spinner: Loading03Icon,
  X: Cancel01Icon,
};
export type IconName = keyof typeof icons;
export type IconProps = Omit<ComponentProps<typeof HugeiconsIcon>, "icon" | "ref"> & {
  name: IconName;
};

export function Icon({ name, ...props }: IconProps) {
  return <HugeiconsIcon icon={icons[name]} {...props} data-icon={name} data-icon-root="" />;
}
