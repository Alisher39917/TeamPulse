import { useEffect, useRef, useState } from "react";
import { useMotionValue, animate, useReducedMotion } from "motion/react";

export function useCounter(target: number, { duration = 0.9 } = {}) {
  const mv = useMotionValue(0);
  const [value, setValue] = useState(0);
  const reduced = useReducedMotion();
  const prev = useRef(0);

  useEffect(() => {
    if (reduced) { setValue(target); return; }
    const controls = animate(mv, target, {
      duration,
      ease: [0.22, 1, 0.36, 1],
      onUpdate: (v) => setValue(v),
    });
    prev.current = target;
    return () => controls.stop();
  }, [target, duration, reduced, mv]);

  return value;
}