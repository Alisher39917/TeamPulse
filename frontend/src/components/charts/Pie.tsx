import { PieChart, Pie, Cell, Tooltip, ResponsiveContainer, Legend } from "recharts";
import { useChartTheme } from "../../appearance/ThemeContext";

// `color` is accepted because the Jira page passes it; slices use the palette above.
export function PieCard({ data, title, color: _color }: { data: Record<string, number>; title?: string; color?: string }) {
  const ct = useChartTheme();
  const rows = Object.entries(data).map(([name, value]) => ({ name, value }));
  return (
    <div className="h-64">
      <ResponsiveContainer>
        <PieChart>
          <Pie data={rows} dataKey="value" nameKey="name" innerRadius={44} outerRadius={78} paddingAngle={2} stroke="none">
            {rows.map((_, i) => <Cell key={i} fill={ct.palette[i % ct.palette.length]} />)}
          </Pie>
          <Tooltip contentStyle={ct.tooltip} itemStyle={ct.item} />
          <Legend wrapperStyle={{ fontSize: 11, color: ct.text }} />
        </PieChart>
      </ResponsiveContainer>
    </div>
  );
}
