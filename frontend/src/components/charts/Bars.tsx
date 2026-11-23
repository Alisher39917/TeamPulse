import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts";
import { useChartTheme } from "../../appearance/ThemeContext";

// `color` is kept for compatibility with existing callers; bars now use the selected theme's accent so charts recolour with it.
export function BarsCard({ data, xKey, yKey, name, color: _color }: {
  data: any[]; xKey: string; yKey: string; name?: string; color?: string;
}) {
  const ct = useChartTheme();
  return (
    <div className="h-64">
      <ResponsiveContainer>
        <BarChart data={data}>
          <CartesianGrid stroke={ct.grid} strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey={xKey} stroke={ct.grid} tick={{ fill: ct.axis }} tickLine={false} fontSize={11} />
          <YAxis stroke={ct.grid} tick={{ fill: ct.axis }} tickLine={false} axisLine={false} fontSize={11} />
          <Tooltip contentStyle={ct.tooltip} itemStyle={ct.item} cursor={{ fill: ct.cursor }} />
          <Bar dataKey={yKey} name={name ?? yKey} fill={ct.accent} radius={[4, 4, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
