import type { Variants, Transition } from "motion/react";

export const EASE_PREMIUM: Transition = { duration: 0.42, ease: [0.22, 1, 0.36, 1] };

export const pageEnter: Variants = {
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0, transition: { duration: 0.35, ease: [0.22, 1, 0.36, 1] } },
  exit:    { opacity: 0, y: -8, transition: { duration: 0.2 } },
};

export const staggerList: Variants = {
  initial: {},
  animate: { transition: { staggerChildren: 0.06, delayChildren: 0.05 } },
};

export const staggerItem: Variants = {
  initial: { opacity: 0, y: 10, scale: 0.98 },
  animate: { opacity: 1, y: 0, scale: 1, transition: EASE_PREMIUM },
};

export const hoverLift = { y: -3, boxShadow: "0 18px 40px -18px rgba(59,130,246,.5)" };