import { useState, useEffect, useRef } from "react";

export function DateRangeFilter({ onChange }: { onChange: (start: string, end: string) => void }) {
  const [preset, setPreset] = useState("30");
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");

  const onChangeRef = useRef(onChange);

  useEffect(() => {
    onChangeRef.current = onChange;
  }, [onChange]);

  useEffect(() => {
    const today = new Date();
    const endStr = today.toISOString().slice(0, 10);
    let startStr = "";

    if (preset === "7") {
      const d = new Date(); d.setDate(d.getDate() - 7);
      startStr = d.toISOString().slice(0, 10);
    } else if (preset === "30") {
      const d = new Date(); d.setDate(d.getDate() - 30);
      startStr = d.toISOString().slice(0, 10);
    } else if (preset === "90") {
      const d = new Date(); d.setDate(d.getDate() - 90);
      startStr = d.toISOString().slice(0, 10);
    } else if (preset === "all") {
      startStr = "2000-01-01";
    } else if (preset === "custom") {
      if (customStart && customEnd) {
        onChangeRef.current(customStart, customEnd);
      }
      return;
    }

    if (startStr) {
      onChangeRef.current(startStr, endStr);
    }
  }, [preset, customStart, customEnd]);

  return (
    <div className="flex flex-wrap items-center gap-2">
      <select className="input w-auto text-sm" value={preset} onChange={(e) => setPreset(e.target.value)}>
        <option value="7">Last 7 Days</option>
        <option value="30">Last 30 Days</option>
        <option value="90">Last 90 Days</option>
        <option value="all">All Time</option>
        <option value="custom">Custom Range</option>
      </select>

      {preset === "custom" && (
        <div className="flex items-center gap-2">
          <input type="date" className="input w-auto text-sm" value={customStart} onChange={(e) => setCustomStart(e.target.value)} />
          <span className="text-slate-500">to</span>
          <input type="date" className="input w-auto text-sm" value={customEnd} onChange={(e) => setCustomEnd(e.target.value)} />
        </div>
      )}
    </div>
  );
}